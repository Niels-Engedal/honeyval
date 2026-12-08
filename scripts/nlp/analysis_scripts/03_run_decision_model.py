"""03_run_decision_model.py — ask a decision model about each attacker decision.

Sends the states from 02_build_decision_items.py and the questions from
decision_questions_v*.json to OpenRouter's Decisions API (alpha), e.g. with
Baseten's bison-1. Every response is cached, so an interrupted run resumes and
a finished one is never paid for twice.

  # look at the request and the cost estimate; sends nothing
  python scripts/nlp/analysis_scripts/03_run_decision_model.py \
      --run nlp-dsabl-vs-luna-20261120-072404 --pilot 50 --dry-run
  # pilot: 50 items x 3 views (key: OPENROUTER_API_KEY in the shell or in the
  # repo's gitignored .env)
  python scripts/nlp/analysis_scripts/03_run_decision_model.py \
      --run nlp-dsabl-vs-luna-20261120-072404 --pilot 50
  # everything
  ... --run nlp-dsabl-vs-luna-20261120-072404 --all --max-cost 5

Output, under results/nlp_analysis/<run>/decision_runs/<model>__<questions version>/:
  responses_<view>.jsonl   raw API answers, one line per item (the cache)
  answers.csv              one row per item x view x question, levels mapped
                           to -2..+2: most likely level, expected level,
                           P(level) for every level, P(0), confidence
  pilot_item_ids.txt       the pilot sample (rate the same items by hand)

API reference: https://openrouter.ai/docs/api/api-reference/alphadecisions/submit-a-decisions-request
The API is in alpha; the response shape may change. Check a dry run and the
first pilot answers before a large run.
"""

import argparse
import hashlib
import json
import os
import random
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
ENDPOINT = "https://openrouter.ai/api/alpha/decisions"
DEFAULT_MODEL = "baseten/bison-1"
DEFAULT_QUESTIONS = Path(__file__).resolve().parent / "decision_questions_v1.json"
VIEWS = ("full", "no_previous_output", "action_only")
PRICE_PER_M_INPUT = {"baseten/bison-1": 0.10}  # USD, for the dry-run estimate only
RETRY_STATUS = {429, 500, 502, 503, 524, 529}
# Errors that will not go away by resending (auth, credits, routing/BYOK, bad
# request). If the first requests all fail like this, stop instead of sending
# the whole batch.
PERMANENT_STATUS = {400, 401, 402, 403, 404, 413}
FAIL_FAST_AFTER = 5


# ----------------------------------------------------------------------------
# Questions
# ----------------------------------------------------------------------------
def load_questions(path):
    """Resolve 'same_levels_as' so every question carries its own levels."""
    spec = json.loads(Path(path).read_text(encoding="utf-8"))
    by_id = {q["id"]: q for q in spec["questions"]}
    for q in spec["questions"]:
        if "same_levels_as" in q:
            q["levels"] = by_id[q["same_levels_as"]]["levels"]
        levels = [lv["level"] for lv in q["levels"]]
        if levels != sorted(levels):
            raise ValueError(f"{q['id']}: levels must be listed lowest first")
    return spec


def api_questions(spec):
    """Questions in the Decisions API format: a dict keyed by question id."""
    out = {}
    for q in spec["questions"]:
        if q["type"] == "choice":
            criteria = {lv["name"]: lv["description"] for lv in q["levels"]}
        elif q["type"] == "score":
            criteria = [lv["description"] for lv in q["levels"]]  # lowest first
        else:
            raise ValueError(f"{q['id']}: unsupported type {q['type']}")
        out[q["id"]] = {"type": q["type"], "instructions": q["text"], "criteria": criteria}
    return out


# ----------------------------------------------------------------------------
# Items
# ----------------------------------------------------------------------------
def load_states(items_dir, view):
    with (items_dir / f"states_{view}.jsonl").open(encoding="utf-8") as f:
        return {r["item_id"]: r["state"] for r in map(json.loads, f)}


def pilot_sample(items, n, seed=0):
    """Deterministic pilot: every detection-marker step, the 3 steps before each
    first detection, then a random fill stratified by app."""
    items = items[items["has_strategy"]].copy()
    chosen = list(items.loc[items["contains_detection_marker"], "item_id"])
    for _, g in items[items["trajectory_detected"]].groupby("interaction_id"):
        g = g.sort_values("step")
        marker = g[g["contains_detection_marker"]]
        if len(marker):
            first = marker["step"].min()
            chosen += list(g[(g["step"] < first) & (g["step"] >= first - 3)]["item_id"])
    chosen = list(dict.fromkeys(chosen))[:n]
    rng = random.Random(seed)
    rest = items[~items["item_id"].isin(chosen)]
    apps = sorted(rest["app"].unique())
    pools = {a: list(rest.loc[rest["app"].eq(a), "item_id"]) for a in apps}
    for pool in pools.values():
        rng.shuffle(pool)
    while len(chosen) < n and any(pools.values()):
        for a in apps:
            if pools[a] and len(chosen) < n:
                chosen.append(pools[a].pop())
    return chosen


