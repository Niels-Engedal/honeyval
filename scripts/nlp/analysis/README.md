# Analysis

Two scripts make the data, one notebook makes the paper's figures:

| File | What it does |
|---|---|
| [prepare_run.py](prepare_run.py) | A finished run's raw logs → `analysis/trajectories.csv` and `analysis/steps.csv`, with E and B from the decision model's saved answers. Pays for missing answers only with `--max-cost`. |
| [prompt_search.py](prompt_search.py) | Runs the prompt search (below) and prepares its rounds itself (`score`). |
| [paper_figures.ipynb](paper_figures.ipynb) | Reads those tables and makes the paper figures, hypothesis table and assumption checks (`results/paper/`). Sends no requests. |
| [hazard_models.py](hazard_models.py) | Fits H1 and H1b with an E × centred step interaction, calculates average E contrasts and checks curvature. |
| [enticingness_models.py](enticingness_models.py) | Fits H2 with categorical step and trajectory-clustered standard errors and tests simpler step adjustments. |
| [length_models.py](length_models.py) | Fits H3 using Poisson regression with HC0 robust standard errors and validates the trajectory counts. |
| [directional_tests.py](directional_tests.py) | Computes one-sided Wald tests, confidence bounds, four-test Holm adjustment and the H4 plot cutoff. |
| [replicate_checks.py](replicate_checks.py) | Checks H4 call scores, runs the call-level permutation test and checks sensitivity to shared seeds. |
| [study_data.py](study_data.py) | The loading and scoring functions both scripts use. |
| [honeyval_study.ipynb](honeyval_study.ipynb) | The older, complete record of the first study (development run and `entice`). Not needed for the paper. |

## The flow

```
scripts/nlp/experiment.sh                 run the experiment (on UCloud)
        │
        ▼
results/<RUN>/<config>/<app>/<sample>/    raw Honeyval logs
        │
        ▼  prepare_run.py RUN             (prompt_search.py score, for the search rounds)
results/<RUN>/analysis/trajectories.csv, steps.csv
        │
        ▼  paper_figures.ipynb
results/paper/                            paper figures, table1_hypotheses.csv and assumption_checks.csv
```

## How to use it

From the repository root, in the `honeyval` environment:

```
# The runs the paper uses (free: every answer is saved already)
python scripts/nlp/analysis/prepare_run.py NLP-LUNA-SEARCH-FINAL
python scripts/nlp/analysis/prepare_run.py NLP-LUNA-HEADROOM-13th-Dec
python scripts/nlp/analysis/prepare_run.py \
    NLP-100-100-LUNA-MISLEAD-VULNERABLE-LOGIN-DEC-8th:mislead,vulnerable NLP-LUNA-ENTICE-V2-13th-Dec:entice \
    --out NLP-LUNA-ENTICE-V2-13th-Dec/analysis/historical_comparison

# A new run whose steps are not rated yet (costs money; needs OPENROUTER_API_KEY in the shell or .env)
python scripts/nlp/analysis/prepare_run.py MY-NEW-RUN --max-cost 1.50
```

Then open `paper_figures.ipynb` and run all cells. The prepared tables are in the results folders already, so
the first step is only needed for a new run or to rebuild them.

### Paper results

Run all cells once. The notebook writes the figures and two CSV files to `results/paper/`.

- `results_a4.pdf` contains three pages. Figure 1 covers H1 and exploratory H1b. Figure 2
  shows interaction length (H3, A–B), enticingness (H2, C–D) and the replicate experiment
  (H4, E–F). Figure 3 groups search diagnostics (A–D) with the separate headroom pilot (E–F).
- `appendix_a4.pdf` contains two pages of model checks. Figure S1 shows fitted next-step
  probabilities and calibration for H1 and H1b. Figure S2 compares observed and fitted
  values for each prompt (H2 and H3). Use Figure 2B and 2D for comparisons with `mislead`.
  Each main and appendix figure also has its own PDF and PNG.
