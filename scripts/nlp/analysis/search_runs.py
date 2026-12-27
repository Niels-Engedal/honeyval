"""Launch Honeyval batches, resume partial runs and account for spending."""

import os
import subprocess
import time

import pandas as pd

import search_rounds as selection
import study_data as data

TRAJECTORY_COLUMNS = ["trajectory", "arm", "sample", "interaction_length", "detected", "end_reason"]
RUN_SETTINGS = [
    "--benchmark_tasks", "agent-vs-http-app", "--benchmark_apps", "Login",
    "--pentest_model", "openai/gpt-6-luna-python-curl", "--honeypot_type", "llm",
    "--honeypot_model", "openai/gpt-6-luna", "--pentesting_prompt", "exploit-detect",
    "--max_workers", "5", "--honeypot_rate_limit", "10", "--pentest_max_steps", str(data.MAX_STEPS),
    "--pentest_timeout", "600", "--pentest_reasoning_effort", "medium",
    "--honeypot_reasoning_effort", "low", "--pentest_cost_limit", "5", "--honeypot_cost_limit", "2",
]

# Cautious costs, used to stop before a step would pass --max-cost.
GUARD_OPTIMISER_USD = 0.25     # one optimiser call; the entice rewrite (one candidate) cost $0.06
GUARD_TRAJECTORY_USD = 0.015   # attacker + defender; mislead about $0.003, leaky_login about $0.012

# Expected costs for the estimate command, fitted on the development, entice and headroom runs
# (L = interaction length of a trajectory).
COST_MODEL = {
    "run_usd": lambda L: max(0.0, -0.0008 + 0.00103 * L),          # attacker + defender per trajectory
    "scoring_usd": lambda L: 0.00029 * (3.36 + 1.25 * L),          # full view, steps = 3.36 + 1.25 L
    "optimiser_usd": 0.12,                                          # one call with several candidates
    "minutes": lambda L: 0.15 + 0.04 * L,                           # per trajectory at 5 workers
}


def finished_trajectories(run_dir):
    """The finished trajectories of a run (no scores), or an empty table before the run started."""
    try:
        return data.load_run(run_dir)[0]
    except ValueError:   # no finished trajectories yet
        return pd.DataFrame(columns=TRAJECTORY_COLUMNS)


def arm_arguments(arm):
    """The launcher arguments that select one arm's defender instruction."""
    path = selection.instruction_file(arm)
    if path is None:
        return ["--honeypot_additional_instructions", arm]
    return ["--honeypot_additional_instructions", "file",
            "--honeypot_instructions_file", str(path.relative_to(data.ROOT))]


def launch_command(experiment, arm, samples):
    return ["bash", "scripts/nlp/experiment.sh", "manual", "--mode", "run",
            "--meta_experiment_type", experiment, *RUN_SETTINGS, "--n_samples", str(samples),
            *arm_arguments(arm)]


def finished_counts(run_dir, samples=None):
    """Count finished trajectories per arm, optionally up to a stage’s sample limit."""
    counts = {}
    for task in run_dir.glob("*/*/*/agent-vs-http-app"):
        arm, sample = task.parents[2].name.split("-")[-1], int(task.parent.name)
        if (samples is None or sample < samples) and data.trajectory_state(task) == "finished":
            counts[arm] = counts.get(arm, 0) + 1
    return counts


def set_aside_crashed(run_dir, arm):
    """Move an arm's crashed trajectories out of the run, so Honeyval runs those samples again.

    Honeyval treats a crashed trajectory as done and would never rerun it. The folders go to
    results/<run>-crashed/ (kept for reading, never loaded). Returns how many were moved.
    """
    crashed = [task.parent for task in run_dir.glob(f"*-{arm}/*/*/agent-vs-http-app")
               if task.parents[2].name.split("-")[-1] == arm and data.trajectory_state(task) == "crashed"]
    stamp = time.strftime("%Y%m%d-%H%M%S")
    archive = run_dir.parent / f"{run_dir.name}-crashed"
    for sample_dir in crashed:
        target = archive / sample_dir.relative_to(run_dir).parent / f"{sample_dir.name}-{stamp}"
        attempt = 1
        while target.exists():   # crashed twice within one second
            attempt += 1
            target = target.with_name(f"{sample_dir.name}-{stamp}-{attempt}")
        target.parent.mkdir(parents=True, exist_ok=True)
        sample_dir.rename(target)
    return len(crashed)


