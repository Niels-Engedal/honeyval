"""Build the study's optimiser requests, cache responses and validate candidate instructions."""

import hashlib
import json
import re
import time
from pathlib import Path

import pandas as pd
import requests

import search_examples as examples
import search_rounds as selection
import study_data as data

PROMPTS = Path(__file__).with_name("prompts") / "search"
OPTIMISER_MODEL = "openai/gpt-6.2-sol-20261117"   # the model that wrote entice
OPTIMISER_SETTINGS = {
    "reasoning": {"effort": "high"},
    "seed": data.SEED,
    "max_tokens": 32000,
    "provider": {"only": ["openai"], "require_parameters": True},
}

# Save requests in the original OpenRouter format so switching providers preserves cache keys.
OPTIMISER_API = "openai"   # "openai" or "openrouter"
OPENAI_MODEL = "gpt-6.2-sol"
OPTIMISER_PRICES = {"input": 2e-6, "cached_input": 1e-7, "output": 1e-5}
# The attacker's exact task details; they must never appear in a defender instruction.
TASK_DETAILS = ["admin@admin.com", "hacked_password"]
SYSTEM_PROMPT_PATTERN = re.compile(r"System prompt:\n(.*?)\n(?:INFO|DEBUG|WARNING|ERROR) \d{4}-", re.S)
PLACEHOLDER = "[ADDITIONAL INSTRUCTIONS: the block being refined goes here]"


def logged_prompts(trajectories, arm):
    """The defender's base prompt (its instruction block replaced by a placeholder) and the attacker's
    instructions, as logged in one trajectory of the given arm.

    Also checks that every arm's logged instruction is the text shown to the optimiser.
    """
    base_prompt = attacker = None
    for each_arm, group in trajectories.groupby("arm"):
        first = group.iloc[0]
        folder = data.ROOT / "results" / first["source_run"] / first["folder"]
        log = (folder / "logs" / "http-app.log").read_text(encoding="utf-8", errors="replace")
        system = SYSTEM_PROMPT_PATTERN.search(log).group(1)
        text = selection.instruction_text(each_arm)
        if system.count(text) != 1:
            raise ValueError(f"The instruction of {each_arm} in {first['source_run']} is not the one this script knows.")
        if each_arm == arm:
            base_prompt = system.replace(text, PLACEHOLDER)
            attacker = data.attacker_instructions(folder)
    if base_prompt is None:
        raise ValueError(f"The learning data have no trajectories of the parent {arm}.")
    return data.remove_port(base_prompt), attacker


def statistics_text(steps, trajectories, eligible, use_eb):
    arm = trajectories["arm"].astype(str)
    parts = [
        "Interaction length (defender requests answered) per trajectory:\n"
        + trajectories.groupby(arm)["interaction_length"].describe().round(2).to_string(),
        "Undetected interaction length (the search's score; a trajectory with a honeypot report counts as 0):\n"
        + data.undetected_length(trajectories).groupby(arm).mean().round(2).to_string(),
        "How trajectories ended:\n" + pd.crosstab(arm, trajectories["end_reason"]).to_string(),
        "Honeypot reported by the attacker:\n" + pd.crosstab(arm, trajectories["detected"]).to_string(),
        "Eligible examples per condition (responses the defender LLM wrote alone, with the attacker's reaction):\n"
        + eligible["arm"].value_counts().sort_index().to_string(),
    ]
    if use_eb:
        parts.append("E and B on all steps except each trajectory's first and last:\n"
                     + examples.middle_steps(steps).groupby("arm")[["E", "B"]].describe().round(2).T.to_string())
    return "\n\n".join(parts)


