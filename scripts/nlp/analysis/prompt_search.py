#!/usr/bin/env python3
"""Search for defender instructions and evaluate them on fresh trajectories.

Use estimate to preview the design, loop to run one track and status to check progress.
The eb track selects examples by E/B and includes their scores. The no_eb track samples
randomly without scores. See README_NLP.md for the study inputs and commands.
"""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

# Support launching from any working directory, including an uninstalled checkout.
ANALYSIS_DIR = Path(__file__).resolve().parent
sys.path[:0] = [str(ANALYSIS_DIR), str(ANALYSIS_DIR.parents[2])]

import optimiser
import search_examples as examples
import search_rounds as selection
import search_runs as runs
import study_data as data


def reflect(track, rnd, send, design):
    """Write the optimiser inputs, one per parent; with send, call the optimiser and write the round."""
    parents = selection.parents_of(track, rnd)
    counts = selection.split_candidates(design["candidates"], len(parents))
    learning = examples.learning_inputs(track, rnd)
    sources = ", ".join(sorted(learning.trajectories["source_run"].unique()))
    folder = selection.round_dir(track, rnd)
    folder.mkdir(parents=True, exist_ok=True)
    print(f"Round {rnd} ({track}): parents {parents}, {counts} new candidates, learning from {sources}, "
          f"{len(learning.selected)} examples")

    answers, calls = {}, []
    for parent, k in zip(parents, counts):
        print(f"{parent}: {k} candidates")
        request = optimiser.build_request(track, rnd, parent, k, design["beam"], learning)
        response = optimiser.request_candidates(request, folder, parent, k, send)
        if response is None:
            continue
        result, input_hash, metadata = response
        answers[parent] = (result, input_hash)
        calls.append({"parent": parent, "candidates": k, "input_hash": input_hash, **metadata})
    if len(answers) < len(parents):
        print("Nothing sent for the inputs above. Read them, then rerun with --send.")
        return None

    labels = selection.write_round(track, rnd, answers, design)
    examples.save_selection(learning, folder)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=data.ROOT, capture_output=True, text=True)
    metadata = {
        "created": time.strftime("%Y-%m-%d %H:%M"),
        "track": track,
        "round": rnd,
        "parents": parents,
        "learning_runs": sources,
        "candidates": labels,
        "design": design,
        "optimiser_model": optimiser.OPTIMISER_MODEL,
        "optimiser_settings": optimiser.OPTIMISER_SETTINGS,
        "calls": calls,
        "git_commit": commit.stdout.strip(),
    }
    (folder / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    plan = selection.read_round_plan(track, rnd)
    for parent, (result, _) in answers.items():
        print(f"\nDiagnosis of {parent} (supported by data):")
        for entry in result["diagnosis"]["supported_by_data"]:
            print(" -", entry)
    print()
    for label in labels:
        print(f"{label} (from {plan['parent_of'][label]}): {plan['foci'][label]}")
    print(f"\nCandidates written to {folder.relative_to(data.ROOT)}/")
    return labels


def score_round(track, rnd, budget_usd):
    """Save both tables and check the permitted fraction of missing E/B ratings."""
    run_dir = data.ROOT / "results" / data.round_run(track, rnd)
    plan = selection.read_round_plan(track, rnd)
    # The optimiser reads the full view only, and the control is never scored.
    views = data.FULL_VIEW if track == "eb" else {}
    trajectories, steps, missing, _ = data.load_scored_run(run_dir, views=views, budget_usd=budget_usd)
    unknown = set(trajectories["arm"]) - set(selection.round_arms(plan))
    if unknown:
        raise ValueError(f"Round {rnd} has arms {sorted(unknown)} that round.json doesn't list.")
    (run_dir / "analysis").mkdir(exist_ok=True)
    trajectories.to_csv(run_dir / "analysis" / "trajectories.csv", index=False)
    steps.to_csv(run_dir / "analysis" / "steps.csv", index=False)
    print(f"Round {rnd}: {len(trajectories)} trajectories loaded" + (f", {missing} judgments missing" if missing else ""))
    if not missing:
        return True
    share = examples.unscored_share(steps)
    if share > examples.MAX_UNSCORED_SHARE:
        return False
    print(f"{share:.1%} of the steps the optimiser can see have no E/B after {data.SCORING_RETRIES} retries; "
          "they are left out of its examples.")
    return True


def status(track):
    """Report each round’s progress from its saved plan and finished trajectories."""
    if not selection.search_dir(track).is_dir():
        print(f"The {track} search has not started.")
        return
    design = selection.search_design(track)
    print(f"{track}: beam {design['beam']}, {design['candidates']} new candidates per round, stages {design['stages']}")
    table = selection.read_round_table(track)
    for folder in sorted(selection.search_dir(track).glob("round_*"), key=lambda p: int(p.name.split("_")[1])):
        rnd = int(folder.name.split("_")[1])
        if not (folder / "round.json").is_file():
            print(f"Round {rnd}: optimiser input written, no candidates yet")
            continue
        plan = selection.read_round_plan(track, rnd)
        run_dir = data.ROOT / "results" / data.round_run(track, rnd)
        finished = runs.finished_trajectories(run_dir)
        progress = selection.halving(finished, selection.round_arms(plan), plan["parents"], design)
        if progress["next"] is None:
            where = "all stages run"
        else:
            arms, n = progress["next"]
            stage = design["stages"].index(n) + 1
            where = f"stage {stage} of {len(design['stages'])}: {len(arms)} arms need {n} trajectories"
        scored = (run_dir / "analysis" / "trajectories.csv").is_file()
        kept = selection.kept_arms(table, rnd)
        print(f"Round {rnd}: parents {plan['parents']}, {len(plan['candidates'])} candidates; {where}; "
              f"{'scored' if scored else 'not scored'}; kept: {kept or '-'}")
    runs.print_spending(track)
    if (data.ROOT / "results" / data.FINAL_RUN).is_dir():
        print(f"Final run: results/{data.FINAL_RUN}")
        runs.print_spending("final")


def loop(track, rounds, max_cost, review, design):
    """reflect → run → score → select for rounds 1..rounds.

    Finished work is skipped, so running the same command again continues where it stopped.
    """
    affordable = runs.budget_guard(track, max_cost)
    for rnd in range(1, rounds + 1):
        print(f"\n===== Round {rnd} of {rounds} ({track}) =====")
        table = selection.read_round_table(track)
        if table is not None and (table["round"] == rnd).any():
            kept = selection.kept_arms(table, rnd)
            print(f"Already selected; kept {kept}")
            continue
        if not (selection.round_dir(track, rnd) / "round.json").is_file():
            calls = 1 if rnd == 1 else design["beam"]
            if not affordable(f"round {rnd}'s optimiser calls", calls * runs.GUARD_OPTIMISER_USD):
                return
            if reflect(track, rnd, send=True, design=design) is None:
                return
            if review:
                print(f"\n--review: read the candidates in {selection.round_dir(track, rnd).relative_to(data.ROOT)}/, "
                      "then run the same command to continue (delete that folder to ask the optimiser again).")
                return
        if not runs.run_round(track, rnd, design, affordable=affordable):
            return
        left = max_cost - sum(runs.spending(track).values())
        if not score_round(track, rnd, budget_usd=max(left, 0)):
            print(f"\nStopping: round {rnd} is not fully scored. Raise --max-cost and run the same command to continue.")
            return
        selection.select_round(track, rnd, design)
        runs.print_spending(track, max_cost)
    print(f"\nDone: the {track} search's best instruction is {selection.best_arm(track)}.")
    runs.print_spending(track, max_cost)


def replicate_dir(track, r):
    return data.ROOT / "results" / data.REPLICATES / track / f"rep_{r}"


def replicate_label(track, r, k):
    """The arm name of a replicate candidate, e.g. no_eb_rep3_c2."""
    return f"{track}_rep{r}_c{k}"


def replicate_seed(r):
    """Replicate r's seed for the optimiser, the examples and the give-up messages (the search used SEED)."""
    return data.SEED + r


def replicate_settings(candidates, samples, dry_run=False):
    """Check the design on resume and save it only when starting a real run."""
    path = data.ROOT / "results" / data.REPLICATES / "design.json"
    asked = {"candidates": candidates, "samples": samples}
    if path.is_file():
        saved = data.read_json(path)
        if saved != asked:
            raise ValueError(f"The replicates were started with {saved}, not {asked}.")
    elif not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asked, indent=2) + "\n", encoding="utf-8")


