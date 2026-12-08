# Analysis

Everything that happens after a run has finished lives in one notebook, [honeyval_study.ipynb](honeyval_study.ipynb). The study design is in [docs/plan_enticement_prompt_study.md](../../../docs/plan_enticement_prompt_study.md).

## The flow

```
scripts/nlp/experiment.sh                 run the experiment (on UCloud)
        │
        ▼
results/<RUN>/<config>/<app>/<sample>/    raw Honeyval logs, one folder per trajectory
        │
        ▼  honeyval_study.ipynb
        │   Part 1  load the logs            → trajectories.csv, steps.csv
        │   Part 2  check and describe
        │   Part 3  score steps (paid, off by default) → decision_model_…/responses.jsonl, scores.csv
        │   Part 4  hypothesis tests H1–H5
        ▼
results/<RUN>/analysis/                   everything the notebook writes
```

## How to use it

1. Copy the run folder into `results/` (e.g. `results/NLP-luna-vs-luna-mislead-dec-7th`).
2. Open the notebook with the `honeyval` environment and set `RUN` in the Settings cell.
3. Run all cells. Parts 1, 2 and 4 are free. Part 3 sends nothing until you set `SCORE_STEPS = True`; it then spends at most `MAX_COST_USD` and saves every answer, so rerunning never pays twice. It needs `OPENROUTER_API_KEY` in your shell or in the repository's `.env`.

The notebook needs `pandas`, `matplotlib`, `scipy`, `statsmodels` and `requests` (all in `env.yaml`).

## Output tables

**`trajectories.csv`**: one row per trajectory.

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

**`steps.csv`**: one row per attacker step.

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
| `E`, `B` | enticingness and believability (expected level, −2…+2), after Part 3 |
| `E_no_prev`, `B_no_prev` | the same without the previous response, for the leakage check |

## Files here

- `honeyval_study.ipynb`: the analysis.
- `decision_questions_v1.json`: the questions sent to the decision model. Don't edit it once scoring has started; make a `v2` instead, so answers to different questions are never mixed.