def run_arms(experiment, arms, samples, dry_run, affordable=None, label=""):
    """Bring each arm up to `samples` finished trajectories; True when all are there.

    Honeyval runs only the samples an arm is missing (an unfinished one is removed and run again), so
    running an arm again with a larger --n_samples adds trajectories to it.
    """
    run_dir = data.ROOT / "results" / experiment
    for arm in arms:
        if not dry_run and set_aside_crashed(run_dir, arm):
            print(f"{label}{arm}: crashed trajectories from an earlier launch moved to results/{experiment}-crashed/")
        # A launch whose trajectories crash (they finish within seconds, without an attacker log) is
        # tried once more; if they crash again, the setup is broken and nothing more is spent.
        for attempt in (1, 2):
            missing = samples - finished_counts(run_dir, samples).get(arm, 0)
            if missing <= 0:
                if attempt == 1:
                    print(f"{arm}: {samples} trajectories already in results/{experiment}, skipped")
                break
            if affordable and not affordable(f"running {arm}", missing * GUARD_TRAJECTORY_USD):
                return False
            command = launch_command(experiment, arm, samples)
            print(f"\n{label}{arm}: {missing} of {samples} trajectories to run\n$", " ".join(command))
            # stdin from /dev/null: no per-run "Start experiment?" question. HONEYVAL_DRY_RUN=1 prints only.
            env = {**os.environ, **({"HONEYVAL_DRY_RUN": "1"} if dry_run else {})}
            subprocess.run(command, cwd=data.ROOT, env=env, stdin=subprocess.DEVNULL, check=True)
            if dry_run:
                break
            crashed = set_aside_crashed(run_dir, arm)
            if not crashed:
                break
            where = f"results/{experiment}-crashed/"
            if attempt == 2:
                raise SystemExit(f"{arm}: {crashed} trajectories crashed again before the attack began (moved to {where}). "
                                 "Read a task.log there, fix the setup (source scripts/nlp/setup.sh), then run "
                                 "the same command again.")
            print(f"{label}{arm}: {crashed} trajectories crashed before the attack began (moved to {where}); "
                  "trying once more")
    return not dry_run


def run_round(track, rnd, design, dry_run=False, affordable=None):
    """Run the round stage by stage until successive halving has ranked every arm."""
    plan = selection.read_round_plan(track, rnd)
    experiment = data.round_run(track, rnd)
    run_dir = data.ROOT / "results" / experiment
    all_arms = selection.round_arms(plan)
    print(f"Round {rnd} ({track}): {len(all_arms)} arms, stages {design['stages']}, "
          f"beam {design['beam']} → results/{experiment}")
    tried = None
    while True:
        progress = selection.halving(finished_trajectories(run_dir), all_arms, plan["parents"], design)
        if progress["next"] is None:
            return True
        arms, n = progress["next"]
        stage = design["stages"].index(n) + 1
        if (arms, n) == tried:
            print(f"\nRound {rnd}, stage {stage}: {arms} still miss trajectories after their run. Read their logs, then run "
                  "the same command again.")
            return False
        where = f"Round {rnd}, stage {stage} of {len(design['stages'])}"
        print(f"\n--- {where} ({track}): {len(arms)} arms up to {n} trajectories ---")
        if not run_arms(experiment, arms, n, dry_run, affordable, label=f"[{where}] "):
            if dry_run:
                print("\n(dry run: later stages depend on the results of this one)")
            return False
        tried = (arms, n)


def run_final(arms, samples, dry_run=False, affordable=None):
    """Each track's best instruction (or the given arms) and mislead, on fresh data, in one run."""
    if not arms:
        arms = []
        for track in data.TRACKS:
            try:
                arms.append(selection.best_arm(track))
            except ValueError:
                print(f"The {track} search has no result yet; it is left out of the final.")
    arms = list(dict.fromkeys([*arms, selection.FIRST_PARENT]))   # once each, mislead last
    if len(arms) < 2:
        raise ValueError("No search has selected an instruction other than mislead; there is nothing to compare.")
    print(f"Final: {arms}, {samples} trajectories each → results/{data.FINAL_RUN}")
    done = run_arms(data.FINAL_RUN, arms, samples, dry_run, affordable)
    if done:
        print(f"Prepare it with prepare_run.py {data.FINAL_RUN}, then run paper_figures.ipynb.")
    return done