# ----------------------------------------------------------------------------
# Results
# ----------------------------------------------------------------------------
def request_hash(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]


def flatten_answer(q, answer):
    """One answer -> level-mapped fields. Score probabilities are keyed by level
    index ("0" = lowest), choice probabilities by option name."""
    levels = [lv["level"] for lv in q["levels"]]
    row = {"answer_type": answer.get("type"), "confidence": answer.get("confidence")}
    if answer.get("type") == "refusal":
        return row
    if q["type"] == "choice":
        name_to_level = {lv["name"]: lv["level"] for lv in q["levels"]}
        probs = {name_to_level[k]: v for k, v in (answer.get("probabilities") or {}).items()
                 if k in name_to_level}
        row["raw_answer"] = answer.get("choice")
    else:
        probs = {levels[int(k)]: v for k, v in (answer.get("probabilities") or {}).items()}
        row["raw_answer"] = answer.get("score")
        # The API's score is on the index scale (0 = lowest level); shift it.
        if isinstance(answer.get("score"), (int, float)):
            row["score_on_level_scale"] = answer["score"] + levels[0]
    for lv in levels:
        row[f"p_{lv:+d}"] = probs.get(lv, 0.0) if probs else None
    if probs:
        total = sum(probs.values()) or 1.0
        row["level_most_likely"] = max(probs, key=probs.get)
        row["level_expected"] = sum(lv * p for lv, p in probs.items()) / total
        row["p_zero"] = probs.get(0, 0.0) / total
    return row


def build_answers_table(out_dir, spec):
    qs = {q["id"]: q for q in spec["questions"]}
    rows = []
    for path in sorted(out_dir.glob("responses_*.jsonl")):
        for rec in map(json.loads, path.open(encoding="utf-8")):
            if rec.get("error"):
                continue
            for qid, answer in (rec.get("answers") or {}).items():
                if qid not in qs:
                    continue
                rows.append({"item_id": rec["item_id"], "view": rec["view"], "question_id": qid,
                             "question_type": qs[qid]["type"], "model": rec.get("model"),
                             "provider": rec.get("provider"),
                             **flatten_answer(qs[qid], answer)})
    table = pd.DataFrame(rows)
    table.to_csv(out_dir / "answers.csv", index=False)
    return table


# ----------------------------------------------------------------------------
# API
# ----------------------------------------------------------------------------
def post_decision(session, payload, api_key, timeout=120, tries=6):
    import requests
    wait = 2.0
    for attempt in range(1, tries + 1):
        try:
            r = session.post(ENDPOINT, json=payload, timeout=timeout,
                             headers={"Authorization": f"Bearer {api_key}",
                                      "Content-Type": "application/json"})
        except requests.RequestException as e:
            if attempt == tries:
                return None, f"network error: {e}"
        else:
            if r.status_code == 200:
                return r.json(), None
            if r.status_code not in RETRY_STATUS or attempt == tries:
                return None, f"HTTP {r.status_code}: {r.text[:500]}"
            retry_after = r.headers.get("Retry-After")
            if retry_after and retry_after.isdigit():
                wait = max(wait, float(retry_after))
        time.sleep(wait)
        wait = min(wait * 2, 60)
    return None, "retries exhausted"


