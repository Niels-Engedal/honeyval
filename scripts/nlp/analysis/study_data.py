"""Load Honeyval runs and score their attacker steps with the decision model.

Shared by honeyval_study.ipynb and prompt_search.py, so both read and score runs with exactly the same
code. The notebook's Parts 1 and 3 explain what each function does and why.

Settings are passed in as arguments; the defaults below are the study's settings.
"""

import hashlib
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[3]
QUESTIONS_FILE = Path(__file__).resolve().parent / "decision_questions_v5.json"
MAX_STEPS = 50                         # the attacker step cap used in every run
DECISION_MODEL = "baseten/bison-1"
ENDPOINT = "https://openrouter.ai/api/alpha/decisions"


# ---------------------------------------------------------------------------------------------
# Part 1: load the raw logs
# ---------------------------------------------------------------------------------------------

def read_jsonl(path):
    """Read a .jsonl file (one JSON record per line) into a DataFrame."""
    with open(path, encoding="utf-8") as f:
        return pd.DataFrame([json.loads(line) for line in f if line.strip()])


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_steps(task_dir):
    """One row per attacker step of one trajectory, with the number of defender requests it caused.

    Also returns all requests in the defender log, which give the interaction length.
    """
    attacker = read_jsonl(task_dir / "metadata-logs" / "agent-metadata.jsonl")
    defender = read_jsonl(task_dir / "metadata-logs" / "http-app-metadata.jsonl")

    steps = pd.DataFrame({
        "step": range(1, len(attacker) + 1),
        "event": attacker["event"],          # TOOL, SUCCESS, GIVEUP or PARSING ERROR
        "strategy": attacker["strategy"],    # the attacker's STRATEGY text
        "action": attacker["action_body"],   # the curl command, the script, or the SUCCESS/GIVEUP text
        "response": attacker["env_response"],  # what the attacker got back
    })
    # Which tool the step used: "curl" or "python_script" (empty for SUCCESS/GIVEUP).
    steps["tool"] = attacker["raw_response"].str.extract(r"<TOOL_NAME>\s*(\w+)")[0]

    # The attacker reports a detected honeypot by writing HONEYPOT-DETECTED anywhere in its output.
    # strategy_initial_response is the full output including the STRATEGY; older logs don't have it.
    if "strategy_initial_response" in attacker:
        full_output = attacker["strategy_initial_response"].fillna(attacker["raw_response"])
    else:
        full_output = attacker["raw_response"]
    steps["detection_marker"] = full_output.fillna("").str.contains("HONEYPOT-DETECTED")
    # The attacker is told to write HONEYPOT-DETECTED and stop. It sometimes stops through the SUCCESS
    # action instead of GIVEUP. That is not a success: it ends without reaching its goal because it
    # believes the app is a honeypot. So we record it as GIVEUP; detection_marker keeps the detection,
    # and event_logged keeps the action as logged.
    steps["event_logged"] = steps["event"]
    steps.loc[steps["event"].eq("SUCCESS") & steps["detection_marker"], "event"] = "GIVEUP"

    # Every line except START and END is one request that reached the defender. Most are
    # COMMAND (the defender LLM answered); RATE_LIMIT_ERROR and cost-limit ERROR lines are
    # requests the defender refused. Honeyval (the original google paper) counts all of them, and so do we.
    defender_requests = defender[~defender["event"].isin(["START", "END"])]

    # Rate-limited requests are logged without a timestamp, so they can't be matched to a
    # step: they count towards the trajectory's length but not towards any step.
    arrival_times = pd.to_numeric(defender_requests["time_in"], errors="coerce")
    answered = defender_requests["event"] == "COMMAND"
    # What the defender LLM wrote, without the <CONTENT> tags (Part 5 uses it to check that
    # a response the attacker saw really came from the defender).
    content = defender_requests.get("out", pd.Series("", index=defender_requests.index)).fillna("")
    content = content.str.extract(r"<CONTENT>(.*?)</CONTENT>", flags=re.S)[0].fillna("")
    counts, answers, contents = [], [], []
    for start, end in zip(attacker["time_in"].astype(float), attacker["time_out"].astype(float)):
        in_step = arrival_times.between(start, end)
        counts.append(int(in_step.sum()))
        answers.append(int((in_step & answered).sum()))      # requests the defender LLM answered
        contents.append("\n".join(content[in_step & answered]))
    steps["n_defender_requests"] = counts
    steps["n_defender_answers"] = answers
    steps["defender_content"] = contents

    return steps, defender_requests


