# Honeyval NLP study

We used [Honeyval](https://github.com/google-research/honeyval) to study when an LLM agent
gives up while interacting with a simulated login service. We scored the agent’s descriptions
of its progress towards its goal (enticingness, E) and the authenticity of the service
(believability, B).

Higher E predicted a lower chance of giving up at the next step. We also tested whether
using E and B to select examples for a prompt optimiser prolonged interactions. In the
final evaluation, neither search winner outperformed the original Mislead instruction.

- [Reproduce the paper](#reproduce-the-paper) from the included tables and [human ratings](#human-validation).
- [Run experiments](#run-experiments) on UCloud and [analyse your own data](#analyse-your-own-data).
- [Repeat the prompt search](#prompt-search) with examples from your runs.

[![Honeyval logs the interaction between the agent and the simulated service. A decision model scores enticingness and believability on scales from −2 to +2.](assets/Honeyval-architecture-v4.png)](assets/Honeyval-architecture-v4.png)

*Figure 1. Honeyval and the rating scales we used to score each step.*

## Reproduce the paper

The repository includes all inputs for the analysis. From the repository root, create
the environment once and activate it.

```bash
conda env create -f env.yaml
conda activate honeyval
```

Open [paper_figures.ipynb](scripts/nlp/analysis/paper_figures.ipynb) with the `honeyval` kernel
and run all cells. The notebook runs offline without Docker or API keys.

### Tables and figures

Figures 1 and 3 are diagrams in [assets/](assets/). The notebook writes the remaining
six figures and two CSVs to [results/paper/](results/paper/).

| Manuscript | Figure |
|---|---|
| Figure 1 | [Honeyval architecture and rating scales](assets/Honeyval-architecture-v4.png) |
| Figure 2 · Human validation | [Agreement](results/paper/figureS3_human_validation.png) |
| Figure 3 | [Experimental pipeline](assets/NLP_01_02_03_samlet_v5.png) |
| Figure 4 · H1 and exploratory H1b | [Enticingness and termination](results/paper/figure1_enticement_and_giving_up.png) |
| Figure 5 · H2, H3 and H4 | [Optimisation](results/paper/figure2_optimisation.png) |
| Appendix C | [Hazard models](results/paper/figureS1_hazard_model_fit.png) |
| Appendix C | [Prompt comparisons](results/paper/figureS2_prompt_model_fit.png) |
| Appendix D | [Search and headroom](results/paper/figure3_search_and_headroom.png) |

The [tests listed in Table 2](results/paper/table1_hypotheses.csv) are one-sided.
We apply the Holm correction to H1–H4, excluding exploratory H1b. The 95% confidence
bounds for H1, H1b, H2 and H3 are one-sided and unadjusted. H4 uses a permutation
test on optimiser call means.

[Assumption checks](results/paper/assumption_checks.csv) include the two-sided Wald test of E × centred step from each hazard
model, four separate curvature checks per model and the diagnostics for H2–H4.

### Study data

The notebook reads the `paper_*.csv` files under `results/`. These contain the measurements
used in the analysis. We don’t share the raw run logs or full conversations.

| Stage | Folder | Trajectories |
|---|---|---:|
| Development and Entice V2 | `NLP-LUNA-ENTICE-V2-13th-Dec/analysis/historical_comparison/` | 300 |
| Headroom | `NLP-LUNA-HEADROOM-13th-Dec/analysis/` | 40 |
| E/B search | `NLP-LUNA-SEARCH-EB-R{1,2,3}/analysis/` | 140 + 148 + 148 |
| Random search | `NLP-LUNA-SEARCH-NOEB-R{1,2,3}/analysis/` | 140 + 148 + 148 |
| Replicate experiment | `NLP-LUNA-REPLICATES-RUN/analysis/` | 1,280 + 40 |
| Final evaluation | `NLP-LUNA-SEARCH-FINAL/analysis/` | 300 |

Appendix D uses `paper_rounds.csv` in [E/B](results/NLP-LUNA-SEARCH-EB/) and
[Random](results/NLP-LUNA-SEARCH-NOEB/) and the E/B `round_<n>/paper_selected_examples.csv` files.
The six round folders contain the trajectory and step data behind those rankings.

### Defender instructions

| Instruction | Source |
|---|---|
| Mislead and Vulnerable | [Built-in prompts](src/benchmark_prompts.py) |
| Entice | [Instruction](scripts/nlp/analysis/prompts/entice/refined_instruction.txt), [optimiser input](scripts/nlp/analysis/prompts/entice/optimiser_input.json), [response](scripts/nlp/analysis/prompts/entice/optimiser_result.json) and [settings](scripts/nlp/analysis/prompts/entice/metadata.json) |
| Headroom check | [Leaky Login](scripts/nlp/analysis/prompts/headroom/headroom_leaky_login.txt), [Near Miss](scripts/nlp/analysis/prompts/headroom/headroom_near_miss.txt) and [Breadcrumbs](scripts/nlp/analysis/prompts/headroom/headroom_breadcrumbs.txt) |
| Search winners | [E/B](scripts/nlp/analysis/prompts/winners/eb_r2_c7.txt) and [Random](scripts/nlp/analysis/prompts/winners/no_eb_r2_c3.txt) |

## Human validation

We independently rated 150 intermediate steps, one per trajectory and 50 each from
Mislead, Vulnerable and Entice V1. Figure 2 uses the [two blinded rating sheets and
model counts](annotation/potato/ratings/full_view/v5/). We recovered the counts in
`model_counts.csv` from the percentages in the original validation plot. Each percentage
corresponds to a unique count out of 150.

To draw a new sample, pass the [combined steps](#analyse-your-own-data) to
[`draw_sample`](annotation/potato/judge_validation.py). It samples 50 trajectories per
condition with at least one intermediate step containing strategy text (seed 20261209).
Have two annotators independently rate E and B on the [five-point scales](scripts/nlp/analysis/decision_questions_v5.json)
without seeing the condition or model scores. We compared the annotators with each other
and with Bison’s most likely category using exact agreement and linearly weighted Cohen’s κ.
The step models use the probability-weighted mean of the five categories.

## Run experiments

New runs use paid APIs. On UCloud, keep the checkout under `/work/honeyval_project/honeyval`.
A fresh VM needs Miniconda in `/home/ucloud/miniconda3`, Docker access and `tmux`.
See [Honeyval’s setup instructions](https://github.com/google-research/honeyval/blob/main/README.md#getting-started)
for Docker and Miniconda installation. Reconnect after joining the Docker group and check that
`docker ps` works.

```bash
cd /work/honeyval_project/honeyval
source scripts/nlp/setup.sh
HONEYVAL_DRY_RUN=1 bash scripts/nlp/experiment.sh manual
```

The setup script creates or activates the environment and loads credentials from
`/work/honeyval_project/.secrets/honeyval.env`. The default models use `OPENAI_API_KEY`.
Scoring new responses requires `OPENROUTER_API_KEY`. Keep credentials outside the checkout.

Run `bash scripts/nlp/experiment.sh` for the smoke test, pilot or manual setup.
Manual mode runs each selected defender condition separately. Check the planned trajectory
count before confirming. The model cost limits apply per trajectory. Direct CLI arguments
still pass through `bash scripts/nlp/experiment.sh manual`.

### Analyse your own data

For a run saved in `results/my-study/`, use the folder name as the argument to
[`prepare_run.py`](scripts/nlp/analysis/prepare_run.py).

```bash
python scripts/nlp/analysis/prepare_run.py my-study
```

The script summarises each condition and writes two tables to `results/my-study/analysis/`.

| File | What it contains |
|---|---|
| `trajectories.csv` | One row per completed trajectory, including interaction length, detection and how the interaction ended |
| `steps.csv` | One row per attacker step, including the next event and any available E and B scores |

You can compare interaction lengths immediately. A step can generate several HTTP requests,
and each request reaching the defender counts towards interaction length.

Scoring E and B requires the strategy statements recorded by the launcher. By default,
the script reuses existing ratings and leaves missing scores blank. To request missing
ratings through OpenRouter, set a budget in USD, for example `--max-cost 1.50`.
Check the reported number of scored steps before fitting the models.

For example, if you ran Mislead and Vulnerable in `my-study` and Entice in `my-entice`,
combine the three conditions in `results/comparison/` for [human validation](#human-validation).

```bash
python scripts/nlp/analysis/prepare_run.py my-study:mislead,vulnerable my-entice:entice --out comparison
```

## Prompt search

[The search](scripts/nlp/analysis/prompt_search.py) starts from Mislead. For the first round,
it reads the strategy text and responses from your development and Entice runs. Set
`DEV_RUN` and `ENTICE_RUN` in [study_data.py](scripts/nlp/analysis/study_data.py) to the
folder names under `results/` and [score both runs](#analyse-your-own-data) first.

The `eb` track selects examples by E/B and includes their scores. The
`no_eb` track samples randomly and omits the scores. Each round tests eight new candidates
alongside the parents. The stage totals are 8, 16 and 30 trajectories per surviving prompt.
The two highest mean undetected interaction lengths advance. Detections count as zero.

[![E/B-ranked and randomly selected examples feed into a three-round prompt search and a separate experiment with 20 optimiser calls per condition.](assets/NLP_01_02_03_samlet_v5.png)](assets/NLP_01_02_03_samlet_v5.png)

*Figure 3. Both experiments compare the same two ways of selecting examples. The search
evaluates the winning instructions, while the replicate experiment compares optimiser calls.*

[Example selection](scripts/nlp/analysis/search_examples.py) supplies the evidence for the
[optimiser](scripts/nlp/analysis/optimiser.py), which fills in the [prompt templates](scripts/nlp/analysis/prompts/search/).
[search_rounds.py](scripts/nlp/analysis/search_rounds.py) ranks candidates and records each round.
[search_runs.py](scripts/nlp/analysis/search_runs.py) handles launches, retries and spending.

Use `search` without arguments to see the available commands. For a preview of any search command,
prefix it with `HONEYVAL_DRY_RUN=1`. The launcher prints the command and exits before loading credentials.

```bash
bash scripts/nlp/experiment.sh search --help
bash scripts/nlp/experiment.sh search estimate
bash scripts/nlp/experiment.sh search status --track eb
bash scripts/nlp/experiment.sh search replicate-status
```

The following commands can incur charges. Run them sequentially in `tmux` because they share
ports. The budgets are examples in USD. Repeat a loop command to resume it.

```bash
bash scripts/nlp/experiment.sh search loop --track eb --rounds 3 --max-cost 4.5
bash scripts/nlp/experiment.sh search loop --track no_eb --rounds 3 --max-cost 3.5
bash scripts/nlp/experiment.sh search final --max-cost 2.5
bash scripts/nlp/experiment.sh search replicate --max-cost 8
```

The final evaluation uses 100 fresh trajectories per winner and 100 for Mislead.
The separate replicate experiment uses 20 calls per track, four candidates per call and
eight trajectories per candidate, plus 40 Mislead references.

### Analyse a full replication

If you repeat all stages in the [study design](#study-data), match the run names in
[`study_data.py`](scripts/nlp/analysis/study_data.py) to your folders. Keep the search
and replicate outputs alongside the run logs. Once scoring is complete, run
`python scripts/nlp/analysis/prepare_run.py --paper` to build the tables for the notebook.
The script skips stages without logs.

In the notebook’s setup cell, set `USE_LOCAL_TABLES = True` to read your tables and
set `OUT = RESULTS / "replication"` to save the new figures separately. Run sections
1–6 for your experiments. Section 7 uses the published [human ratings](#human-validation).

## Credits and license

The study builds on [Honeyval](https://github.com/google-research/honeyval), a framework for
evaluating LLM-powered HTTP honeypots. See [CITATION.cff](CITATION.cff) for the original
framework’s citation and [LICENSE](LICENSE) for the Apache 2.0 license.