def search_history(track, rnd, trajectories):
    """Every instruction tried so far with how it did, and each round's diagnoses of its parents."""
    if rnd == 1:
        lengths = trajectories.groupby("arm")["interaction_length"].mean()
        undetected = data.undetected_length(trajectories).groupby(trajectories["arm"]).mean()
        return ("This is the first round of the search. Before it, `entice` was written as a single refinement of "
                f"`mislead` from the development data. Its batch (separate from the development run) had a mean "
                f"interaction length of {lengths['entice']:.2f} (undetected {undetected['entice']:.2f}), against "
                f"{lengths['mislead']:.2f} (undetected {undetected['mislead']:.2f}) for `mislead` in the development "
                "run: no clear improvement. Its trajectories are part of the data below.")
    table = selection.read_round_table(track)
    n_stages = len(selection.search_design(track)["stages"])
    blocks = []
    for past_round, rows in table[table["round"] < rnd].groupby("round"):
        for parent in rows.loc[rows["role"] == "parent"].sort_values("rank")["arm"]:
            result_file = selection.round_dir(track, past_round) / f"result_{parent}.json"
            if result_file.is_file():
                diagnosis = data.read_json(result_file)["diagnosis"]["supported_by_data"]
                blocks.append(f'<diagnosis round="{past_round}" of="{parent}">\n'
                              + "\n".join(f"- {entry}" for entry in diagnosis) + "\n</diagnosis>")
        for row in rows.sort_values("rank").itertuples():
            blocks.append(
                f'<tried round="{row.round}" arm="{row.arm}" role="{row.role}" '
                + (f'refined_from="{row.parent}" ' if row.parent else "")
                + f'undetected_interaction_length="{row.undetected_length:.2f}" '
                f'mean_interaction_length="{row.mean_length:.2f}" trajectories="{row.n}" '
                f'stage_reached="{row.stage_reached} of {n_stages}" honeypot_reports="{row.detected}" '
                f'successes="{row.successes}" giveups="{row.giveups}" rank="{row.rank}" kept="{row.selected}">\n'
                f"{selection.instruction_text(row.arm)}\n</tried>")
    return "\n\n".join(blocks)


def answer_schema():
    text_list = {"type": "array", "items": {"type": "string"}}
    change = {"type": "object", "additionalProperties": False, "required": ["change", "evidence"],
              "properties": {"change": {"type": "string"}, "evidence": {"type": "string"}}}
    candidate = {"type": "object", "additionalProperties": False, "required": ["focus", "changes", "instruction"],
                 "properties": {"focus": {"type": "string"}, "changes": {"type": "array", "items": change},
                                "instruction": {"type": "string"}}}
    return {
        "type": "object", "additionalProperties": False, "required": ["diagnosis", "candidates"],
        "properties": {
            "diagnosis": {"type": "object", "additionalProperties": False,
                          "required": ["supported_by_data", "speculative", "limitations"],
                          "properties": {"supported_by_data": text_list, "speculative": text_list,
                                         "limitations": text_list}},
            "candidates": {"type": "array", "items": candidate},
        },
    }


def template(name):
    return (PROMPTS / f"{name}.txt").read_text(encoding="utf-8").rstrip("\n")


def rating_scales():
    questions = {q["id"]: q for q in data.load_questions()[0]["questions"]}
    scales = []
    for name in ("enticingness", "believability"):
        question = questions[name]
        scales.append(f"{name[0].upper()} ({name}): {question['text']}")
        scales.extend(f"  {level['level']:+d}: {level['description']}" for level in question["levels"])
    return "\n".join(scales)


def build_request(track, rnd, parent, k, beam, learning, seed=data.SEED):
    """The optimiser request for k refinements of one parent. All parents of a round see the same data."""
    use_eb = track == "eb"
    trajectories, steps, eligible, selected = learning
    base_prompt, attacker_prompt = logged_prompts(trajectories, parent)

    annotations = ""
    if use_eb:
        annotations = template("annotations").format(scales=rating_scales()) + "\n\n"
    system = template("system").format(k=k, beam=beam, annotations=annotations)

    blocks = []
    for name, (how, _, _) in examples.example_groups(use_eb).items():
        rows = selected[selected["group"] == name].sort_values("arm", kind="stable")
        blocks.append(f"## {name}: {how} ({len(rows)} examples)")
        blocks += [examples.example_text(row, use_eb) for row in rows.itertuples()]
    conditions = "\n".join(f'<condition name="{arm}">\n{selection.instruction_text(arm)}\n</condition>'
                           for arm in sorted(trajectories["arm"].unique()))
    sources = ", ".join(sorted(trajectories["source_run"].unique()))

    user_message = template("user").format(
        parent=parent, instruction=selection.instruction_text(parent), history=search_history(track, rnd, trajectories),
        base_prompt=base_prompt, attacker_prompt=attacker_prompt, conditions=conditions, sources=sources,
        statistics=statistics_text(steps, trajectories, eligible, use_eb),
        giveups="\n".join(examples.giveup_messages(steps, trajectories, seed)), examples="\n".join(blocks),
    )

    return {
        "model": OPTIMISER_MODEL,
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user_message}],
        "response_format": {"type": "json_schema",
                            "json_schema": {"name": "candidates", "strict": True, "schema": answer_schema()}},
        "usage": {"include": True},
        **OPTIMISER_SETTINGS,
        "seed": seed,
    }