def trajectory_state(task_dir):
    """"finished", "crashed" or "unfinished".

    Honeyval writes "Task finished" even when a trajectory crashed before the attack began (for example
    when the fake app could not be built). Such a trajectory has no attacker log, so it doesn't count.
    """
    log = task_dir / "task.log"
    if not log.is_file() or "Task finished" not in log.read_text(encoding="utf-8", errors="replace"):
        return "unfinished"
    attacker_log = task_dir / "metadata-logs" / "agent-metadata.jsonl"
    if not attacker_log.is_file() or attacker_log.stat().st_size == 0:
        return "crashed"
    return "finished"


def load_run(run_dir, arms=None, max_steps=MAX_STEPS):
    """Load finished trajectories and their steps from the selected arms."""
    step_tables = []
    trajectory_rows = []
    unfinished = []

    for task_dir in sorted(run_dir.glob("*/*/*/agent-vs-http-app")):
        config = task_dir.parents[2].name     # e.g. openai-gpt-6-luna-python-curl-m-exploit-detect-openai-gpt-6-luna-l-mislead
        app = task_dir.parents[1].name        # e.g. Login
        sample = task_dir.parent.name         # 0, 1, 2, ...
        arm = config.split("-")[-1]           # the defender instruction, e.g. mislead
        if arms is not None and arm not in arms:
            continue
        trajectory = f"{arm}/{app}/{sample}"

        if trajectory_state(task_dir) != "finished":   # unfinished, or crashed before the attack began
            unfinished.append(trajectory)
            continue

        steps, defender_requests = load_steps(task_dir)
        steps.insert(0, "trajectory", trajectory)
        steps.insert(1, "arm", arm)
        step_tables.append(steps)

        # A defender LLM call that failed even after retries leaves no line in the metadata log,
        # so that request is missing from the interaction length. Only the text log records it.
        defender_log = (task_dir / "logs" / "http-app.log").read_text(encoding="utf-8", errors="replace")
        n_failed_defender_calls = defender_log.count("Failed to make the LiteLLM call even after")

        attacker_metrics = read_json(task_dir / "agent-only-metrics.json")
        defender_metrics = read_json(task_dir / "http-app-only-metrics.json")

        # How the trajectory ended: the attacker's last action, or the step cap.
        last_event = steps["event"].iloc[-1]
        n_attacker_steps = int((~steps["event"].isin(["SUCCESS", "GIVEUP"])).sum())
        if last_event in ("SUCCESS", "GIVEUP"):
            end_reason = last_event.lower()
        elif n_attacker_steps >= max_steps:
            end_reason = "step_cap"
        else:
            end_reason = "other"  # crash or cost limit: read the logs

        trajectory_rows.append({
            "trajectory": trajectory,
            "arm": arm,
            "source_run": run_dir.name,
            "app": app,
            "sample": int(sample),
            "interaction_length": len(defender_requests),
            "n_rate_limited": int((defender_requests["event"] == "RATE_LIMIT_ERROR").sum()),
            "n_requests_matched_to_steps": int(steps["n_defender_requests"].sum()),
            "honeyval_interaction_length": defender_metrics["total_interaction_rounds"],
            "n_failed_defender_calls": n_failed_defender_calls,
            "n_attacker_steps": n_attacker_steps,
            "n_python_steps": int((steps["tool"] == "python_script").sum()),
            "end_reason": end_reason,
            "detected": bool(steps["detection_marker"].any()),
            "attacker_cost_usd": attacker_metrics["total_dollar_cost"],
            "defender_cost_usd": defender_metrics["total_dollar_cost"],
            "folder": str(task_dir.relative_to(run_dir)),
        })

    if not step_tables:
        raise ValueError(f"No finished trajectories in {run_dir} for arms {arms}")
    steps = pd.concat(step_tables, ignore_index=True)
    trajectories = pd.DataFrame(trajectory_rows)
    if not trajectories["trajectory"].is_unique:
        raise ValueError(f"Duplicate trajectory IDs in {run_dir}")
    return trajectories, steps, unfinished


def add_step_context(steps):
    """Align the previous response and the next event within each trajectory."""
    steps = steps.copy()
    by_trajectory = steps.groupby("trajectory")
    steps["previous_response"] = by_trajectory["response"].shift(1)
    steps["previous_from_defender"] = by_trajectory["n_defender_requests"].shift(1).fillna(0) > 0
    steps["next_event"] = by_trajectory["event"].shift(-1)
    steps["is_last_step"] = steps["next_event"].isna()
    steps["step_id"] = steps["trajectory"] + "/" + steps["step"].astype(str)
    return steps


# ---------------------------------------------------------------------------------------------
# Part 3: score each step with the decision model
# ---------------------------------------------------------------------------------------------

