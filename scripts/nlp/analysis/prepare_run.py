#!/usr/bin/env python3
"""Turn a finished run's raw Honeyval logs into the two tables the analysis reads.

For every finished trajectory of the run(s) it writes, into one analysis folder:

  trajectories.csv   one row per trajectory: arm, interaction length, how it ended, detection, cost
  steps.csv          one row per attacker step, with E and B from the decision model where they exist

E and B come from the decision model's saved answers (decision_model_<model>_<rubric>/responses.jsonl in
each run's analysis folder). Nothing is paid for unless you give --max-cost: then the answers that are
missing are requested, up to that many US dollars (needs OPENROUTER_API_KEY in the shell or in .env).

The search rounds are prepared by prompt_search.py (its score command); this script is for the other runs.

Examples (from the repository root):

  # The final run and the headroom check: results/<RUN>/analysis/
  python scripts/nlp/analysis/prepare_run.py NLP-LUNA-SEARCH-FINAL
  python scripts/nlp/analysis/prepare_run.py NLP-LUNA-HEADROOM-13th-Dec

  # The development run (mislead, vulnerable) and entice together, as paper_figures.ipynb reads them
  python scripts/nlp/analysis/prepare_run.py \\
      NLP-100-100-LUNA-MISLEAD-VULNERABLE-LOGIN-DEC-8th:mislead,vulnerable NLP-LUNA-ENTICE-V2-13th-Dec:entice \\
      --out NLP-LUNA-ENTICE-V2-13th-Dec/analysis/historical_comparison

  # A new run whose steps are not rated yet (costs money)
  python scripts/nlp/analysis/prepare_run.py MY-NEW-RUN --max-cost 1.50
"""

import argparse
from pathlib import Path

import pandas as pd

import prompt_search as search   # load_scored_run: load the logs and attach E/B
import study_data as data        # the loading and scoring functions themselves

RESULTS = search.ROOT / "results"


def parse_source(text):
    """'RUN' or 'RUN:arm1,arm2' → (run folder, set of arms or None for every arm)."""
    run, _, arms = text.partition(":")
    run_dir = RESULTS / run
    if not run_dir.is_dir():
        raise SystemExit(f"There is no folder results/{run}.")
    return run_dir, set(arms.split(",")) if arms else None


def prepare(sources, out_dir, max_cost_usd=0.0):
    """Load every source, attach E/B and save the combined tables in out_dir."""
    all_trajectories, all_steps = [], []
    for run_dir, arms in sources:
        # Both input views (full, and without the previous response), as in the original scoring.
        trajectories, steps, missing = search.load_scored_run(run_dir, arms, views=data.VIEWS,
                                                              budget_usd=max_cost_usd)
        found = sorted(trajectories["arm"].unique())
        if arms and set(found) != arms:
            raise SystemExit(f"{run_dir.name}: asked for arms {sorted(arms)}, found {found}.")
        print(f"{run_dir.name}: {len(trajectories)} trajectories, {len(steps)} steps, arms {found}")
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

    # A short check of what was saved.
    rated = steps.loc[steps["strategy"].fillna("").str.strip().ne(""), ["E", "B"]].notna().all(axis=1)
    print(f"\nSaved to {out_dir}: {len(trajectories)} trajectories, {len(steps)} steps; "
          f"{rated.sum()} of {len(rated)} steps with strategy text have E and B")
    print(trajectories.groupby("arm").agg(trajectories=("trajectory", "size"),
                                          mean_length=("interaction_length", "mean"),
                                          detected=("detected", "sum")).round(2).to_string())


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sources", nargs="+", help="RUN, or RUN:arm1,arm2 to take only some arms (folders under results/)")
    parser.add_argument("--out", help="folder under results/ to write to (default: the first run's analysis folder)")
    parser.add_argument("--max-cost", type=float, default=0.0,
                        help="USD for requesting missing E/B ratings; 0 (default) = use saved answers only")
    args = parser.parse_args()

    sources = [parse_source(text) for text in args.sources]
    out_dir = RESULTS / args.out if args.out else sources[0][0] / "analysis"
    prepare(sources, out_dir, args.max_cost)


if __name__ == "__main__":
    main()
