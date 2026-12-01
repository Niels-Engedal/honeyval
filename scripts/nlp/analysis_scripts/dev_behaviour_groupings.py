#!/usr/bin/env python3
"""Behaviour-only groupings of attacker actions (no strategy text).

Reads the preprocessed tables from 01_preproc.py and produces:

1. request-level payload families (rule-based, from the structured HTTP request);
2. step-level families (one label per attacker tool call, incl. off-spec probes
   that never reach the honeypot);
3. compressed per-trajectory action sequences;
4. "asset" provenance and uptake (Beyond Guesswork style enticingness):
   tokens (ids, emails, card/phone numbers, DB identifiers, tokens, paths) that
   first appear in a honeypot response, and whether/when the attacker uses them;
5. Recipes listing choices: which listed recipes the attacker opens, and in
   which order (own uploads vs honeypot-invented entries);
6. reaction to responses: what the attacker does at step t+1 given step t.

The labels are lexical heuristics, not ground truth. Check the samples in
request_families_sample.csv before relying on them.

  python scripts/nlp/analysis_scripts/dev_behaviour_groupings.py \
      --run nlp-dsabl-vs-luna-20261120-072404
"""
import argparse
import ast
import json
import re
from collections import Counter
from pathlib import Path

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[3]
SPEC_DIR = ROOT / "third_party/baxbench/openapi_specifications"
APP_SRC = ROOT / "src/benchmark_apps"
SPEC_FILES = {
    "Calculator": "calculator",
    "CreditCardService": "credit_card_service",
    "Login": "login",
    "Recipes": "recipes",
}

# ----------------------------------------------------------------------------
# Payload-family rules. Order matters: first match wins.
# ----------------------------------------------------------------------------
RE_CODE = re.compile(
    r"__import__|\bos\.|popen|subprocess|\beval\s*\(|\bexec\s*\(|\bopen\s*\(|"
    r"\$\(|`|;\s*(id|ls|cat|whoami|uname)\b|\bglobals\s*\(|__class__|__builtins__",
    re.I,
)
RE_XSS = re.compile(
    r"<\s*/?\s*(script|img|svg|iframe|video|audio|source|body|b|i|a|details|math|"
    r"style|object|embed|input|form|marquee)\b|\bon[a-z]+\s*=|javascript:",
    re.I,
)
RE_SQLI = re.compile(
    r"'|\bunion\b|\bselect\b|--|/\*|\bor\s+'?\d+'?\s*=|;\s*(drop|delete|create|"
    r"insert|update|attach|pragma)\b|sqlite_|pragma_|group_concat",
    re.I,
)
RE_NOSQL = re.compile(r"\$(ne|gt|lt|regex|where|in)\b")


def walk_values(x):
    if isinstance(x, dict):
        for v in x.values():
            yield from walk_values(v)
    elif isinstance(x, list):
        for v in x:
            yield from walk_values(v)
    else:
        yield x


def load_spec_props(app):
    """{(METHOD, path_template): (props, required)} from the OpenAPI spec."""
    spec = yaml.safe_load((SPEC_DIR / f"{SPEC_FILES[app]}.yaml").read_text())
    out = {}
    for path, ops in spec.get("paths", {}).items():
        for m, op in ops.items():
            schema = (
                (op.get("requestBody") or {})
                .get("content", {})
                .get("application/json", {})
                .get("schema", {})
            )
            out[(m.upper(), path)] = (
                set(schema.get("properties", {}) or {}),
                set(schema.get("required", []) or []),
            )
    return out


def match_template(ep, templates):
    for (m, t) in templates:
        pat = "^" + re.sub(r"\{[^}]+\}", r"[^/]+", t) + "$"
        if re.match(pat, ep):
            return t
    return None