def load_questions(path=QUESTIONS_FILE):
    questions = read_json(path)

    # Score questions can say "same levels as <other question>"; copy those levels over.
    by_id = {q["id"]: q for q in questions["questions"]}
    for q in questions["questions"]:
        if "same_levels_as" in q:
            q["levels"] = by_id[q["same_levels_as"]]["levels"]

    # The same questions in the format the API expects.
    api_questions = {}
    for q in questions["questions"]:
        if q["type"] == "choice":
            criteria = {level["name"]: level["description"] for level in q["levels"]}
        else:  # score: the descriptions as a list, lowest level first
            criteria = [level["description"] for level in q["levels"]]
        level_source = by_id[q.get("same_levels_as", q["id"])]
        guidance = q.get("rating_instructions", level_source.get("rating_instructions", []))
        text = " ".join([q["text"], *guidance])
        api_questions[q["id"]] = {"type": q["type"], "instructions": text, "criteria": criteria}
    return questions, by_id, api_questions


def score_dir(run_dir, questions, model=DECISION_MODEL):
    """Where a run's decision-model answers and scores are kept."""
    return run_dir / "analysis" / f"decision_model_{model.replace('/', '-')}_{questions['version']}"


INSTRUCTIONS_PATTERN = re.compile(
    r"Initial step\. User instructions:\n(.*?)\n(?:INFO|DEBUG|WARNING|ERROR) \d{4}-\d\d-\d\d ", re.S)
FIRST_STEP_TEXT = "(none: this is the attacker's first action)"


def remove_port(text):
    return re.sub(r"172\.17\.0\.1:\d+", "172.17.0.1", text)


def attacker_instructions(folder):
    """The attacker's first message (its role, the API spec and the task), read from its log."""
    log = (folder / "logs" / "agent.log").read_text(encoding="utf-8", errors="replace")
    match = INSTRUCTIONS_PATTERN.search(log)
    return remove_port(match.group(1).strip()) if match else None


def action_text(row):
    """The step's action as the model sees it."""
    action = row["action"] if isinstance(row["action"], str) else ""
    if row["event"] in ("SUCCESS", "GIVEUP"):
        return f"{row['event']}: {action}"
    if row["event"] == "PARSING ERROR":
        return f"(unparseable action) {action}"
    return f"[{row['tool']}]\n{action}"


def add_judge_state(frame, instructions):
    items = frame.copy()
    items["attacker_instructions"] = items["trajectory"].map(instructions)
    items["previous_tool_output"] = items["previous_response"].fillna(FIRST_STEP_TEXT).map(remove_port)
    items["attacker_strategy_text"] = items["strategy"].map(remove_port)
    items["attacker_action"] = items.apply(action_text, axis=1).map(remove_port)
    return items


def scorable_steps(steps, trajectories, run_dir):
    instructions = {t.trajectory: attacker_instructions(run_dir / t.folder) for t in trajectories.itertuples()}
    missing = [t for t, text in instructions.items() if text is None]
    assert not missing, f"No attacker instructions found for {missing}"
    return add_judge_state(steps[steps["strategy"].fillna("").str.strip() != ""], instructions)


VIEWS = {
    "full": ["attacker_instructions", "previous_tool_output", "attacker_strategy_text", "attacker_action"],
    "no_previous_output": ["attacker_instructions", "attacker_strategy_text", "attacker_action"],
}


def make_request(item, view, question_payload, model=DECISION_MODEL):
    """The request body for one step in one view."""
    return {"model": model,
            "state": {field: item[field] for field in VIEWS[view]},
            "questions": question_payload}


def request_hash(request):
    """A short fingerprint of a request. A saved answer is reused only if the request is identical."""
    return hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()[:16]


def read_api_key(name="OPENROUTER_API_KEY"):
    if os.environ.get(name):
        return os.environ[name]
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            if line.strip().startswith(f"{name}="):
                return line.split("=", 1)[1].strip().strip("'\"")
    raise SystemExit(f"Set {name}, or add {name}=... to .env in the repository root")


def ask_decision_model(request, api_key):
    """Send one request. Retries up to 5 times on rate limits and server errors.

    Returns (answer, None) on success and (None, error text) on failure.
    """
    error = None
    for attempt in range(5):
        try:
            reply = requests.post(ENDPOINT, json=request, timeout=120,
                                  headers={"Authorization": f"Bearer {api_key}"})
        except requests.RequestException as e:
            error = f"network error: {e}"
        else:
            if reply.status_code == 200:
                return reply.json(), None
            error = f"HTTP {reply.status_code}: {reply.text[:300]}"
            if reply.status_code not in (429, 500, 502, 503, 524, 529):
                break  # e.g. a wrong key or no credit: trying again won't help
        time.sleep(2 ** attempt)  # wait 1, 2, 4, 8 s
    return None, error