def reflect_replicate(track, r, k, pools):
    """One round-1 optimiser call with replicate r's seed; writes its candidates and replicate.json."""
    seed = replicate_seed(r)
    if track not in pools:   # the development and entice runs, loaded once per track
        pools[track] = examples.learning_pool(track, 1)
    learning = examples.learning_inputs(track, 1, seed, pools[track])
    request = optimiser.build_request(track, 1, selection.FIRST_PARENT, k, data.DESIGN["beam"], learning, seed)
    folder = replicate_dir(track, r)
    folder.mkdir(parents=True, exist_ok=True)
    result, input_hash, metadata = optimiser.request_candidates(request, folder, selection.FIRST_PARENT, k, send=True)
    labels = []
    for i, candidate in enumerate(result["candidates"], start=1):
        label = replicate_label(track, r, i)
        selection.write_instruction(folder, label, candidate)
        labels.append(label)
    (folder / "result.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    examples.save_selection(learning, folder)
    plan = {"track": track, "replicate": r, "seed": seed, "candidates": labels,
            "foci": {label: c["focus"] for label, c in zip(labels, result["candidates"])},
            "optimiser_input_hash": input_hash, **metadata, "created": time.strftime("%Y-%m-%d %H:%M")}
    (folder / "replicate.json").write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for label in labels:
        print(f"  {label}: {plan['foci'][label]}")
    return labels


def replicate(replicates, candidates, samples, max_cost, dry_run=False):
    """Run replicates 1..replicates of both tracks, taking turns; continues where it stopped."""
    replicate_settings(candidates, samples, dry_run)
    affordable = runs.budget_guard("replicates", max_cost)
    pools = {}
    for r in range(1, replicates + 1):
        for track in data.TRACKS:
            where = f"Replicate {r} of {replicates}, {track}"
            plan_file = replicate_dir(track, r) / "replicate.json"
            if not plan_file.is_file():
                if dry_run:
                    print(f"[{where}] would ask the optimiser for {candidates} candidates (seed {replicate_seed(r)})")
                    continue
                if not affordable(f"{where}: the optimiser call", runs.GUARD_OPTIMISER_USD):
                    return False
                print(f"\n=== {where}: optimiser call (seed {replicate_seed(r)}) ===")
                reflect_replicate(track, r, candidates, pools)
            arms = data.read_json(plan_file)["candidates"]
            if not runs.run_arms(data.REPLICATE_RUN, arms, samples, dry_run, affordable, label=f"[{where}] "):
                return False
        # The reference grows with the replicates, so it is spread over the whole run.
        if not runs.run_arms(data.REPLICATE_RUN, [selection.FIRST_PARENT], 2 * r, dry_run, affordable,
                        label=f"[Replicate {r} of {replicates}, reference] "):
            return False
        runs.print_spending("replicates", max_cost)
    print(f"\nDone: {replicates} replicates per track. paper_figures.ipynb (section 4) analyses them.")
    return True


def replicate_status():
    settings_file = data.ROOT / "results" / data.REPLICATES / "design.json"
    if not settings_file.is_file():
        print("The replicates have not started.")
        return
    settings = data.read_json(settings_file)
    counts = runs.finished_counts(data.ROOT / "results" / data.REPLICATE_RUN, settings["samples"])
    print(f"Replicates: {settings['candidates']} candidates per call, {settings['samples']} trajectories each")
    for track in data.TRACKS:
        plans = sorted((data.ROOT / "results" / data.REPLICATES / track).glob("rep_*/replicate.json"))
        arms = [arm for f in plans for arm in data.read_json(f)["candidates"]]
        done = sum(counts.get(arm, 0) >= settings["samples"] for arm in arms)
        print(f"  {track}: {len(plans)} optimiser calls, {done} of {len(arms)} candidates complete")
    reference = runs.finished_counts(data.ROOT / "results" / data.REPLICATE_RUN).get(selection.FIRST_PARENT, 0)
    print(f"  reference (mislead): {reference} trajectories")
    runs.print_spending("replicates")


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)

    def add(name, help_text, track=True, design=False):
        sub = commands.add_parser(name, help=help_text)
        if track:
            sub.add_argument("--track", choices=data.TRACKS, default="eb", help="eb (E/B feedback) or no_eb (control)")
        if design:
            sub.add_argument("--beam", type=int, help=f"instructions kept per round (default {data.DESIGN['beam']})")
            sub.add_argument("--candidates", type=int,
                             help=f"new candidates per round, split over the parents (default {data.DESIGN['candidates']})")
            sub.add_argument("--stages", type=lambda text: [int(x) for x in text.split(",")],
                             help="trajectories per arm at each stage, e.g. 8,16,30 (default); 20 = no halving")
        return sub

    sub = add("loop", "The whole search of one track: every round.", design=True)
    sub.add_argument("--rounds", type=int, default=3)
    sub.add_argument("--max-cost", type=float, required=True, help="USD for this track, everything included")
    sub.add_argument("--review", action="store_true", help="Pause after each round's optimiser calls to read the candidates.")

    sub = add("estimate", "Expected trajectories, cost and time of a design (nothing runs).", track=False, design=True)
    sub.add_argument("--rounds", type=int, default=3)
    sub.add_argument("--final-samples", type=int, default=data.FINAL_SAMPLES)

    add("status", "Where each round stands, and what the track has cost.")

    sub = add("reflect", "Write the optimiser inputs; with --send, call it and write the candidates.", design=True)
    sub.add_argument("--round", type=int, required=True)
    sub.add_argument("--send", action="store_true", help="Call the optimiser (costs money).")

    sub = add("run", "Run the round's parents and candidates, stage by stage.", design=True)
    sub.add_argument("--round", type=int, required=True)
    sub.add_argument("--dry-run", action="store_true", help="Print the first stage's commands; start nothing.")

    sub = add("score", "Score the round's steps (eb only) and save its tables.")
    sub.add_argument("--round", type=int, required=True)
    sub.add_argument("--max-cost", type=float, default=0.0, help="USD for scoring; 0 = use saved answers only")

    sub = add("select", "Rank a complete, scored round and keep the beam (updates rounds.csv).", design=True)
    sub.add_argument("--round", type=int, required=True)

    sub = add("replicate", "The replicate experiment: independent round-1 calls of both tracks, taking turns.",
              track=False)
    sub.add_argument("--replicates", type=int, default=data.REPLICATE_DESIGN["replicates"], help="optimiser calls per track")
    sub.add_argument("--candidates", type=int, default=data.REPLICATE_DESIGN["candidates"], help="candidates per call")
    sub.add_argument("--samples", type=int, default=data.REPLICATE_DESIGN["samples"], help="trajectories per candidate")
    sub.add_argument("--max-cost", type=float, required=True, help="USD for the replicates, everything included")
    sub.add_argument("--dry-run", action="store_true", help="Print what would run; call and start nothing.")

    add("replicate-status", "How far the replicate experiment is, and what it has cost.", track=False)

    sub = add("final", "Run each track's best instruction and mislead on fresh data.", track=False)
    sub.add_argument("--arms", nargs="+", help="Default: the best arm of each search")
    sub.add_argument("--samples", type=int, default=data.FINAL_SAMPLES)
    sub.add_argument("--max-cost", type=float, help="USD for the final run; no limit if left out")
    sub.add_argument("--dry-run", action="store_true", help="Print the commands; start nothing.")

    return parser.parse_args()


def main():
    args = parse_args()
    if args.command == "estimate":
        design = {**data.DESIGN, **{key: getattr(args, key) for key in data.DESIGN if getattr(args, key) is not None}}
        selection.check_design(design)
        runs.estimate(design, args.rounds, final_samples=args.final_samples)
    elif args.command == "status":
        status(args.track)
    elif args.command == "score":
        score_round(args.track, args.round, args.max_cost)
    elif args.command == "replicate":
        replicate(args.replicates, args.candidates, args.samples, args.max_cost, args.dry_run)
    elif args.command == "replicate-status":
        replicate_status()
    elif args.command == "final":
        affordable = runs.budget_guard("final", args.max_cost) if args.max_cost is not None else None
        runs.run_final(args.arms, args.samples, args.dry_run, affordable)
    else:
        design = selection.search_design(args.track, args.beam, args.candidates, args.stages)
        if args.command == "loop":
            loop(args.track, args.rounds, args.max_cost, args.review, design)
        elif args.command == "reflect":
            reflect(args.track, args.round, args.send, design)
        elif args.command == "run":
            runs.run_round(args.track, args.round, design, args.dry_run)
        else:
            selection.select_round(args.track, args.round, design)


if __name__ == "__main__":
    main()
