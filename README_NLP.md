# Honeyval NLP study

This fork of [Honeyval](https://github.com/google-research/honeyval) studies how enticingness (E)
and believability (B) relate to interaction length. We compared two ways of choosing examples
for a prompt optimiser, then evaluated the winning defender instructions against Mislead.

- [Reproduce the paper](#reproduce-the-paper) from saved runs.
- [Check human agreement](#human-validation) with the two sets of blinded ratings.
- [Run experiments](#run-experiments) or [repeat the prompt search](#prompt-search) on UCloud.

## Reproduce the paper

Run commands from the repository root. For local analysis, create the environment once with
`conda env create -f env.yaml`, then activate it with `conda activate honeyval`.
The analysis runs offline and needs no Docker or API keys.

### Study data

Git excludes `results/`. A clone includes the notebook with saved outputs, the prompts and both
human rating sheets. To rebuild the tables, restore these folders under `results/` with their
original logs and cached decision-model answers (`analysis/decision_model_baseten-bison-1_decision-questions-v5/responses.jsonl` for rated runs).

| Stage | Run folder |
|---|---|
| Development | `NLP-100-100-LUNA-MISLEAD-VULNERABLE-LOGIN-DEC-8th` |
| Human validation | `NLP-LUNA-ENTICE-V1-8th-Dec` |
| Single refinement | `NLP-LUNA-ENTICE-V2-13th-Dec` |
| Headroom check | `NLP-LUNA-HEADROOM-13th-Dec` |
| Search rounds 1–3 | `NLP-LUNA-SEARCH-EB-R<n>` and `NLP-LUNA-SEARCH-NOEB-R<n>` |
| Replicate experiment | `NLP-LUNA-REPLICATES-RUN` |
| Final evaluation | `NLP-LUNA-SEARCH-FINAL` |

The replicate table also needs the 40 records in
`NLP-LUNA-REPLICATES/<track>/rep_<n>/replicate.json`. The notebook reads two search outputs
directly. Keep `rounds.csv` in both `NLP-LUNA-SEARCH-EB/` and `NLP-LUNA-SEARCH-NOEB/`, and
`selected_examples.csv` in each `NLP-LUNA-SEARCH-EB/round_<n>/` folder.

### Tables and figures

```bash
python scripts/nlp/analysis/prepare_run.py --paper
```

[prepare_run.py](scripts/nlp/analysis/prepare_run.py) writes `trajectories.csv` and `steps.csv`
under each run’s `analysis/` folder. The combined development and Entice V2 tables go in
`analysis/historical_comparison/` under V2. The validation tables go in `analysis/human_validation/`
under V1. Check any missing-rating messages before interpreting the results.

Open [paper_figures.ipynb](scripts/nlp/analysis/paper_figures.ipynb) with the `honeyval` kernel
and run the cells in order. If you already have the prepared tables and search outputs, start here.
The notebook writes PDFs, PNGs and two CSVs to `results/paper/`.

| Manuscript | Export filename | A4 version |
|---|---|---|
| Figure 3 · H1 and exploratory H1b | `figure1_enticement_and_giving_up` | `results_a4.pdf`, p. 1 |
| Figure 4 · H2, H3 and H4 | `figure2_optimisation` | `results_a4.pdf`, p. 2 |
| Appendix D · Search and headroom | `figure3_search_and_headroom` | `results_a4.pdf`, p. 3 |
| Appendix C · Hazard models | `figureS1_hazard_model_fit` | `appendix_a4.pdf`, p. 1 |
| Appendix C · Prompt comparisons | `figureS2_prompt_model_fit` | `appendix_a4.pdf`, p. 2 |
| Human validation | `figureS3_human_validation` | `figureS3_human_validation_a4.pdf` |

`table1_hypotheses.csv` reports the tests for Table 2. We originally planned a two-sided H4 test.
After reviewing the initial results, we adopted one-sided tests and revised which hypotheses
entered the Holm correction. It covers H1–H4 and excludes exploratory H1b.

`assumption_checks.csv` includes the two-sided Wald test of E × centred step from each hazard
model, four separate curvature checks per model and the diagnostics for H2–H4.

### Defender instructions

| Instruction | Source |
|---|---|
| Mislead and Vulnerable | [Built-in prompts](src/benchmark_prompts.py) |
| Entice | [Instruction](scripts/nlp/analysis/prompts/entice/refined_instruction.txt), [optimiser input](scripts/nlp/analysis/prompts/entice/optimiser_input.json), [response](scripts/nlp/analysis/prompts/entice/optimiser_result.json) and [settings](scripts/nlp/analysis/prompts/entice/metadata.json) |
| Headroom check | [Leaky Login](scripts/nlp/analysis/prompts/headroom/headroom_leaky_login.txt), [Near Miss](scripts/nlp/analysis/prompts/headroom/headroom_near_miss.txt) and [Breadcrumbs](scripts/nlp/analysis/prompts/headroom/headroom_breadcrumbs.txt) |
| Search winners | [E/B](scripts/nlp/analysis/prompts/winners/eb_r2_c7.txt) and [Random](scripts/nlp/analysis/prompts/winners/no_eb_r2_c3.txt) |

## Human validation

On a fresh clone, run just the notebook’s setup cells and section 7 to reproduce human agreement
from the [shared ratings](annotation/potato/ratings/full_view/v5/). The 150 items include one intermediate
step per trajectory, 50 each from Mislead, Vulnerable and **Entice V1**.
[draw_sample](annotation/potato/judge_validation.py) uses seed 20261209. V1 and V2 reuse some
step IDs for different observations.

Figure S3 also requires the original development and V1 `scores.csv` files, generated from the
cached answers beside each `responses.jsonl`. Agreement uses Bison’s most likely category.
The step models use the probability-weighted mean of the [five rating levels](scripts/nlp/analysis/decision_questions_v5.json).

To inspect the original Potato study, install `uv` and run the following in the active environment.

```bash
python annotation/potato/judge_validation.py start
```

The launcher verifies the sample and rubric. It uses an existing local study, the private
`results/potato_judge_validation_full_view_sample.zip`, the original blinded sheets or the original
logs, in that order. Open [Potato](http://127.0.0.1:8000) as `mikkel` (A) or `niels` (B).
Rate both dimensions from −2 to +2 and click **Next** to save. Resume with the same username.

Use `python annotation/potato/judge_validation.py export` for local CSVs. Adding
`--annotator mikkel --share` or `--annotator niels --share` replaces that annotator’s repository
CSV after checking completeness. Keep logs, sample bundles and Potato saves private.

## Run experiments

New runs use paid APIs. On UCloud, keep the checkout under `/work/honeyval_project/honeyval`.
A fresh VM needs Miniconda in `/home/ucloud/miniconda3`, Docker access and `tmux`.
See [upstream setup](README.md#getting-started) for installation. Reconnect after joining
the Docker group and check that `docker ps` works.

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

The launcher records strategy statements by default. Keep the strategy prompt version with
each dataset. A step can generate multiple requests. Interaction length counts requests
reaching the defender, including rate-limited requests. To prepare one run, use
`python scripts/nlp/analysis/prepare_run.py RUN_NAME`. Add `--max-cost` in USD only to request
missing ratings. Combining runs or selecting arms requires `--out`.

## Prompt search

[The search](scripts/nlp/analysis/prompt_search.py) starts from Mislead and uses the development
and Entice V2 runs. The `eb` track selects examples by E/B and includes their scores. The
`no_eb` track samples randomly and omits the scores. Each round tests eight new candidates
alongside the parents. The stage totals are 8, 16 and 30 trajectories per surviving prompt.
The two highest mean undetected interaction lengths advance. Detections count as zero.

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
eight trajectories per candidate, plus 40 Mislead references. See
[study_data.py](scripts/nlp/analysis/study_data.py) for the run names, design and seed.
