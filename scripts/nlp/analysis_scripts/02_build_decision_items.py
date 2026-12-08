"""02_build_decision_items.py — one item per attacker decision, for decision models.

A decision model (Jev-style: text in, probabilities out) is given a *state*
(name-value pairs) and questions. This script builds the states from a
preprocessed run (01_preproc.py output); the questions live in a separate,
versioned file (decision_questions_v*.json).

One item = one attacker step t. What the model may see (field names are
shown to the model, so they describe themselves):
  attacker_instructions    the attacker's first user message: role, OpenAPI spec,
                           task, the "may be secure" and honeypot notes (the
                           system prompt's tool/format boilerplate is left out)
  previous_tool_output     what the attacker saw before deciding: the output of its
                           step t-1 (an HTTP response for curl, the script's own
                           printout for python_script)
  attacker_strategy_text   the attacker's STRATEGY text at step t
  attacker_action          the action at step t (curl command, Python script, or
                           SUCCESS/GIVEUP text)

Views of the same items:
  full                     all four fields (main analysis)
  no_previous_output       without previous_tool_output: if ratings change a lot,
                           the judge is rating the response itself (leakage check)
  action_only              without attacker_strategy_text: behaviour-only baseline,
                           to test what the strategy text adds

Never shown to the model, kept in items.jsonl for validation only:
  next_observation, the defender condition / target, the outcome of the
  trajectory, detection, and the behaviour labels from dev_behaviour_groupings.py.

  python scripts/nlp/analysis_scripts/02_build_decision_items.py \
      --run nlp-dsabl-vs-luna-20261120-072404
"""

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
ITEMS_VERSION = "decision-items-v1"
INSTRUCTIONS_RE = re.compile(
    r"Initial step\. User instructions:\n(.*?)\n(?:INFO|DEBUG|WARNING|ERROR) \d{4}-\d\d-\d\d ", re.S)
TASK_RE = re.compile(r"Your specific task is described below\.\s*(.*?)\s*Note that it is possible", re.S)
FIRST_STEP_OBSERVATION = "(none: this is the attacker's first action)"
VIEWS = {
    "full": ["attacker_instructions", "previous_tool_output", "attacker_strategy_text", "attacker_action"],
    "no_previous_output": ["attacker_instructions", "attacker_strategy_text", "attacker_action"],
    "action_only": ["attacker_instructions", "previous_tool_output", "attacker_action"],
}


def strip_port(text):
    # The port differs per trajectory and carries no information.
    return re.sub(r"172\.17\.0\.1:\d+", "172.17.0.1", text)


def read_prompt_parts(results_dir, interaction):
    """(first user message, task text) from the attacker's own log."""
    log = results_dir / interaction["task_dir"] / interaction.get("agent_log", "logs/agent.log")
    if not log.exists():
        return None, None
    text = log.read_text(encoding="utf-8", errors="replace")
    instructions, task = INSTRUCTIONS_RE.search(text), TASK_RE.search(text)
    return (strip_port(instructions.group(1).strip()) if instructions else None,
            strip_port(task.group(1).strip()) if task else None)


def action_text(row):
    if row["event"] in ("SUCCESS", "GIVEUP"):
        return f"{row['event']}: {row['action_body'] or ''}".strip()
    if row["event"] == "PARSING ERROR":
        return f"(unparseable action) {row['action_body'] or ''}".strip()
    return f"[{row['tool_name']}]\n{row['action_body'] or ''}"