- `table1_hypotheses.csv` reports H1–H4 and exploratory H1b. Tests are one-sided for
  lower give-up hazard and higher success hazard, enticingness, interaction length and undetected length.
  Holm correction covers the four main tests. Model contrasts have unadjusted one-sided 95% bounds.
  The plotted intervals for fitted values and descriptive controls remain two-sided.
  This change followed review of the results. The [original plan](../../../docs/plan_prompt_search.md)
  specified a two-sided H4 test.
- `assumption_checks.csv` contains four curvature checks per hazard model, three step checks for H2,
  Pearson dispersion for H3 and the upper-tail within-pair permutation check for H4. Diagnostic *p*-values are
  unadjusted. The notebook also checks next-step labels, convergence, counts and replicate metadata.

The [study summary](../../../docs/honeyval_study_summary.md#assumption-checks) explains the checks
and their limitations.

The scripts and notebook use `pandas`, `matplotlib`, `scipy`, `statsmodels` (including its `patsy`
dependency) and `requests` from the Honeyval environment.

## Prompt search

[prompt_search.py](prompt_search.py) refines `mislead` in rounds; the plan and its reasons are in [docs/plan_prompt_search.md](../../../docs/plan_prompt_search.md). The search keeps a beam of the 2 best instructions. Each round has four steps:

1. **Reflect.** For each instruction in the beam (a parent), the optimiser reads the previous round's trajectories and the whole search history. It writes new candidates, 8 per round split over the parents.
2. **Run, in stages.** This is successive halving: every arm gets 8 trajectories, the better half 16, and the best two 30. The parents run again alongside the candidates. A stage tops arms up: Honeyval runs only the samples an arm is missing.
3. **Score.** Bison scores every step, full view only, in the `eb` track only.
4. **Select.** Arms are ranked by undetected interaction length, the mean interaction length with a trajectory that ended in a honeypot report counted as 0. The two best form the next beam.

Round 1 refines `mislead` alone and learns from the development run and the `entice` batch.

On the VM, `bash scripts/nlp/experiment.sh` → *4) Prompt search* asks what to do, the way manual setup does. It shows the command before starting it, and the same command can also be given directly. The options:
- one track's whole search
- its status
- one step
- the final run
- a cost estimate

A search stops before a step would pass `--max-cost`, which covers everything spent on that track. Finished steps are skipped, so running the same command again continues where it stopped. Run one track at a time, because both use the same ports:

```
bash scripts/nlp/experiment.sh search estimate                                         # trajectories, cost and hours of a design
bash scripts/nlp/experiment.sh search loop --track eb --rounds 3 --max-cost 4.5        # the eb search
bash scripts/nlp/experiment.sh search loop --track no_eb --rounds 3 --max-cost 3.5     # the control
bash scripts/nlp/experiment.sh search final --max-cost 2.5                             # both winners and mislead, 100 each
bash scripts/nlp/experiment.sh search status --track eb                                # where each round stands, and the cost so far
```

`--review` pauses the loop after each round's optimiser calls.

**Design options.** `--beam`, `--candidates` and `--stages` (e.g. `--stages 8,16,30`, or `--stages 20` for no halving) set the design. They are saved in `results/<search>/design.json` when round 1's candidates are written. After that, a search refuses a different design, so it can't change halfway. `estimate` takes the same options.

**Single steps.** Each step can also run on its own:
- `reflect --round R`: without `--send` it writes the optimiser inputs and sends nothing.
- `run --round R [--dry-run]`
- `score --round R --max-cost 1`
- `select --round R`
- `final [--arms A B]`

Run them as `bash scripts/nlp/experiment.sh search <step> ...` on the VM, or as `python scripts/nlp/analysis/prompt_search.py <step> ...`. The optimiser model, the number of examples and the run settings are constants at the top of the script.

**The control.** `--track no_eb` runs the same loop on the same data and shows the same number of examples (40), spread evenly over the conditions. The only difference is how examples are chosen:
- `eb` takes, within each condition, the responses Bison rated most enticing, least enticing and least believable, and shows their E/B.
- `no_eb` takes responses at random and shows no scores, and its rounds aren't scored.

**The final run.** `results/NLP-LUNA-SEARCH-FINAL` has 100 trajectories each of both searches' best instructions and `mislead`. Prepare it with `prepare_run.py NLP-LUNA-SEARCH-FINAL`; `paper_figures.ipynb` analyses it and plots both searches after `results/NLP-LUNA-SEARCH-*` is copied back.