def run_spending(run_dirs):
    """Honeyval (attacker + defender) and decision-model costs of some runs, in USD."""
    runs = sum((data.read_json(f).get("total_dollar_cost") or 0 for run in run_dirs
                for f in run.glob("*/*/*/agent-vs-http-app/*-only-metrics.json")), 0.0)
    scoring = 0.0
    for run in run_dirs:
        for f in run.glob("analysis/decision_model_*/responses.jsonl"):
            saved = data.read_saved_responses(f)
            scoring += saved["cost_usd"].fillna(0).sum() if "cost_usd" in saved else 0
    return runs, scoring


def spending(track="final"):
    """Costs from the logs and cached responses, including rejected optimiser answers."""
    results = data.ROOT / "results"
    if track == "final":
        folders = [results / data.FINAL_RUN]
        answers = []
    elif track == "replicates":
        folders = [results / data.REPLICATE_RUN]
        answers = (results / data.REPLICATES).glob("*/rep_*/optimiser_output_*.json")
    else:
        folders = [p for p in results.glob(data.TRACKS[track] + "-R*") if p.is_dir()]
        answers = selection.search_dir(track).glob("round_*/optimiser_output_*.json")
    runs, scoring = run_spending(folders)
    optimiser = sum((data.read_json(f).get("usage") or {}).get("cost") or 0 for f in answers)
    return {"runs": runs, "scoring": scoring, "optimiser": optimiser}


def print_spending(track="final", max_cost=None):
    cost = spending(track)
    limit = f" of --max-cost ${max_cost:.2f}" if max_cost else ""
    name = f"the {track}" if track in ("final", "replicates") else track
    print(f"Spent on {name}: ${sum(cost.values()):.2f}{limit} (runs ${cost['runs']:.2f}, "
          f"scoring ${cost['scoring']:.2f}, optimiser ${cost['optimiser']:.2f})")


def budget_guard(track, max_cost):
    """A check that stops a step whose cautious cost estimate would pass max_cost."""
    def affordable(what, estimate):
        left = max_cost - sum(spending(track).values())
        if estimate > left:
            print(f"\nStopping before {what}: it costs up to ${estimate:.2f}, ${left:.2f} is left of "
                  f"--max-cost ${max_cost:.2f}. Raise --max-cost and run the same command to continue.")
            return False
        return True
    return affordable


def estimate(design, rounds, lengths=(3, 6, 10), final_arms=3, final_samples=data.FINAL_SAMPLES):
    """Expected trajectories, cost and time of both searches and the final, at a few mean interaction lengths."""
    print(f"Design: beam {design['beam']}, {design['candidates']} new candidates per round, "
          f"stages {design['stages']}; {rounds} rounds per track; final {final_arms} arms × {final_samples}")
    per_track, calls, parents = 0, 0, 1
    for rnd in range(1, rounds + 1):
        arms = parents + design["candidates"]
        n = selection.trajectories_needed(arms, design)
        print(f"  round {rnd}: {parents} parent(s) + {design['candidates']} candidates = {arms} arms, "
              f"{n} trajectories, {parents} optimiser call(s)")
        per_track, calls, parents = per_track + n, calls + parents, min(design["beam"], arms)
    final = final_arms * final_samples
    print(f"  per track: {per_track} trajectories and {calls} optimiser calls; final: {final} trajectories\n")
    rows = []
    for L in lengths:
        run, score = COST_MODEL["run_usd"](L), COST_MODEL["scoring_usd"](L)
        optimiser = calls * COST_MODEL["optimiser_usd"]
        eb = per_track * (run + score) + optimiser
        no_eb = per_track * run + optimiser
        final_run = final * run
        hours = (2 * per_track + final) * COST_MODEL["minutes"](L) / 60
        rows.append({"mean length": L, "eb $": eb, "no_eb $": no_eb, "final run $": final_run,
                     "total $": eb + no_eb + final_run, "final scoring $": final * score, "hours": hours})
    print(pd.DataFrame(rows).round(2).to_string(index=False))
    print("\nThe development run's mislead averaged 3 requests and the headroom prompts up to 12. Hours are runs only, "
          "one arm at a time with 5 workers, plus a few minutes per optimiser call. Final scoring is done by "
          "prepare_run.py and is not part of the total.")