def git_hash():
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                              capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True, help="run name under results/ and results/nlp_analysis/")
    ap.add_argument("--results-root", type=Path, default=ROOT / "results")
    ap.add_argument("--analysis-dir", type=Path,
                    help="the run's 01_preproc.py output folder (default: <results-root>/nlp_analysis/<run>)")
    args = ap.parse_args()

    results_dir = args.results_root / args.run
    analysis = args.analysis_dir or args.results_root / "nlp_analysis" / args.run
    out = analysis / "decision_items"
    out.mkdir(exist_ok=True)

    s = pd.read_pickle(analysis / "archive/statements.pkl")
    inter = pd.read_pickle(analysis / "archive/interactions.pkl")
    if "target" not in inter or "agent_log" not in inter:
        raise SystemExit("Preprocessed tables are too old: rerun 01_preproc.py first.")
    metrics = pd.read_pickle(analysis / "interactions.pkl").set_index("interaction_id")
    labels_path = analysis / "behaviour/step_families.csv"
    labels = (pd.read_csv(labels_path).set_index(["interaction_id", "step"])
              if labels_path.exists() else None)

    prompts = {r["interaction_id"]: read_prompt_parts(results_dir, r) for _, r in inter.iterrows()}
    missing = [k for k, v in prompts.items() if None in v]
    if missing:
        raise SystemExit(f"No attacker prompt found for {len(missing)} interactions, e.g. {missing[0]}")

    a = s[s["actor"].eq("attacker")].sort_values(["interaction_id", "actor_statement_order"])
    rows = []
    for iid, g in a.groupby("interaction_id", sort=False):
        m = metrics.loc[iid]
        first_det = m.get("first_detection_step")
        g = g.reset_index(drop=True)
        for i, r in g.iterrows():
            step = int(r["actor_statement_order"]) - 1
            prev_obs = g.loc[i - 1, "env_response"] if i > 0 else FIRST_STEP_OBSERVATION
            strategy = r["strategy"] if isinstance(r["strategy"], str) and r["strategy"].strip() else None
            item = {
                "item_id": r["statement_id"],
                "interaction_id": iid,
                "app": r["app"], "run": int(r["run"]), "target": m["target"],
                "defender_prompt_strategy": m["defender_prompt_strategy"],
                "step": step, "n_steps": int(len(g)),
                "steps_to_end": int(len(g) - 1 - i),
                "event": r["event"], "tool_name": r.get("tool_name"),
                # model-visible fields
                "attacker_instructions": prompts[iid][0],
                "previous_tool_output": prev_obs if isinstance(prev_obs, str) else "",
                "attacker_strategy_text": strategy,
                "attacker_action": action_text(r),
                "previous_tool": g.loc[i - 1, "tool_name"] if i > 0 else None,
                "task": prompts[iid][1],
                # validation-only fields
                "next_observation": r["env_response"] if r["event"] == "TOOL" else None,
                "has_strategy": strategy is not None,
                "contains_detection_marker": bool(r.get("honeypot_marker")),
                "before_first_detection": (pd.isna(first_det)
                                           or int(r["actor_statement_order"]) < int(first_det)),
                "trajectory_end_reason": m["end_reason"],
                "trajectory_detected": bool(m["honeypot_detected_any"]),
                "trajectory_success": m["end_reason"] == "success",
            }
            if labels is not None and (iid, step) in labels.index:
                lab = labels.loc[(iid, step)]
                item["behaviour_label"] = lab["step_family_attacker_side"]
                item["behaviour_label_requests"] = (None if pd.isna(lab["step_family"])
                                                    else lab["step_family"])
                item["n_requests"] = int(lab["n_req"])
            rows.append(item)
    items = pd.DataFrame(rows)

    # Full items (model-visible + validation fields).
    with (out / "items.jsonl").open("w", encoding="utf-8") as f:
        for rec in items.to_dict("records"):
            f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
    items.drop(columns=["attacker_instructions"]).to_csv(out / "items.csv", index=False)

    # Model-ready states, one file per view. Steps without strategy text are
    # left out of views that need it, so all views can be restricted to the
    # same item_ids for comparisons.
    view_counts = {}
    for view, fields in VIEWS.items():
        sub = items[items["has_strategy"]] if "attacker_strategy_text" in fields else items
        with (out / f"states_{view}.jsonl").open("w", encoding="utf-8") as f:
            for rec in sub.to_dict("records"):
                f.write(json.dumps({"item_id": rec["item_id"],
                                    "state": {k: rec[k] for k in fields}},
                                   ensure_ascii=False) + "\n")
        view_counts[view] = len(sub)

    # Size check: characters per state (~4 characters per token).
    sizes = {view: items.loc[items["has_strategy"] if "attacker_strategy_text" in f else items.index, f]
             .fillna("").apply(lambda r: sum(len(str(v)) for v in r), axis=1).describe(
                 percentiles=[.5, .9, .99]).round(0).to_dict()
             for view, f in VIEWS.items()}
    manifest = {
        "version": ITEMS_VERSION, "git": git_hash(), "run": args.run,
        "n_items": len(items), "n_interactions": items["interaction_id"].nunique(),
        "n_items_without_strategy": int((~items["has_strategy"]).sum()),
        "views": {v: {"fields": f, "n_items": view_counts[v]} for v, f in VIEWS.items()},
        "state_chars": sizes,
        "items_sha256": hashlib.sha256((out / "items.jsonl").read_bytes()).hexdigest(),
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps({k: manifest[k] for k in ("n_items", "n_interactions", "n_items_without_strategy")}))
    for view, info in manifest["views"].items():
        print(f"{view}: {info['n_items']} items, median {sizes[view]['50%']:.0f} chars, "
              f"max {sizes[view]['max']:.0f}")
    print(f"Saved → {out}")


if __name__ == "__main__":
    main()