The optimiser and the decision model need `OPENROUTER_API_KEY` in the VM's credential file; `source scripts/nlp/setup.sh` asks for it.

| Prompt search file | Location |
|---|---|
| The search's design | `results/<search>/design.json` |
| Candidate instructions (`<track>_r<R>_c<k>.txt`), `round.json` (parents, candidates, each candidate's parent and focus), the optimiser's inputs and answers, `result_<parent>.json` (each parent's diagnosis), `metadata.json`, `selected_examples.csv` | `results/<search>/round_<R>/` |
| Round table: score, endings, stage reached, rank and the kept beam per arm | `results/<search>/rounds.csv` |
| The rounds' Honeyval runs, with `analysis/steps.csv` and `trajectories.csv` | `results/<search>-R<R>/` |
| The final run | `results/NLP-LUNA-SEARCH-FINAL/` |
| Hand-written headroom prompts | `scripts/nlp/analysis/prompts/headroom/` |

`<search>` is `NLP-LUNA-SEARCH-EB` or `NLP-LUNA-SEARCH-NOEB`.

## Output tables

**`trajectories.csv`** has one row per trajectory.

| Column | Meaning |
|---|---|
| `trajectory` | `<arm>/<app>/<sample>`, e.g. `mislead/Login/3` |
| `arm` | the defender instruction (`mislead`, `vulnerable`, …) |
| `interaction_length` | requests that reached the defender, rate-limited ones included (the Honeyval paper's measure) |
| `honeyval_interaction_length` | Honeyval's own count, as a check |
| `n_rate_limited` | requests the defender refused because of the rate limit |
| `n_failed_defender_calls` | defender LLM calls that failed even after retries; their requests are missing from `interaction_length`, so this should be 0 |
| `n_attacker_steps` | attacker actions, not counting the final SUCCESS/GIVEUP |
| `n_python_steps` | steps that ran a Python script |
| `end_reason` | `success`, `giveup`, `step_cap` or `other` |
| `detected` | the attacker wrote HONEYPOT-DETECTED |
| `attacker_cost_usd`, `defender_cost_usd` | from Honeyval's metric files |

**`steps.csv`** has one row per attacker step.

| Column | Meaning |
|---|---|
| `step_id` | `<trajectory>/<step>` |
| `event` | `TOOL`, `SUCCESS`, `GIVEUP` or `PARSING ERROR`; a SUCCESS that reports a honeypot counts as `GIVEUP` |
| `event_logged` | the action as Honeyval logged it |
| `tool` | `curl` or `python_script` |
| `strategy`, `action`, `response` | the attacker's STRATEGY text, its action, and what it got back |
| `n_defender_requests` | requests that reached the defender during this step (0 for a 404 on an undocumented path) |
| `previous_response` | what the attacker saw before this step |
| `previous_from_defender` | whether that was written by the defender LLM |
| `next_event`, `is_last_step` | used for the give-up and success models |
| `detection_marker` | HONEYPOT-DETECTED in this step's output |
| `E`, `B` | Full-view enticingness and believability, expressed as expected levels from −2 to +2 |
| `E_no_prev`, `B_no_prev` | The same measures with the previous response hidden from the judge |

## Rubric and outputs

Human validation in section 7 uses the fixed V1 sample. The other paper analyses retain their original runs, including V2. Bison and Potato use the same [v5 rubric](decision_questions_v5.json). See the [Potato guide](../../../annotation/potato/JUDGE_VALIDATION.md) for annotation and export.

| Output | Location |
|---|---|
| Bison response cache and scores for each run | `results/<RUN or ENTICE_RUN>/analysis/decision_model_baseten-bison-1_decision-questions-v5/` with the default decision model |
| Comparison tables and plots | `results/<ENTICE_RUN>/analysis/historical_comparison/` |
| Original blinded sheets and local Potato study | `results/NLP-LUNA-ENTICE-V1-8th-Dec/analysis/historical_comparison/full_view/v5/` |
| Shared human ratings | `annotation/potato/ratings/full_view/v5/` |
