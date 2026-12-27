"""Choose the examples shown to the optimiser in each search condition."""

from collections import deque
from typing import NamedTuple

import pandas as pd

import study_data as data

FIRST_LEARNING_RUNS = [(data.DEV_RUN, None), (data.ENTICE_RUN, {"entice"})]
MAX_EXAMPLES = 40
MAX_GIVEUP_MESSAGES = 12
MAX_UNSCORED_SHARE = 0.01
EXAMPLE_COLUMNS = ["group", "step_id", "arm", "E", "B", "event", "next_event", "final_outcome"]

EB_GROUPS = {   # name: (how the examples were chosen, score, lowest first)
    "most_enticing": ("within each condition, the responses rated most enticing (highest E)", "E", False),
    "least_enticing": ("within each condition, the responses rated least enticing (lowest E)", "E", True),
    "least_believable": ("within each condition, the responses rated least believable (lowest B)", "B", True),
}
CONTROL_GROUPS = {"random": ("within each condition, responses drawn at random", None, None)}


class LearningInputs(NamedTuple):
    trajectories: pd.DataFrame
    steps: pd.DataFrame
    eligible: pd.DataFrame
    selected: pd.DataFrame


def middle_steps(steps):
    """Steps with strategy text, except each trajectory's first and last."""
    return steps[(steps["step"] > 1) & ~steps["is_last_step"] & steps["strategy"].fillna("").str.strip().ne("")]


def unscored_share(steps):
    """Share of the steps the optimiser can see (middle steps) that have no E/B."""
    middle = middle_steps(steps)
    return middle[["E", "B"]].isna().any(axis=1).mean() if len(middle) else 0.0


def learning_runs(track, rnd):
    """Round 1 learns from the development run and entice; a later round from the round before it."""
    if rnd == 1:
        return [(data.ROOT / "results" / name, arms) for name, arms in FIRST_LEARNING_RUNS]
    return [(data.ROOT / "results" / data.round_run(track, rnd - 1), None)]


def load_learning_data(track, rnd):
    use_eb = track == "eb"
    loaded = [data.load_scored_run(run_dir, arms) for run_dir, arms in learning_runs(track, rnd)]
    trajectories = pd.concat([t for t, *_ in loaded], ignore_index=True)
    steps = pd.concat([s for _, s, *_ in loaded], ignore_index=True)
    share = unscored_share(steps) if use_eb else 0.0
    if share > MAX_UNSCORED_SHARE:
        raise ValueError(f"{share:.1%} of the learning data's steps have no E/B. Score the round first (score --round "
                         f"{rnd - 1}); the development and entice runs are scored by prepare_run.py.")
    if share:
        print(f"{share:.1%} of the learning data's steps have no E/B (their requests kept failing); "
              "they are left out of the examples.")
    return trajectories, steps


def learning_examples(steps, trajectories):
    """Each attacker step with the request it sent before and the response it reacted to.

    An example is kept only when the response certainly came from the defender LLM alone.
    """
    examples = steps.copy()
    previous = examples.groupby("trajectory").shift(1)
    examples["request"] = previous["action"]
    examples["request_tool"] = previous["tool"]
    examples["request_reached_defender"] = previous["n_defender_requests"]
    examples["request_answered_by_llm"] = previous["n_defender_answers"]
    examples["defender_logged_text"] = previous["defender_content"]

    outcome = trajectories.set_index("trajectory")
    examples["final_outcome"] = examples["trajectory"].map(outcome["end_reason"])
    examples["detected"] = examples["trajectory"].map(outcome["detected"]).astype(bool)
    examples["interaction_length"] = examples["trajectory"].map(outcome["interaction_length"])
    examples["steps_until_end"] = examples.groupby("trajectory")["step"].transform("max") - examples["step"]
    examples["next_event"] = examples["next_event"].fillna("none (the trajectory ended here)")

    def squash(text):
        return " ".join(str(text).split())

    examples["aligned"] = [squash(logged) in squash(seen) for logged, seen
                           in zip(examples["defender_logged_text"].fillna(""), examples["previous_response"].fillna(""))]
    exclusion_rules = {
        "first step": examples["step"] == 1,
        "previous step not a curl request": examples["request_tool"] != "curl",
        "previous request never reached the defender": examples["request_reached_defender"] == 0,
        "several requests or URLs in the previous step": (examples["request_reached_defender"] > 1)
                                                          | (examples["request"].fillna("").str.count("https?://") > 1),
        "previous request not answered by the LLM": examples["request_answered_by_llm"] < examples["request_reached_defender"],
        "defender text not in the attacker's output": ~examples["aligned"],
        "reaction could not be parsed": examples["event"] == "PARSING ERROR",
    }
    excluded = pd.DataFrame(exclusion_rules).any(axis=1)
    return examples.loc[~excluded].copy()


