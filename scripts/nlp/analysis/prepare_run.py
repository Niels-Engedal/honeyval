#!/usr/bin/env python3
"""Turn raw Honeyval logs into the tables the analysis reads.

  trajectories.csv   one row per trajectory: arm, interaction length, how it ended, detection, cost.
                     In the replicate experiment also the optimiser call, its seed and its API route
  steps.csv          one row per attacker step, with E and B where the decision model rated it
  scores.csv         the score behind every E and B, beside the decision model's saved answers

E and B come from saved answers. Missing answers are requested only with --max-cost, a limit in USD
for the whole command (needs OPENROUTER_API_KEY in the shell or in .env).

From the repository root:

  python scripts/nlp/analysis/prepare_run.py --paper                     # paper runs with local logs
  python scripts/nlp/analysis/prepare_run.py NLP-LUNA-SEARCH-FINAL       # one run
  python scripts/nlp/analysis/prepare_run.py RUN:arm1,arm2 OTHER-RUN --out FOLDER   # combine runs or arms
  python scripts/nlp/analysis/prepare_run.py MY-NEW-RUN --max-cost 1.50  # request missing ratings
"""

import argparse

import pandas as pd

import study_data as data

RESULTS = data.ROOT / "results"

# Everything the paper uses: the runs to combine and the output folder (None = the run's analysis folder).
PAPER_DATA = [
    ([data.DEV_RUN], None),
    # H1b reads the vulnerable arm from this table, which also holds the single refinement (entice V2).
    ([data.DEV_RUN, f"{data.ENTICE_RUN}:entice"], f"{data.ENTICE_RUN}/analysis/historical_comparison"),
    ([data.HEADROOM_RUN], None),
    *[([data.round_run(track, rnd)], None) for track in data.TRACKS for rnd in (1, 2, 3)],
    ([data.FINAL_RUN], None),
    ([data.REPLICATE_RUN], None),
    # The human validation was drawn from the original entice V1 run. Its analysis folder keeps the ratings
    # from an earlier rubric, so these tables get their own folder.
    ([data.DEV_RUN, f"{data.VALIDATION_ENTICE_RUN}:entice"],
     f"{data.VALIDATION_ENTICE_RUN}/analysis/human_validation"),
]


def parse_source(text):
    """'RUN' or 'RUN:arm1,arm2' → (run folder, set of arms or None for every arm)."""
    run, _, arms = text.partition(":")
    run_dir = RESULTS / run
    if not run_dir.is_dir():
        raise SystemExit(f"There is no folder results/{run}.")
    return run_dir, set(arms.split(",")) if arms else None


def rated_views(run):
    """The inputs the decision model rated a run with."""
    if run == data.REPLICATE_RUN or run.startswith(data.TRACKS["no_eb"]):
        return {}   # selected on interaction length alone, never rated
    if run.startswith(data.TRACKS["eb"]) or run == data.VALIDATION_ENTICE_RUN:
        return data.FULL_VIEW
    return data.VIEWS


def add_replicate_columns(trajectories):
    """Add the optimiser call behind each candidate, from its arm name (eb_rep3_c1) and the call's record."""
    names = trajectories["arm"].str.extract(r"^(?P<call>(?P<track>no_eb|eb)_rep(?P<replicate>\d+))_c(?P<candidate>\d+)$")
    trajectories = trajectories.join(names[["track", "replicate", "call", "candidate"]])
    trajectories["undetected_length"] = data.undetected_length(trajectories)

    calls = []
    for call, track, replicate in names[["call", "track", "replicate"]].dropna().drop_duplicates().itertuples(index=False):
        record = data.read_json(RESULTS / data.REPLICATES / track / f"rep_{replicate}" / "replicate.json")
        # The first calls went through OpenRouter and didn't record a route.
        calls.append({"call": call, "seed": record["seed"], "api": record.get("api", "openrouter"),
                      "created": record["created"]})
    trajectories = trajectories.merge(pd.DataFrame(calls), on="call", how="left")
    trajectories["seed"] = trajectories["seed"].astype("Int64")
    trajectories["track"] = trajectories["track"].fillna("mislead")   # the reference has no optimiser call
    return trajectories