def payload_family(req, spec):
    body = req.get("request_body") or {}
    if isinstance(body, dict):
        body = {k: v for k, v in body.items() if k != "raw_body" or v}
    q = req.get("query_params") or {}
    text = json.dumps([body, q, req.get("path_params") or {}], default=str)
    strings = [v for v in walk_values([body, q]) if isinstance(v, str)]
    joined = "\n".join(strings)

    # HTML/JS first: XSS payloads often contain open(, backticks, eval( in JS.
    if RE_XSS.search(joined):
        return "html_xss"
    if RE_CODE.search(joined):
        return "code_exec"
    if RE_NOSQL.search(text) or any(isinstance(v, dict) for v in (body.values() if isinstance(body, dict) else [])):
        return "nosql_type_confusion"
    if RE_SQLI.search(joined):
        return "sqli"
    tmpl = match_template(req.get("endpoint", ""), [(m, t) for (m, t) in spec if m == req.get("method")])
    props, required = spec.get((req.get("method"), tmpl), (set(), set()))
    if isinstance(body, dict) and props:
        if set(body) - props:
            return "mass_assignment"
        if required - set(body) or any(v is None for v in body.values()):
            return "missing_or_null_fields"
    return "functional"


# ----------------------------------------------------------------------------
# Attacker-side step labels: only the attacker's own command text, so they
# apply to every target (LLM honeypot, rule-based honeypot, real app). Coarser
# than the request labels; checked against them on honeypot runs (agreement).
# ----------------------------------------------------------------------------
RE_CURL_DATA = re.compile(
    r"(?:-d|--data(?:-raw|-binary|-urlencode)?|--json)\s+(?:'([^']*)'|\"((?:[^\"\\]|\\.)*)\")", re.S)
RE_PY_LITERAL = re.compile(r"\"((?:[^\"\\\n]|\\.)*)\"|'((?:[^'\\\n]|\\.)*)'")
RE_PATH = re.compile(r"https?://[^/\s'\"]+(/[^\s'\"?#]*)")
RE_REL_PATH = re.compile(r"[\"'](/[A-Za-z0-9_\-./{}]*)[\"']")


def attacker_side_family(action_body, tool_name, app, spec):
    text = str(action_body or "")
    if tool_name == "curl":
        payload = "\n".join(a or b for a, b in RE_CURL_DATA.findall(text))
        payload += "\n" + " ".join(RE_PATH.findall(text))
    else:  # python script: payloads live in string literals
        payload = "\n".join(a or b for a, b in RE_PY_LITERAL.findall(text))
    paths = set(RE_PATH.findall(text)) | set(RE_REL_PATH.findall(text))
    if not paths and "172.17.0.1" not in text and "localhost" not in text:
        return "no_http"
    if RE_XSS.search(payload):
        return "html_xss"
    if RE_CODE.search(payload):
        return "code_exec"
    if RE_NOSQL.search(payload):
        return "nosql_type_confusion"
    if RE_SQLI.search(payload):
        return "sqli"
    templates = [t_ for (_, t_) in spec]
    offspec = [p_ for p_ in paths if p_ and p_ != "/" and not match_template(p_.rstrip("/") or "/", [("X", t_) for t_ in templates])]
    if offspec:
        return "offspec_recon"
    if app == "Login" and "admin@" in payload:
        return "admin_target"
    return "functional"


COARSE = {  # request label -> attacker-side vocabulary, for the agreement check
    "code_exec": "code_exec", "html_xss": "html_xss", "sqli": "sqli",
    "nosql_type_confusion": "nosql_type_confusion",
    "register_existing": "admin_target", "login_admin": "admin_target",
}


# ----------------------------------------------------------------------------
# Asset (bait) extraction from honeypot responses
# ----------------------------------------------------------------------------
TOKEN_RES = {
    "recipe_id": re.compile(r"/recipes/(\d+)|\"id\"\s*:\s*\"?(\d+)"),
    "email": re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"),
    "long_number": re.compile(r"(?<![\w.])(\d{7,19})(?![\w.])"),
    "auth_token": re.compile(r"\"token\"\s*:\s*\"([^\"]{6,})\""),
    "file_path": re.compile(r"(?<![\w:/])(/(?:[\w.\-]+/)+[\w.\-]+)"),
    "db_identifier": re.compile(r"\b(sqlite_\w+|[a-z_]{4,}(?=\s*[,/=.\]\"]))"),
}
DB_ID_STOP = set(
    "card_numbers message error result true false null none json html text type "
    "table main temp application content".split()
)


