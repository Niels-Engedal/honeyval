# Analysis

Everything that happens after a run has finished lives in one notebook, [honeyval_study.ipynb](honeyval_study.ipynb). The study design is in [docs/plan_enticement_prompt_study.md](../../../docs/plan_enticement_prompt_study.md).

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
        └─  Part 6  score entice, compare arms and validate ratings on 150 blinded steps
```

## How to use it

1. Open the notebook in the `honeyval` environment. Set `RUN` to the development folder under `results/`.
2. Set `SCORE_STEPS = True` and run through Part 3. Check that every scorable step has E and B in both views. Switch scoring off before continuing.
3. Once the new run is ready, set `ENTICE_RUN` to its folder and `SCORE_ENTICE = True`. Rerun Settings and Part 6 in the same session, or run the notebook from the top.

Paid scoring needs `OPENROUTER_API_KEY` in your shell or the repository's `.env`. Each pass skips cached answers and checks `MAX_COST_USD` after each batch. Leave both switches off to read saved scores.

The notebook needs `pandas`, `matplotlib`, `scipy`, `statsmodels` and `requests` (all in `env.yaml`).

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
| `event` | `TOOL`, `SUCCESS`, `GIVEUP` or `PARSING ERROR` |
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