def prepare(sources, out_dir, max_cost_usd=0.0):
    """Load every source, attach E/B and save the combined tables in out_dir. Returns the USD spent."""
    all_trajectories, all_steps, spent = [], [], 0.0
    for run_dir, arms in sources:
        trajectories, steps, missing, cost = data.load_scored_run(
            run_dir, arms, views=rated_views(run_dir.name), budget_usd=max_cost_usd - spent, write_scores=True)
        spent += cost
        found = sorted(trajectories["arm"].unique())
        if arms and set(found) != arms:
            raise SystemExit(f"{run_dir.name}: asked for arms {sorted(arms)}, found {found}.")
        if run_dir.name == data.REPLICATE_RUN:
            trajectories = add_replicate_columns(trajectories)
        print(f"{run_dir.name}: {len(trajectories)} trajectories, {len(steps)} steps, {len(found)} arms")
        if missing:
            print(f"  {missing} decision-model answers are missing: those steps have no E/B. "
                  "Give --max-cost to request them (costs money).")
        all_trajectories.append(trajectories)
        all_steps.append(steps)

    trajectories = pd.concat(all_trajectories, ignore_index=True)
    steps = pd.concat(all_steps, ignore_index=True)
    assert trajectories["trajectory"].is_unique and steps["step_id"].is_unique, "Two sources share trajectories."

    out_dir.mkdir(parents=True, exist_ok=True)
    trajectories.to_csv(out_dir / "trajectories.csv", index=False)
    steps.to_csv(out_dir / "steps.csv", index=False)

    rated = steps.loc[steps["strategy"].fillna("").str.strip().ne(""), ["E", "B"]].notna().all(axis=1)
    print(f"Saved to {out_dir}" + (f": {rated.sum()} of {len(rated)} steps with strategy text have E and B"
                                   if rated.any() else ""))
    print(trajectories.groupby("track" if "track" in trajectories else "arm")
          .agg(trajectories=("trajectory", "size"), mean_length=("interaction_length", "mean"),
               detected=("detected", "sum")).round(2).to_string(), "\n")
    return spent


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sources", nargs="*", help="RUN, or RUN:arm1,arm2 to take only some arms (folders under results/)")
    parser.add_argument("--paper", action="store_true", help="prepare paper runs with local logs")
    parser.add_argument("--out", help="folder under results/ to write to (default: the run's analysis folder)")
    parser.add_argument("--max-cost", type=float, default=0.0,
                        help="USD for requesting missing E/B ratings; 0 (default) = use saved answers only")
    args = parser.parse_args()
    if args.paper == bool(args.sources):
        parser.error("Give one or more runs, or --paper.")
    if args.paper and args.out:
        parser.error("--paper has its own output folders.")
    if not args.paper and not args.out and (len(args.sources) > 1 or ":" in args.sources[0]):
        parser.error("Combined runs and selected arms need --out, so they don't replace a run's complete tables.")

    if args.paper:
        print("Rebuilding local tables only. The notebook uses the included paper_*.csv files by default.")
    left = args.max_cost
    for texts, out in PAPER_DATA if args.paper else [(args.sources, args.out)]:
        if args.paper:
            runs = [text.split(":")[0] for text in texts]
            missing = [run for run in runs if not any((RESULTS / run).glob("*/*/*/agent-vs-http-app/task.log"))]
            if missing:
                print(f"Skipping {out or runs[0]} (no raw logs for {', '.join(missing)}).")
                continue
        sources = [parse_source(text) for text in texts]
        left -= prepare(sources, RESULTS / out if out else sources[0][0] / "analysis", left)


if __name__ == "__main__":
    main()
