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

[prompt_search.py](prompt_search.py) refines `mislead` in rounds, ProTeGi/GEPA-style; the plan is in [docs/plan_prompt_search.md](../../../docs/plan_prompt_search.md). Each round has four steps:

1. **Reflect.** The optimiser reads the previous round's scored trajectories and writes 4 candidate instructions, each fixing a different shortcoming it diagnosed.
2. **Run.** Honeyval runs the parent again and each candidate, 20 trajectories each.
3. **Score.** Bison scores every step, full view only, in the `eb` track only.
4. **Select.** The arm with the longest mean interaction length becomes the next parent, provided it has at most 2 honeypot reports and no successes.

Round 1 refines `mislead` and learns from the development run and the `entice` batch.

On the VM, `bash scripts/nlp/experiment.sh` → *4) Prompt search* asks what to do, the way manual setup does: the whole search, its status, or one step. It shows the command before starting it. The same command can also be given directly. The whole search stops before a step would pass `--max-cost` (USD for this track, everything included). Finished steps are skipped, so running the same command again continues where it stopped:

```
bash scripts/nlp/experiment.sh search loop --track eb --rounds 3 --max-cost 10            # the search
bash scripts/nlp/experiment.sh search loop --track eb --rounds 3 --max-cost 10 --review   # pause after each optimiser call
bash scripts/nlp/experiment.sh search loop --track eb --rounds 3 --max-cost 12 --final    # and the final run
bash scripts/nlp/experiment.sh search status --track eb                                   # where each round stands, and the cost so far
```

Each step can also run on its own: `reflect --round R` (without `--send` it writes the optimiser input and sends nothing), `run --round R [--dry-run]`, `score --round R --max-cost 1`, `select --round R` and `final [--arm A]`. Run them as `bash scripts/nlp/experiment.sh search <step> ...` on the VM, or as `python scripts/nlp/analysis/prompt_search.py <step> ...`. Settings such as the number of candidates, the trajectories per arm, the optimiser model and the detection limit are constants at the top of the script.

`--track no_eb` is the control. It runs the same loop on the same data and shows the same number of examples (40), spread evenly over the conditions. The only difference is how examples are chosen. The `eb` track takes, within each condition, the responses Bison rated most enticing, least enticing and least believable, and shows their E/B. The control takes responses at random and shows no scores, and its rounds aren't scored.

The final run, `results/<search>-FINAL`, has 100 trajectories each of the winner and `mislead`. Evaluate it with Parts 1–4 of the notebook: set `RUN` to that folder and `STAGE = "evaluation"`. Part 7 plots the search after `results/NLP-LUNA-SEARCH-*` is copied back.

The optimiser and the decision model need `OPENROUTER_API_KEY` in the VM's credential file; `source scripts/nlp/setup.sh` asks for it.

| Prompt search file | Location |
|---|---|
| Candidate instructions (`<track>_r<R>_c<k>.txt`), `round.json` (parent, candidates, each candidate's focus), the optimiser's input and answer, `result.json` (diagnosis), `metadata.json`, `selected_examples.csv` | `results/<search>/round_<R>/` |
| Round table and progress plot | `results/<search>/rounds.csv`, `search_progress.png` |
| The rounds' Honeyval runs, with `analysis/steps.csv` and `trajectories.csv` | `results/<search>-R<R>/` |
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
