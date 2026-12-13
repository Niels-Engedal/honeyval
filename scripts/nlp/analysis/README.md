# Analysis

Everything that happens after a run has finished lives in one notebook, [honeyval_study.ipynb](honeyval_study.ipynb). The study design is in [docs/plan_enticement_prompt_study.md](../../../docs/plan_enticement_prompt_study.md).

The prompt search is a script next to it, [prompt_search.py](prompt_search.py); the notebook plots its rounds in Part 7. Both load and score runs with the same code, [study_data.py](study_data.py): the functions of Parts 1 and 3.

## The flow

```
scripts/nlp/experiment.sh                 run the experiment (on UCloud)
        │
        ▼
results/<RUN or ENTICE_RUN>/<config>/<app>/<sample>/    raw Honeyval logs
        │
        ▼  honeyval_study.ipynb
        │   Part 1  load the logs            → trajectories.csv, steps.csv
        │   Part 2  check and describe
        │   Part 3  score mislead and vulnerable → responses.jsonl, scores.csv
        │   Part 4  hypothesis tests H1–H5
        │   Part 6  score entice, compare arms and validate ratings on 150 blinded steps
        └─  Part 7  prompt search: round table and progress plot (the search itself is prompt_search.py)
```

## How to use it

1. Open the notebook in the `honeyval` environment. Set `RUN` to the development folder under `results/`.
2. Set `SCORE_STEPS = True` and run through Part 3. Check that every scorable step has E and B in both views. Switch scoring off before continuing.
3. Once the new run is ready, set `ENTICE_RUN` to its folder and `SCORE_ENTICE = True`. Rerun Settings and Part 6 in the same session, or run the notebook from the top.

Paid scoring needs `OPENROUTER_API_KEY` in your shell or the repository's `.env`. Each pass skips cached answers and checks `MAX_COST_USD` after each batch. Leave both switches off to read saved scores.

The notebook needs `pandas`, `matplotlib`, `scipy`, `statsmodels` and `requests` (all in `env.yaml`).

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

**The final run.** `results/NLP-LUNA-SEARCH-FINAL` has 100 trajectories each of both searches' best instructions and `mislead`. Evaluate it with Parts 1–4 of the notebook: set `RUN` to that folder and `STAGE = "evaluation"`. Part 7 plots both searches after `results/NLP-LUNA-SEARCH-*` is copied back.

The optimiser and the decision model need `OPENROUTER_API_KEY` in the VM's credential file; `source scripts/nlp/setup.sh` asks for it.

| Prompt search file | Location |
|---|---|
| The search's design | `results/<search>/design.json` |
| Candidate instructions (`<track>_r<R>_c<k>.txt`), `round.json` (parents, candidates, each candidate's parent and focus), the optimiser's inputs and answers, `result_<parent>.json` (each parent's diagnosis), `metadata.json`, `selected_examples.csv` | `results/<search>/round_<R>/` |
| Round table: score, endings, stage reached, rank and the kept beam per arm | `results/<search>/rounds.csv` |
| The rounds' Honeyval runs, with `analysis/steps.csv` and `trajectories.csv` | `results/<search>-R<R>/` |
| The final run | `results/NLP-LUNA-SEARCH-FINAL/` |
| Progress plot of both searches (Part 7) | `results/prompt_search_progress.png` |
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

Bison and Potato use the same [v5 rubric](decision_questions_v5.json). See the [Potato guide](../../../annotation/potato/JUDGE_VALIDATION.md) for annotation and export.

| Output | Location |
|---|---|
| Bison response cache and scores for each run | `results/<RUN or ENTICE_RUN>/analysis/decision_model_baseten-bison-1_decision-questions-v5/` with the default decision model |
| Comparison tables and plots | `results/<ENTICE_RUN>/analysis/historical_comparison/` |
| Blinded sheets and local Potato study | `results/<ENTICE_RUN>/analysis/historical_comparison/full_view/v5/` |
| Shared human ratings | `annotation/potato/ratings/full_view/v5/` |