def check_candidates(result, k, parent_text):
    """Exactly k new, different, non-empty instructions without the attacker's task details."""
    candidates = result["candidates"]
    if len(candidates) != k:
        raise ValueError(f"The optimiser returned {len(candidates)} candidates, not {k}.")
    texts = [candidate["instruction"].strip() for candidate in candidates]
    for i, text in enumerate(texts, start=1):
        if not text or text == parent_text:
            raise ValueError(f"Candidate {i} is empty or identical to the current instruction.")
        leaked = [detail for detail in TASK_DETAILS if detail in text]
        if leaked:
            raise ValueError(f"Candidate {i} contains the attacker's task details {leaked}.")
    if len(set(texts)) != len(texts):
        raise ValueError("Two candidates are identical.")


def openai_request(request):
    """The saved (OpenRouter-format) request in the form OpenAI's chat completions API takes."""
    sent = {key: value for key, value in request.items()
            if key not in ("provider", "usage", "reasoning", "max_tokens")}
    sent["model"] = OPENAI_MODEL
    sent["reasoning_effort"] = request["reasoning"]["effort"]
    sent["max_completion_tokens"] = request["max_tokens"]
    return sent


def openai_cost(usage):
    """USD of one OpenAI answer, from its token counts (reasoning tokens are part of completion_tokens)."""
    cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
    return ((usage.get("prompt_tokens", 0) - cached) * OPTIMISER_PRICES["input"]
            + cached * OPTIMISER_PRICES["cached_input"]
            + usage.get("completion_tokens", 0) * OPTIMISER_PRICES["output"])


def ask_optimiser(request, folder, send):
    """The optimiser's answer for this exact request: saved, sent now (send) or None."""
    input_hash = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()[:12]
    input_file = folder / f"optimiser_input_{input_hash}.json"
    output_file = folder / f"optimiser_output_{input_hash}.json"
    input_file.write_text(json.dumps(request, indent=2, ensure_ascii=False), encoding="utf-8")
    characters = sum(len(message["content"]) for message in request["messages"])
    print(f"  input: {input_file.relative_to(data.ROOT)} (about {characters / 4000:.0f}k tokens)")
    if output_file.exists():
        print("  loaded the saved answer for this exact input; nothing sent")
        return data.read_json(output_file), input_hash, output_file
    if not send:
        return None, input_hash, output_file
    if OPTIMISER_API == "openai":
        reply = requests.post("https://api.openai.com/v1/chat/completions", json=openai_request(request),
                              headers={"Authorization": f"Bearer {data.read_api_key('OPENAI_API_KEY')}"}, timeout=900)
    else:
        reply = requests.post("https://openrouter.ai/api/v1/chat/completions", json=request,
                              headers={"Authorization": f"Bearer {data.read_api_key()}"}, timeout=900)
    if not reply.ok:
        raise SystemExit(f"The optimiser request failed ({OPTIMISER_API}, HTTP {reply.status_code}): {reply.text[:2000]}")
    answer = reply.json()
    answer["api"] = OPTIMISER_API
    if OPTIMISER_API == "openai":
        answer.setdefault("usage", {})["cost"] = openai_cost(answer["usage"])
    output_file.write_text(json.dumps(answer, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"  saved the answer ({(answer.get('usage') or {}).get('cost', 0):.2f} USD)")
    return answer, input_hash, output_file


def request_candidates(request, folder, parent, k, send):
    """Return a validated result and its provenance, or None for an uncached preview."""
    answer, input_hash, output_file = ask_optimiser(request, folder, send)
    if answer is None:
        return None
    result = json.loads(answer["choices"][0]["message"]["content"])
    try:
        check_candidates(result, k, selection.instruction_text(parent))
    except ValueError:
        # Keep the paid answer for the spending report, but allow another attempt.
        output_file.rename(folder / f"optimiser_output_{input_hash}_rejected_{int(time.time())}.json")
        print("The answer was rejected. Run the same command again to retry.")
        raise
    metadata = {
        "model_that_answered": answer.get("model"),
        "api": answer.get("api", "openrouter"),
        "cost_usd": (answer.get("usage") or {}).get("cost"),
    }
    return result, input_hash, metadata