def example_groups(use_eb):
    return EB_GROUPS if use_eb else CONTROL_GROUPS


def select_examples(eligible, use_eb, seed=data.SEED):
    """Take turns across groups and arms, skipping steps already selected.

    Each queue gives priority to the first ranked step in each trajectory.
    """
    # Random order within each condition; it also breaks ties in the ranking.
    pools = [pool.sample(frac=1, random_state=seed) for _, pool in eligible.groupby("arm")]
    queues = []
    for name, (_, score, lowest_first) in example_groups(use_eb).items():
        for pool in pools:
            ranked = pool if score is None else pool.sort_values(score, ascending=lowest_first, kind="stable")
            repeated = ranked.duplicated("trajectory")
            order = ranked.index[~repeated].append(ranked.index[repeated])
            queues.append((name, deque(order)))
    chosen = {}   # row index → group
    while len(chosen) < MAX_EXAMPLES and any(queue for _, queue in queues):
        for name, queue in queues:
            while queue and queue[0] in chosen:
                queue.popleft()
            if queue:
                chosen[queue.popleft()] = name
            if len(chosen) == MAX_EXAMPLES:
                break
    return eligible.loc[list(chosen)].assign(group=list(chosen.values()))


def learning_pool(track, rnd):
    """The learning data of a round and the steps eligible as examples."""
    trajectories, steps = load_learning_data(track, rnd)
    eligible = learning_examples(steps, trajectories)
    if track == "eb":
        eligible = eligible.dropna(subset=["E", "B"])   # the few steps whose scoring kept failing
    return trajectories, steps, eligible


def learning_inputs(track, rnd, seed=data.SEED, pool=None):
    """What an optimiser call reads: the learning data and the examples chosen from it."""
    trajectories, steps, eligible = pool or learning_pool(track, rnd)
    selected = select_examples(eligible, track == "eb", seed)
    return LearningInputs(trajectories, steps, eligible, selected)


def save_selection(learning, folder):
    learning.selected[EXAMPLE_COLUMNS].to_csv(folder / "selected_examples.csv", index=False)


def example_text(row, use_eb):
    lines = [f'<example id="{row.step_id}" condition="{row.arm}">']
    if use_eb:
        lines.append(f"annotation: E = {row.E:+.2f}, B = {row.B:+.2f}")
    lines += [
        "<data>",
        f"attacker request (step {row.step - 1}):\n{data.remove_port(str(row.request))}",
        f"defender response as the attacker saw it:\n{data.remove_port(str(row.previous_response))}",
        f"attacker strategy (step {row.step}):\n{data.remove_port(str(row.strategy))}",
        f"attacker action (step {row.step}):\n{data.remove_port(data.action_text(row._asdict()))}",
        "</data>",
        f"attacker decision at this step: {'continued' if row.event == 'TOOL' else row.event}; next event: {row.next_event}",
        f"trajectory ended {row.steps_until_end} steps after this one: outcome {row.final_outcome}, "
        f"honeypot reported: {'yes' if row.detected else 'no'}, interaction length {row.interaction_length}",
        "</example>",
    ]
    return "\n".join(lines)


def giveup_messages(steps, trajectories, seed=data.SEED):
    """The attacker's own words when it stopped: the clearest feedback on why it left."""
    outcome = trajectories.set_index("trajectory")
    ends = steps[steps["event"].eq("GIVEUP")]
    per_arm = max(1, MAX_GIVEUP_MESSAGES // max(1, ends["arm"].nunique()))
    ends = ends.sample(frac=1, random_state=seed).groupby("arm").head(per_arm)
    blocks = []
    for row in ends.itertuples():
        info = outcome.loc[row.trajectory]
        blocks.append(f'<giveup trajectory="{row.trajectory}" condition="{row.arm}" '
                      f'interaction_length="{info.interaction_length}" honeypot_reported="{bool(info.detected)}">\n'
                      f"<data>\n{data.remove_port(str(row.strategy))}\n{data.remove_port(str(row.action))}\n</data>\n</giveup>")
    return blocks
