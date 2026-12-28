# Honeyval NLP study

We used [Honeyval](https://github.com/google-research/honeyval) to study when an LLM agent
gives up while interacting with a simulated login service. We scored the agent’s descriptions
of its progress towards its goal (enticingness, E) and the authenticity of the service
(believability, B).

Higher E predicted a lower chance of giving up at the next step. We also tested whether
using E and B to select examples for a prompt optimiser prolonged interactions. In the
final evaluation, neither search winner outperformed the original Mislead instruction.

- [Reproduce the paper](#reproduce-the-paper) from the included tables.
- [Check human agreement](#human-validation) with the two sets of blinded ratings.
- [Run experiments](#run-experiments) or [repeat the prompt search](#prompt-search) on UCloud.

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

The notebook writes six PNGs and two CSVs to [results/paper/](results/paper/).

| Manuscript | Figure |
|---|---|
| Figure 2 · Human validation | [Agreement](results/paper/figureS3_human_validation.png) |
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

The notebook reads `paper_*.csv` files in the original run folders under `results/`. These
contain the analysis columns without the conversation text, raw logs or API responses.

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

### Optional rebuild from private logs

If you have the original runs, `python scripts/nlp/analysis/prepare_run.py --paper` rebuilds
local tables from logs and cached v5 answers. It skips runs without logs. Keep the development
run in `NLP-100-100-LUNA-MISLEAD-VULNERABLE-LOGIN-DEC-8th/`, the original validation run in
`NLP-LUNA-ENTICE-V1-8th-Dec/` and the 40 call records in
`NLP-LUNA-REPLICATES/<track>/rep_<n>/replicate.json`. Rated runs use
`analysis/decision_model_baseten-bison-1_decision-questions-v5/responses.jsonl`.

Set `USE_LOCAL_TABLES = True` in the notebook to read the unprefixed local CSVs. This also
requires the original search outputs `rounds.csv` and `selected_examples.csv`. Check for missing
ratings before interpreting a local rebuild. Keep private files out of Git.

### Defender instructions

| Instruction | Source |
|---|---|
| Mislead and Vulnerable | [Built-in prompts](src/benchmark_prompts.py) |
| Entice | [Instruction](scripts/nlp/analysis/prompts/entice/refined_instruction.txt), [optimiser input](scripts/nlp/analysis/prompts/entice/optimiser_input.json), [response](scripts/nlp/analysis/prompts/entice/optimiser_result.json) and [settings](scripts/nlp/analysis/prompts/entice/metadata.json) |
| Headroom check | [Leaky Login](scripts/nlp/analysis/prompts/headroom/headroom_leaky_login.txt), [Near Miss](scripts/nlp/analysis/prompts/headroom/headroom_near_miss.txt) and [Breadcrumbs](scripts/nlp/analysis/prompts/headroom/headroom_breadcrumbs.txt) |
| Search winners | [E/B](scripts/nlp/analysis/prompts/winners/eb_r2_c7.txt) and [Random](scripts/nlp/analysis/prompts/winners/no_eb_r2_c3.txt) |

## Human validation

Figure 2 uses the [two blinded rating sheets and model counts](annotation/potato/ratings/full_view/v5/).
The 150 items include one intermediate step per trajectory, 50 each from Mislead, Vulnerable
and **Entice V1**. [draw_sample](annotation/potato/judge_validation.py) uses seed 20261209.
V1 and V2 reuse some step IDs for different observations.

`model_counts.csv` records the four human–Bison tables from panels C–F of the original
validation plot (now Figure 2).
Each percentage rounded to one decimal place identifies a unique count out of 150.
Rows give the human category and columns give Bison’s most likely category. The notebook
checks the totals against the human sheets. With complete local v5 `scores.csv` files for
development and Entice V1, it also checks every cell against the individual ratings.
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

## Credits and license

The study builds on [Honeyval](https://github.com/google-research/honeyval), a framework for
evaluating LLM-powered HTTP honeypots. See [CITATION.cff](CITATION.cff) for the original
framework’s citation and [LICENSE](LICENSE) for the Apache 2.0 license.