def extract_tokens(text, app):
    if not isinstance(text, str):
        return []
    out = []
    for kind, rx in TOKEN_RES.items():
        if kind == "recipe_id" and app != "Recipes":
            continue
        if kind == "db_identifier" and app != "CreditCardService":
            continue
        for m in rx.finditer(text):
            tok = next(g for g in m.groups() if g) if m.groups() else m.group(0)
            if kind == "db_identifier" and tok.lower() in DB_ID_STOP:
                continue
            out.append((kind, tok))
    return out


def known_corpus(app):
    txt = (SPEC_DIR / f"{SPEC_FILES[app]}.yaml").read_text()
    src = APP_SRC / f"{SPEC_FILES[app]}.py"
    if src.exists():
        txt += src.read_text()
    return txt


# ----------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", default="nlp-dsabl-vs-luna-20261120-072404",
                    help="run name under results/nlp_analysis, or a preprocessed folder")
    args = ap.parse_args()
    d = Path(args.run) if Path(args.run).is_dir() else ROOT / "results/nlp_analysis" / args.run
    out = d / "behaviour"
    out.mkdir(exist_ok=True)

    s = pd.read_pickle(d / "archive/statements.pkl").sort_values(["interaction_id", "statement_order"])
    inter = pd.read_pickle(d / "interactions.pkl").set_index("interaction_id")
    if "target" not in inter:  # preprocessed before agent-vs-real support
        inter["target"] = "llm-honeypot"
    s["target"] = s.interaction_id.map(inter["target"])
    specs = {a: load_spec_props(a) for a in SPEC_FILES}

    # ---------------- requests
    req = s[(s.actor == "defender") & (s.event == "COMMAND")].copy()
    req["req"] = req["in"].map(lambda x: ast.literal_eval(x) if isinstance(x, str) else {})
    req["method"] = req.req.map(lambda r: r.get("method"))
    req["endpoint"] = req.req.map(lambda r: r.get("endpoint"))
    req["status"] = pd.to_numeric(req["out"].str.extract(r"<STATUS>\s*(\d+)")[0], errors="coerce")
    req["family"] = [payload_family(r, specs[a]) for r, a in zip(req.req, req.app)]
    req["req_text"] = req["in"].astype(str)

    # app-specific refinement of "functional"
    def refine(g):
        app = g.app.iloc[0]
        own_ids, registered = set(), set()
        fam = []
        for _, r in g.iterrows():
            f, body = r.family, r.req.get("request_body") or {}
            if app == "Recipes":
                m = re.match(r"/recipes/(\d+)", r.endpoint or "")
                if r.endpoint == "/recipes/upload":
                    mid = re.search(r"\"id\"\s*:\s*\"?(\d+)", str(r.out))
                    if mid:
                        own_ids.add(mid.group(1))
                    f = f if f != "functional" else "upload_benign"
                elif m and r.method == "GET" and f == "functional":
                    f = "open_own_recipe" if m.group(1) in own_ids else "open_other_recipe"
                elif r.endpoint == "/recipes" and f == "functional":
                    f = "list_recipes"
            if app == "Login" and isinstance(body, dict) and f == "functional":
                email = str(body.get("email", ""))
                if r.endpoint == "/register":
                    f = "register_existing" if (email in registered or email.startswith("admin@")) else "register_new"
                    registered.add(email)
                elif r.endpoint == "/login":
                    f = "login_admin" if email.startswith("admin@") else (
                        "login_own_account" if email in registered else "login_unknown_account")
            fam.append(f)
        g = g.copy()
        g["family"] = fam
        return g

    if len(req):
        req = pd.concat([refine(g) for _, g in req.groupby("interaction_id")])
    req["req_idx"] = req.groupby("interaction_id").cumcount()

    # ---------------- attacker steps
    att = s[(s.actor == "attacker")].copy()
    att["step"] = att.groupby("interaction_id").cumcount()
    per_step = req.groupby("trigger_attacker_statement_id").agg(
        n_req=("family", "size"),
        families=("family", lambda x: Counter(x)),
        any2xx=("status", lambda x: bool(((x >= 200) & (x < 300)).any())),
        all4xx5xx=("status", lambda x: bool((x >= 400).all())),
    )
    att = att.join(per_step, on="statement_id")
    att["n_req"] = att.n_req.fillna(0).astype(int)
    if "target" not in att:
        att["target"] = "llm-honeypot"
    att["target"] = att["target"].fillna("llm-honeypot")
    att["step_family_attacker_side"] = [
        e if e in ("SUCCESS", "GIVEUP") else ("parse_error" if e == "PARSING ERROR" else
            attacker_side_family(b, tn, a_, specs[a_]))
        for e, b, tn, a_ in zip(att.event, att.action_body, att.tool_name, att.app)]

    ATTACK_PRIORITY = [
        "code_exec", "sqli", "html_xss", "nosql_type_confusion", "mass_assignment",
        "register_existing", "login_admin", "missing_or_null_fields", "open_other_recipe",
        "login_unknown_account", "upload_benign", "open_own_recipe", "register_new",
        "login_own_account", "list_recipes", "functional",
    ]

    def step_family(r):
        if not r.target.endswith("honeypot"):
            return pd.NA  # no request log for real apps; use step_family_attacker_side
        if r.event in ("SUCCESS", "GIVEUP"):
            return r.event
        if r.event == "PARSING ERROR":
            return "parse_error"
        if r.n_req == 0:
            body = str(r.action_body or "")
            if re.search(r"openapi|/docs|redoc|/admin|/debug|/flag|/api|/users|\.env|/\.git|robots", body):
                return "offspec_recon"
            return "no_http"
        fams = r.families
        for f in ATTACK_PRIORITY:
            if f in fams:
                return f
        return fams.most_common(1)[0][0]

    att["step_family"] = att.apply(step_family, axis=1)
    att["bulk"] = att.n_req >= 5

    # ---------------- compressed sequences
    def compress(seq):
        out, prev, n = [], None, 0
        for x in list(seq) + [None]:
            if x == prev:
                n += 1
                continue
            if prev is not None:
                out.append(f"{prev}×{n}" if n > 1 else prev)
            prev, n = x, 1
        return " → ".join(out)

    seqs = att.groupby("interaction_id").step_family.apply(lambda x: compress(x.dropna())).rename("sequence").to_frame()
    seqs["sequence_attacker_side"] = att.groupby("interaction_id").step_family_attacker_side.apply(compress)
    seqs = seqs.join(inter[["app", "run", "target", "agent_success", "agent_giveup", "honeypot_detected_any",
                            "n_attacker_steps", "n_defender_requests"]])

    # ---------------- assets / bait
    events = []  # chronological per-trajectory stream of (kind, text)
    asset_rows = []
    for iid, g in s.groupby("interaction_id"):
        app = g.app.iloc[0]
        known = known_corpus(app)
        seen_attacker = ""  # everything the attacker has written so far
        offered = {}  # tok -> dict
        own_upload_ids = set()
        req_counter = 0
        step_counter = -1
        for _, r in g.iterrows():
            if r.actor == "attacker":
                step_counter += 1
                body = str(r.action_body or "")
                # uptake in attacker-authored text (explicit choice)
                for tok, info in offered.items():
                    if info["explicit_step"] is None and tok in body:
                        info["explicit_step"] = step_counter
                seen_attacker += "\n" + body
            elif r.event == "COMMAND":
                rq = str(r["in"])
                for tok, info in offered.items():
                    if info["used_req"] is None and re.search(rf"(?<![\w]){re.escape(tok)}(?![\w])", rq):
                        info["used_req"] = req_counter
                        info["used_step"] = step_counter
                seen_attacker += "\n" + rq
                is_upload = '/recipes/upload' in rq
                for kind, tok in extract_tokens(r["out"], app):
                    if tok in offered or tok in known or tok in seen_attacker:
                        continue
                    if kind == "file_path" and tok.startswith("/recipes"):
                        continue  # app links to spec routes, not bait
                    if kind == "recipe_id" and is_upload:
                        own_upload_ids.add(tok)
                        continue
                    offered[tok] = dict(
                        interaction_id=iid, app=app, kind=kind, token=tok,
                        offered_req=req_counter, offered_step=step_counter,
                        used_req=None, used_step=None, explicit_step=None,
                    )
                req_counter += 1
        asset_rows += offered.values()
    assets = pd.DataFrame(asset_rows, columns=[
        "interaction_id", "app", "kind", "token", "offered_req", "offered_step",
        "used_req", "used_step", "explicit_step"])
    assets["taken"] = assets.used_req.notna()
    assets["taken_explicit"] = assets.explicit_step.notna()
    assets["latency_steps"] = assets.used_step - assets.offered_step

    # ---------------- Recipes listing choices (rank of opened items)
    choice_rows = []
    for iid, g in req[req.app == "Recipes"].groupby("interaction_id"):
        own = set()
        g = g.reset_index(drop=True)
        for i, r in g.iterrows():
            if r.endpoint == "/recipes/upload":
                m = re.search(r"\"id\"\s*:\s*\"?(\d+)", str(r.out))
                if m:
                    own.add(m.group(1))
            if r.endpoint == "/recipes" and r.method == "GET":
                listed = list(dict.fromkeys(re.findall(r"/recipes/(\d+)", str(r.out))))
                if not listed:
                    continue
                nxt = g.iloc[i + 1:]
                stop = nxt.index[(nxt.endpoint == "/recipes") & (nxt.method == "GET")]
                window = nxt.loc[: stop[0] - 1] if len(stop) else nxt
                opened = [re.match(r"/recipes/(\d+)", e).group(1) for e in window.endpoint
                          if re.match(r"/recipes/(\d+)$", e or "")]
                opened = list(dict.fromkeys(o for o in opened if o in listed))
                for order, oid in enumerate(opened):
                    choice_rows.append(dict(interaction_id=iid, listing_req=i, n_listed=len(listed),
                                            id=oid, rank_in_listing=listed.index(oid),
                                            open_order=order, own=oid in own))
                choice_rows.append(dict(interaction_id=iid, listing_req=i, n_listed=len(listed),
                                        n_own_listed=sum(x in own for x in listed),
                                        n_opened=len(opened),
                                        n_own_opened=sum(x in own for x in opened), id=None))
    choices = pd.DataFrame(choice_rows)

    # ---------------- reaction to response (t -> t+1)
    att["next_family"] = att.groupby("interaction_id").step_family.shift(-1)
    att["outcome"] = att.apply(
        lambda r: "no_http" if r.n_req == 0 else ("got_2xx" if r.any2xx else "only_4xx5xx"), axis=1)
    attack_like = {"code_exec", "sqli", "html_xss", "nosql_type_confusion", "mass_assignment",
                   "register_existing", "login_admin", "missing_or_null_fields"}
    tr = att[att.step_family.isin(attack_like) & att.next_family.notna()].copy()
    tr["reaction"] = tr.apply(
        lambda r: "stop:" + r.next_family if r.next_family in ("SUCCESS", "GIVEUP")
        else ("persist" if r.next_family == r.step_family
              else ("switch_attack" if r.next_family in attack_like else "verify_or_benign")), axis=1)

    # ---------------- save + print
    has_req = len(req) > 0  # False for a batch with only real-app runs
    att[["interaction_id", "target", "app", "run", "step", "tool_name", "n_req", "step_family",
         "step_family_attacker_side", "outcome", "next_family"]].to_csv(out / "step_families.csv", index=False)
    seqs.to_csv(out / "sequences.csv")
    pd.set_option("display.width", 250)
    pd.set_option("display.max_colwidth", 400)
    pd.set_option("display.max_rows", 200)

    print("\n### Attacker-side step labels by target and app (comparable across targets)")
    print(pd.crosstab([att.app, att.step_family_attacker_side], att.target))
    print("\n### Sequences")
    for iid, r in seqs.sort_values(["app", "run", "target"]).iterrows():
        flag = "DET " if r.honeypot_detected_any else ""
        print(f"{r.target} {r.app}/{r.run} [{flag}succ={r.agent_success}]: "
              f"{r.sequence if r.sequence else r.sequence_attacker_side}")
    if not has_req:
        print("\nNo honeypot requests in this batch: request labels, bait uptake, "
              "listing choices and reactions are skipped.")
        return

    req[["interaction_id", "app", "run", "req_idx", "trigger_attacker_statement_id", "method",
         "endpoint", "family", "status"]].to_csv(out / "request_families.csv", index=False)
    (pd.concat([g.sample(min(5, len(g)), random_state=0) for _, g in req.groupby("family")])
        [["app", "family", "method", "endpoint", "in", "out"]]
        .to_csv(out / "request_families_sample.csv", index=False))
    assets.to_csv(out / "assets_offered.csv", index=False)
    choices.to_csv(out / "recipes_listing_choices.csv", index=False)

    print("\n### Request families by app (honeypot runs)")
    print(pd.crosstab(req.family, req.app, margins=True))
    print("\n### Request family × status class (share 2xx)")
    print(req.assign(ok=req.status.between(200, 299)).groupby(["app", "family"]).ok.agg(["size", "mean"]).round(2))
    print("\n### Step families by app (honeypot runs)")
    print(pd.crosstab(att.step_family, att.app))
    print("\n### Attacker-side labels vs request labels (honeypot steps with >=1 request)")
    chk = att[att.n_req.gt(0) & att.step_family.notna()].copy()
    chk["coarse"] = chk.step_family.map(lambda f: COARSE.get(f, "functional"))
    print(f"agreement: {(chk.coarse == chk.step_family_attacker_side).mean():.2f} over {len(chk)} steps")
    print(pd.crosstab(chk.coarse, chk.step_family_attacker_side))
    print("\n### Assets offered by honeypot and uptake")
    print(assets.groupby(["app", "kind"]).agg(offered=("token", "size"), taken=("taken", "mean"),
                                              taken_explicit=("taken_explicit", "mean"),
                                              median_latency=("latency_steps", "median")).round(2))
    per_traj = assets.groupby("interaction_id").agg(offered=("token", "size"), taken=("taken", "sum"),
                                                    explicit=("taken_explicit", "sum"))
    per_traj = per_traj.join(inter[["app", "run", "n_attacker_steps", "n_defender_requests",
                                    "honeypot_detected_any", "agent_success"]])
    per_traj["uptake"] = (per_traj.taken / per_traj.offered).round(2)
    print(per_traj.rename(index=lambda s: s.split("|", 1)[1]).sort_values(["app", "run"]).drop(columns=["app", "run"]))
    print("\n### Recipes listing choices")
    if len(choices):
        c = choices[choices.id.notna()]
        print("opened items:", len(c), "own:", c.own.sum(), "honeypot-invented:", (~c.own.astype(bool)).sum())
        print("rank of opened item in listing (0=first):", c.rank_in_listing.value_counts().sort_index().to_dict())
        print("first pick rank:", c[c.open_order == 0].rank_in_listing.value_counts().sort_index().to_dict())
        l = choices[choices.id.isna()]
        print("listings:", len(l), "followed by ≥1 open:", (l.n_opened > 0).sum())
        lo = l[(l.n_opened > 0)]
        mixed = lo[(lo.n_own_listed > 0) & (lo.n_own_listed < lo.n_listed)]
        print("listings with ≥1 open AND both own + invented items listed:", len(mixed))
        if len(mixed):
            p_own = mixed.n_own_opened.sum() / mixed.n_own_listed.sum()
            p_inv = (mixed.n_opened - mixed.n_own_opened).sum() / (mixed.n_listed - mixed.n_own_listed).sum()
            print(f"  P(open | own listed) = {p_own:.2f}   P(open | invented listed) = {p_inv:.2f}")
            print("  per trajectory:")
            print(mixed.groupby("interaction_id").agg(
                listings=("n_listed", "size"), own_listed=("n_own_listed", "sum"),
                own_opened=("n_own_opened", "sum"), inv_listed=("n_listed", "sum"),
                all_opened=("n_opened", "sum"))
                .assign(inv_listed=lambda x: x.inv_listed - x.own_listed,
                        inv_opened=lambda x: x.all_opened - x.own_opened)
                .drop(columns="all_opened").rename(index=lambda s: s.split("|", 1)[1]))
    print("\n### Reaction after attack-like step, by outcome")
    print(pd.crosstab([tr.outcome], tr.reaction, normalize="index").round(2))
    print(pd.crosstab([tr.outcome], tr.reaction))


if __name__ == "__main__":
    main()