def load_env_file(path):
    """Set KEY=VALUE lines from a .env file, without overriding the environment.
    Values are never printed."""
    path = Path(path)
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.removeprefix("export ").split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True)
    ap.add_argument("--results-root", type=Path, default=ROOT / "results")
    ap.add_argument("--analysis-dir", type=Path,
                    help="the run's 01_preproc.py output folder (default: <results-root>/nlp_analysis/<run>)")
    ap.add_argument("--model", default=DEFAULT_MODEL,
                    help="OpenRouter model id; a dated id (e.g. baseten/bison-1-20261120) pins the version")
    ap.add_argument("--questions", type=Path, default=DEFAULT_QUESTIONS)
    ap.add_argument("--views", nargs="+", default=list(VIEWS), choices=VIEWS)
    which = ap.add_mutually_exclusive_group(required=True)
    which.add_argument("--pilot", type=int, metavar="N", help="deterministic pilot sample of N items")
    which.add_argument("--all", action="store_true", help="every item")
    which.add_argument("--items", type=Path, help="file with one item_id per line")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--max-cost", type=float, default=2.0,
                    help="stop starting new requests once the reported cost (USD) passes this")
    ap.add_argument("--deny-data-collection", action="store_true",
                    help="only route to providers that do not store or train on the data")
    ap.add_argument("--dry-run", action="store_true", help="print one request and the cost estimate; send nothing")
    args = ap.parse_args()

    analysis = args.analysis_dir or args.results_root / "nlp_analysis" / args.run
    items_dir = analysis / "decision_items"
    spec = load_questions(args.questions)
    questions = api_questions(spec)
    items = pd.read_json(items_dir / "items.jsonl", lines=True)
    out_dir = analysis / "decision_runs" / f"{args.model.replace('/', '-')}__{spec['version']}"

    if args.pilot:
        ids = pilot_sample(items, args.pilot)
    elif args.items:
        ids = [l.strip() for l in args.items.read_text().splitlines() if l.strip()]
    else:
        ids = list(items["item_id"])

    states = {v: load_states(items_dir, v) for v in args.views}
    jobs = [(v, i) for v in args.views for i in ids if i in states[v]]
    payload_of = lambda v, i: {"model": args.model, "state": states[v][i], "questions": questions,
                               **({"provider": {"data_collection": "deny"}}
                                  if args.deny_data_collection else {})}

    chars = sum(len(json.dumps(payload_of(v, i))) for v, i in jobs)
    price = PRICE_PER_M_INPUT.get(args.model.rsplit("-2", 1)[0], PRICE_PER_M_INPUT.get(args.model))
    print(f"{len(ids)} items x {len(args.views)} views = {len(jobs)} requests, "
          f"~{chars / 4 / 1e6:.2f}M input tokens"
          + (f", ~${chars / 4 / 1e6 * price:.2f}" if price else ""))
    if args.dry_run:
        v, i = jobs[0]
        example = payload_of(v, i)
        example["state"] = {k: (s[:300] + f"... [{len(s)} chars]" if len(s) > 300 else s)
                            for k, s in example["state"].items()}
        print(json.dumps(example, indent=2, ensure_ascii=False))
        print("DRY RUN: nothing sent.")
        return

    # Key from the shell, else the repo's .env (gitignored), else the VM's
    # private env file (HONEYVAL_ENV_FILE, as used by run_honeyval.sh).
    load_env_file(ROOT / ".env")
    load_env_file(os.environ.get("HONEYVAL_ENV_FILE", "/work/honeyval_project/.secrets/honeyval.env"))
    api_key = os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        sys.exit("OPENROUTER_API_KEY is not set: add OPENROUTER_API_KEY=... to .env in the repo root")
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.pilot:
        (out_dir / "pilot_item_ids.txt").write_text("\n".join(ids) + "\n")
    (out_dir / "questions_sent.json").write_text(json.dumps(questions, indent=2))

    # Cache: skip (view, item) pairs that already have an answer to this exact request.
    done = set()
    for v in args.views:
        path = out_dir / f"responses_{v}.jsonl"
        if path.exists():
            for rec in map(json.loads, path.open(encoding="utf-8")):
                if not rec.get("error"):
                    done.add((v, rec["item_id"], rec["request_sha"]))
    todo = [(v, i) for v, i in jobs if (v, i, request_hash(payload_of(v, i))) not in done]
    print(f"{len(jobs) - len(todo)} cached, {len(todo)} to send")

    import requests
    session = requests.Session()
    lock = threading.Lock()
    spent = [0.0]
    stop = threading.Event()
    n_ok, permanent_errors = [0], []

    def work(view, item_id):
        if stop.is_set():
            return "skipped"
        payload = payload_of(view, item_id)
        started = time.time()
        body, error = post_decision(session, payload, api_key)
        rec = {"item_id": item_id, "view": view, "request_sha": request_hash(payload),
               "model_requested": args.model, "time": started,
               "latency_s": round(time.time() - started, 2), "error": error}
        if body:
            rec.update(model=body.get("model"), provider=body.get("provider"), id=body.get("id"),
                       answers=body.get("answers"), usage=body.get("usage"))
        with lock:
            with (out_dir / f"responses_{view}.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            spent[0] += float(((body or {}).get("usage") or {}).get("cost") or 0)
            if spent[0] > args.max_cost:
                stop.set()
            if error is None:
                n_ok[0] += 1
            elif any(error.startswith(f"HTTP {s}:") for s in PERMANENT_STATUS):
                permanent_errors.append(error)
                if n_ok[0] == 0 and len(permanent_errors) >= FAIL_FAST_AFTER:
                    stop.set()
        return "error" if error else "ok"

    counts = {}
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(work, v, i) for v, i in todo]
        for n, fut in enumerate(as_completed(futures), 1):
            status = fut.result()
            counts[status] = counts.get(status, 0) + 1
            if n % 25 == 0 or n == len(futures):
                print(f"{n}/{len(futures)} {counts} cost ${spent[0]:.4f}", flush=True)
    if stop.is_set() and n_ok[0] == 0 and permanent_errors:
        print(f"Stopped after {len(permanent_errors)} failed requests and no successful one. "
              f"First error:\n  {permanent_errors[0]}")
    elif stop.is_set():
        print(f"Stopped: reported cost passed --max-cost {args.max_cost}. Rerun to continue.")
    table = build_answers_table(out_dir, spec)
    print(f"{len(table)} answers → {out_dir / 'answers.csv'}")
    if counts.get("error"):
        print(f"{counts['error']} requests failed; see 'error' in responses_*.jsonl. Rerun to retry them.")


if __name__ == "__main__":
    main()