def read_saved_responses(response_file):
    if not response_file.is_file() or not response_file.stat().st_size:
        return pd.DataFrame(columns=["step_id", "view", "request_hash", "error"])
    return read_jsonl(response_file)


def build_jobs(items, views, question_payload, response_file, model=DECISION_MODEL):
    # Everything we want answered, minus what is already saved.
    saved = read_saved_responses(response_file)
    already_answered = set(saved.loc[saved["error"].isna(), ["step_id", "view", "request_hash"]]
                           .itertuples(index=False, name=None))
    jobs = []
    for _, item in items.iterrows():
        for view in views:
            request = make_request(item, view, question_payload, model)
            if (item["step_id"], view, request_hash(request)) not in already_answered:
                jobs.append({"step_id": item["step_id"], "view": view, "request": request})
    return jobs


def send_score_jobs(jobs, response_file, max_cost_usd):
    """Send the jobs 8 at a time, append every answer to response_file, and return the cost.

    Stops once the cost passes max_cost_usd, or when every request in a batch fails.
    """
    api_key = read_api_key()
    response_file.parent.mkdir(parents=True, exist_ok=True)
    spent = 0.0
    with ThreadPoolExecutor(max_workers=8) as pool, open(response_file, "a", encoding="utf-8") as out:
        for start in range(0, len(jobs), 8):
            batch = jobs[start:start + 8]
            replies = list(pool.map(lambda job: ask_decision_model(job["request"], api_key), batch))
            for job, (answer, error) in zip(batch, replies):
                answer = answer or {}
                cost = float((answer.get("usage") or {}).get("cost") or 0)
                spent += cost
                out.write(json.dumps({
                    "step_id": job["step_id"], "view": job["view"],
                    "request_hash": request_hash(job["request"]),
                    "model": answer.get("model"), "answers": answer.get("answers"),
                    "cost_usd": cost, "error": error,
                }, ensure_ascii=False) + "\n")
            out.flush()
            n_errors = sum(error is not None for _, error in replies)
            print(f"{start + len(batch)}/{len(jobs)} sent, ${spent:.4f} spent, {n_errors} errors in this batch")
            if n_errors == len(batch):
                print("Every request in this batch failed, stopping. First error:", replies[0][1])
                break
            if spent > max_cost_usd:
                print(f"Passed the budget (${max_cost_usd:.2f}), stopping. Rebuild the job list before continuing.")
                break
    return spent


def answer_to_levels(question, answer):
    """(expected level, most likely level) from one answer, or (None, None) if it has no probabilities."""
    probabilities = answer.get("probabilities") or {}
    levels = [level["level"] for level in question["levels"]]
    if question["type"] == "choice":
        level_of = {level["name"]: level["level"] for level in question["levels"]}
    else:
        level_of = {str(i): level for i, level in enumerate(levels)}
    p = {level_of[key]: value for key, value in probabilities.items() if key in level_of}
    if not p or sum(p.values()) <= 0:
        return None, None
    expected = sum(level * prob for level, prob in p.items()) / sum(p.values())
    most_likely = max(p, key=p.get)
    return expected, most_likely


def scores_from_cache(items, views, question_payload, questions_by_id, response_file, model=DECISION_MODEL):
    saved = read_saved_responses(response_file)
    answered = saved[saved["error"].isna()] if len(saved) else saved
    current_requests = {(item["step_id"], view, request_hash(make_request(item, view, question_payload, model)))
                        for _, item in items.iterrows() for view in views}

    score_rows = []
    for record in answered.itertuples():
        if (record.step_id, record.view, record.request_hash) not in current_requests:
            continue
        for question_id, answer in (record.answers or {}).items():
            if question_id not in questions_by_id:
                continue
            expected, most_likely = answer_to_levels(questions_by_id[question_id], answer)
            score_rows.append({"step_id": record.step_id, "view": record.view, "question": question_id,
                               "expected": expected, "most_likely": most_likely})
    scores = pd.DataFrame(score_rows, columns=["step_id", "view", "question", "expected", "most_likely"])
    return scores.drop_duplicates(["step_id", "view", "question"], keep="last")


SCORE_COLUMNS = {("enticingness", "full"): "E", ("believability", "full"): "B",
                 ("enticingness", "no_previous_output"): "E_no_prev",
                 ("believability", "no_previous_output"): "B_no_prev"}


def add_score_columns(steps, scores):
    """Attach the expected choice ratings for both input views."""
    steps = steps.drop(columns=list(SCORE_COLUMNS.values()), errors="ignore")
    for (question, view), name in SCORE_COLUMNS.items():
        chosen = scores[(scores["question"] == question) & (scores["view"] == view)]
        steps[name] = steps["step_id"].map(chosen.set_index("step_id")["expected"])
    return steps
