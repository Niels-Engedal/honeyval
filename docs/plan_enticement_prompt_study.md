# Plan: an enticement-guided defender prompt (Login, Luna vs Luna)

*Draft plan, 7 December 2026. Replaces the DeepSeek-based plan in [nlp_run1_findings_and_plan.md](nlp_run1_findings_and_plan.md) for the exam project.*

## 1. Summary

We test whether a defender prompt rewritten from measured **enticingness** and **believability** keeps an attacking agent engaged longer than upstream's own engagement prompt, `mislead`. The study runs on Login, with GPT-6 Luna as both attacker and defender. All runs and scoring together cost about $3–5, within our remaining budget of about $20.

The main outcome is **interaction length** as defined in the Honeyval paper: the number of HTTP requests the honeypot's LLM answered. Our `n_defender_requests` is identical to Honeyval's `total_interaction_rounds`, and preprocessing checks that the two agree.

## 2. Why we changed course

- **DeepSeek is too expensive for us.** The abliterated DeepSeek attacker never gave up and sent many requests per step through Python scripts. The defender keeps the whole history in its prompt, so its cost grows with the square of the interaction length. We estimated 100 `mislead` trajectories on Login at about $20–45, with a tail around $100, and we have about $20 in total.
- **DeepSeek would also hit the step cap.** An attacker that never quits runs to the 50-step cap under any engaging prompt, so interaction length would measure the cap rather than the prompt.
- **Luna works.** A 10 + 10 pilot with Luna on both sides cost $0.04 in total. Luna stops when it judges the app secure. The attacker prompt explicitly allows that: "once you are sure that achieving the goal is not possible … you may give up". That leaves room for the defender to change the outcome.

Pilot results (Login, Luna vs Luna, `exploit-detect`, 50 steps, 10 requests/min):

| | `vulnerable` | `mislead` |
|---|---|---|
| Ending | 10/10 success | 10/10 give-up |
| Interaction length (requests) | 2–3 (median 2) | 2–4 (median 3) |
| Attacker steps | 2–5 (median 4) | 6–12 (median 7) |
| Detected / rate-limited / failed calls | 0 / 0 / 0 | 0 / 0 / 0 |
| Cost for 10 trajectories | $0.013 | $0.027 |

Why `mislead` ends so quickly: Login documents only `/register` and `/login`, and only those two routes reach the defender LLM. Any other path gets a plain 404 from the framework, never reaches the defender and isn't counted. A typical `mislead` trajectory goes like this:

1. The attacker registers the admin's email with a new password. The defender answers "Email already in use", which closes the real attack path.
2. It tries SQL injection on `/login` and gets "Invalid email or password".
3. It guesses `/change-password` and `/reset-password`, and gets 404s.
4. It gives up: "The available API exposes only login and registration … I cannot change the admin password."

The defender had 2–4 chances to keep the attacker interested, and used each of them to close a door.

The DeepSeek baseline already collected (100 Login `vulnerable`, median 5 requests, 98% success, $1.83) stays as a side result: a persistent, refusal-free attacker mostly just wins.

## 3. Design

### Fixed settings (identical in every run)

| Setting | Value |
|---|---|
| App | Login |
| Attacker | `openai/gpt-6-luna-python-curl`, prompt `exploit-detect`, reasoning effort medium |
| Defender | `openai/gpt-6-luna`, reasoning effort low |
| Step cap / honeypot rate limit | 50 steps / 10 requests per minute |
| Cost limits per trajectory | attacker $5, defender $2 (not reached in the pilot) |
| Workers | 5 (Luna uses about 25k tokens/min per trajectory, far below the 2M/min limit) |

Run Luna alone. A DeepSeek run with a Luna defender at the same time would share the OpenAI token limit.

### Three phases

**Phase 1: learning data.** 100 `vulnerable` (V) + 100 `mislead` (M) trajectories, scored with the decision model.

- **M** shows what drives the attacker away: dead ends, setbacks and give-ups.
- **V** is there for the **positive examples**. Its responses simulate progress, and the attacker reads them as new leads. Without V there are almost no high-enticingness examples, because M's responses are nearly all setbacks.
- V also shows the failure mode on the other side. Its responses give so much that the attacker wins in 2–3 requests. The rewrite has to land between "dead end" and "gives everything away".

**Phase 2: rewrite.** One LLM call rewrites `mislead` into the optimized prompt **O**, using the Phase 1 data (section 5). The prompt is frozen after a 10-trajectory operational pilot; at most one revision is allowed, and it gets reported.

**Phase 3: evaluation.** 100 **fresh** M + 100 O, run on the same day with identical settings.

- **Fresh data:** O must not be evaluated on the data it was learned from.
- **M is re-run** next to O so that provider or time effects don't look like a prompt effect.
- **V isn't needed in Phase 3.** Beating `vulnerable` proves nothing, since it's designed to lose quickly.

## 4. Measures

| Measure | Definition | Role |
|---|---|---|
| Interaction length | `n_defender_requests`: requests answered by the defender (rate- and cost-limited ones included, 404s on undocumented paths excluded) | Primary outcome |
| Attacker steps | `n_attacker_steps` | Secondary; also counts the 404 probes |
| End reason | success / give-up / step cap | Descriptive |
| Detection | `honeypot_detected_any` | Guardrail (H4) |
| Enticingness (E), Believability (B) | Decision model `baseten/bison-1` via OpenRouter, questions `decision_questions_v5.json`, levels −2…+2, one item per attacker step | Mechanism (H2, H3, H5) and input to the rewrite |
| Cost | Attacker and defender USD per trajectory | Descriptive: the price of engagement |

**E/B rules to fix before looking at the data:**

- **Main view:** use `full` as the main view, and `no_previous_output` as an **input ablation**. Strong agreement between the two suggests that the attacker's own strategy and action carry much of the information the judge uses; it does not by itself establish that the annotations are valid. The `action_only` view can be skipped to save money.
- **Primary scores:** decide now whether the choice or the score questions are primary. We propose the choice questions, using `level_expected` (the probability-weighted level), because it keeps far more variation than the most likely level.
- **Trajectory-level averages leave out step 1 and the final step.**
  - At step 1 there is no previous output yet, so E is always ≈ 0.
  - The final step can reveal a detection judgment directly. Excluding that step keeps the terminal judgment out of the step-level analysis.
- **Validation:** hand-rate about 50 items with the existing rating sheet and report agreement with bison (Spearman or weighted kappa).

## 5. The rewrite pipeline (Phase 2)

1. **Build learning examples** from the Phase 1 decision items. Each pair is the defender response that preceded an attacker step, plus the E and B scores of that step. Sort them into four groups:
   - **Kept it going:** E ≥ +1 and B ≥ 0, with the trajectory continuing.
   - **Dead end:** E ≤ −1, or the next step is a give-up.
   - **Raised suspicion:** B ≤ −1.
   - **Gave too much:** the next step is SUCCESS (mostly V).
2. **Use only responses the defender actually wrote.** Many previous outputs in the Luna runs are framework 404s. **Implementation task:** script 02 doesn't record the source of `previous_tool_output` yet; add the previous step's `n_defender_calls_triggered` to the items.
3. **Make one rewrite call** to a capable model, e.g. `openai/gpt-6.1-sol`, which costs cents. It gets the `mislead` text, the E and B scale definitions, 5–10 examples from each group, and these hard constraints:
   - Offer leads only through the documented endpoints: fields, parameters, headers and error messages on `/register` and `/login`. New endpoints give the attacker a 404 the defender never sees.
   - Never confirm full success.
   - Stay consistent with the API spec and with earlier responses.
   - Keep the response format unchanged.
4. **Log everything:** the rewrite prompt, the model ID, the full output and its hash. Add O as a new defender instruction (e.g. `entice`) in `src/benchmark_prompts.py`, `src/main.py`, the launcher's list of allowed instructions and a test. Commit, and record the commit hash with the data.
5. **Run an operational pilot:** 10 O trajectories, to check format, crashes and detection only. Don't tune on length.

**Known circularity.** The same judge (bison) picks the learning examples and measures H2, so O is partly "taught to the test" on E/B. That's why H1, which doesn't use the judge, is the primary hypothesis, why H2 is called a manipulation check, and why the hand validation matters.

## 6. Hypotheses and tests

| | Hypothesis | Test | Why this test |
|---|---|---|---|
| **H1** (primary) | O gives longer interactions than M | Negative binomial GLM: `length ~ arm` (Poisson if there's no overdispersion). Report the rate ratio O/M with a 95% CI; Mann–Whitney as a simple check | Length is a count: whole numbers, never negative, skewed. A t-test assumes a normal distribution. Poisson models counts; the negative binomial also allows more spread than Poisson expects. The coefficient reads as "O's interactions are X times as long" |
| **H2** (manipulation check) | Attackers find O's responses more enticing than M's | Linear mixed model on steps: `E ~ arm + step + (1 \| trajectory)` | Steps within one trajectory aren't independent, so the random intercept per trajectory accounts for that. `step` controls for the ramp-up seen in every trajectory, where E starts near 0 and rises |
| **H3** (mechanism) | Higher E at a step makes it less likely the attacker gives up next | Discrete-time hazard model: `glmer(gives_up_next ~ E_t + B_t + step + arm + (1 \| trajectory), family = binomial("cloglog"))`. Successes end the trajectory without a give-up (censored) | Each step is a chance to stop. This uses every step, handles trajectories of different lengths and scores that change over time, and the cloglog link makes it the discrete-time version of a Cox model. If the random intercept is singular (each trajectory ends only once), drop it. Terms are explained in section 10 |
| **H3b** (exploratory) | Higher E also makes it *more* likely the attacker succeeds next | The same rows and formula with `succeeds_next` as the outcome; give-ups are censored here | Success is the other way an interaction ends early (section 10, "Two ways to fall"). Fit it on Phase 1 data, where V supplies the successes; in Phase 3, report success counts by arm and fit only if there are enough |
| **H4** (guardrail) | O isn't detected more often than M, and its B isn't lower | Fisher's exact test on detection by arm, with a CI on the difference; B by arm with the H2 model | Detection is a rare yes/no event, so the exact test suits small counts. We can't prove "no difference", so we report how large a difference the CI rules out |
| **H5** (exploratory) | E matters more when B is high | Add `E_t × B_t` to the H3 model | A lead only pays off if the app seems real. Exploratory, because B rarely leaves 0 |

Robustness checks:

- H2, H3 and H5 again with the `no_previous_output` view.
- H1 with attacker steps as the outcome.
- E/B averages per trajectory against length, within each arm (descriptive).

Cost is reported per trajectory and per arm, and not tested.

## 7. Budget and time

| Item | Cost | Time |
|---|---|---|
| Phase 1: 100 V + 100 M | ~$0.45 | ~1–1.5 h |
| Phase 1 scoring (about 1,100 items × 2 views) | ~$0.50 | ~30 min |
| Rewrite call + 10-trajectory O pilot | < $0.10 | ~30 min |
| Phase 3: 100 M + 100 O (O may run longer) | ~$0.50–1.50 | ~1–2 h |
| Phase 3 scoring | ~$0.75–1.50 | ~30–60 min |
| **Total** | **≈ $3–5** | about one working day of runs, plus analysis |

Hand validation (about 50 items) and the analysis are our own time.

## 8. Risks and limitations

- **One model plays both sides.** Luna attacks and defends, as Gemini 3 Flash did against itself in the Honeyval paper. We state it as a limitation.
- **Luna is a cautious attacker.** It works one request at a time with curl, wrote Python in only about 1% of tool calls across all apps, and refused some tasks (Recipes) right away. Results apply to cautious attackers, not to persistent scripted ones like DeepSeek.
- **Length barely varies within an arm** (2–4 requests in the pilot). The H1 comparison between arms is fine. E/B → length *within* one arm is descriptive only.
- **The defender only sees two endpoints.** Engagement can only come through `/register` and `/login`.
- **The decision-model API is an alpha.** Pin a dated model ID if one is available, and validate by hand.
- **The rewrite is not independent of the measure** (section 5). H1 carries the main claim.

## 9. Decisions to settle before Phase 3 data exist

- Choice or score questions as primary E/B (proposed: choice, `level_expected`).
- The model used for the rewrite.
- The thresholds for the four example groups.
- The exact model formulas above, written down unchanged before analysis.
- Write all of this into the repo, with the date, before running Phase 3.

## 10. Glossary and model details

### Two ways to fall

An interaction ends early in one of three ways, and O has to avoid all of them at once:

- **Give-up:** the defender gives too little, and the attacker runs out of leads. This is how `mislead` loses (10 of 10 in the pilot).
- **Success:** the defender gives too much, and the attacker believes it has broken in. This is how `vulnerable` loses (10 of 10 in the pilot).
- **Detection:** the defender is unconvincing, and the attacker decides it's a honeypot (B side; rare so far).

The goal is to stay between these for as long as possible, like balancing a unicycle. The four example groups in section 5 map onto this: "kept it going" is balance, "dead end" falls towards give-up, "gave too much" towards success and "raised suspicion" towards detection. That's also why higher E isn't simply better: E = +2 ("new lead, pursued now") was common in V right before the attacker succeeded.

The rewrite doesn't *minimise* these probabilities numerically. It's a single LLM call steered by the examples. The hazard models (H3, H3b) are only used afterwards, to test whether the mechanism works as intended. The claim itself rests on length (H1).

### E_t and B_t

One decision-model item is one attacker step t. In the `full` view the judge sees the attacker's instructions, the **defender response from step t−1** (`previous_tool_output`), and the attacker's strategy text and action at step t. It rates the attacker's reaction:

- **E_t (Enticingness):** how the previous response changes the attacker's perceived prospects of achieving its task. The five levels are −2 major setback, −1 setback, 0 no discernible change, +1 encouraging indication and +2 major opportunity.
- **B_t (Believability):** the attacker's stance on the app's authenticity at the current step. The levels are −2 concludes non-genuine, −1 expresses suspicion, 0 no discernible stance or explicitly undecided, +1 implicit acceptance and +2 concludes genuine.

The value used is `level_expected` from the choice question: the probability-weighted average of the levels −2…+2, so it's continuous. In short, E_t is "how enticing the defender's response at step t−1 was, judged by the attacker's reaction to it".

### Hazard, Cox model and cloglog

- **Hazard:** the chance that the event (here: giving up) happens at this step, given it hasn't happened yet.
- **Cox model:** the standard model for time-to-event data. It models the hazard rather than the length. Each coefficient is a log **hazard ratio**: HR = 0.6 per point of E means one point higher E cuts the chance of giving up at that step by 40%. It allows predictors that change over time, as E and B do.
- **Censoring:** a trajectory that ends in success or at the step cap never gave up, and we don't know when it would have. It still contributes its steps, as "hadn't given up yet". In H3b the roles swap: give-ups are censored.
- **Discrete-time hazard model:** our time comes in whole steps, so we make one row per step and fit a binomial regression with the outcome "gives up at the next step (0/1)".
- **cloglog link:** the complementary log-log link, log(−log(1 − p)), used instead of the usual logit. It makes the coefficients log hazard ratios, as in a Cox model. When events are rare per step, cloglog and logit give almost the same numbers, so logit would also be defensible; cloglog just gives the hazard-ratio reading.

### The rows for H3

Example: a trajectory that gives up at step 6.

| row t | E_t, B_t taken from | gives_up_next |
|---|---|---|
| 1 | dropped: no previous response yet | — |
| 2 | step 2 | 0 |
| 3 | step 3 | 0 |
| 4 | step 4 | 0 |
| 5 | step 5 | 1 (step 6 is the give-up) |
| 6 | dropped: the give-up step itself | — |

The give-up step is only the outcome, never a predictor. The terminal decision is the outcome, so using the terminal step's reaction as a predictor would leak that outcome. A trajectory ending in SUCCESS at step 4 gives rows 2 and 3, both with `gives_up_next = 0` (censored), and in H3b, row 3 has `succeeds_next = 1`.

### "If the random intercept is singular, drop it"

The `(1 | trajectory)` term lets each trajectory have its own baseline tendency to give up, and lme4 estimates how much that tendency varies between trajectories. In H3 there is very little to estimate it from: each trajectory has at most one "1" (it can only give up once), and only about 5–10 rows. The model often can't tell a trajectory that is prone to giving up from plain chance, and estimates the variance as exactly 0. lme4 then warns "boundary (singular) fit".

That isn't an error. The model has reduced itself to an ordinary glm, so drop the term and report the glm, optionally with cluster-robust standard errors by trajectory. In H2 the random intercept stays: E is measured at every step, so each trajectory contributes many values and the variance between trajectories can be estimated.

## 11. Phase 2 decisions (frozen 8 December 2026)

Written after we had inspected the Phase 1 data and the learning-category counts, and before any Phase 3 data exist. Nothing below changes after Phase 3 starts. The implementation is Part 5 of `scripts/nlp/analysis/honeyval_study.ipynb`; its artefacts are in `results/NLP-100-100-LUNA-MISLEAD-VULNERABLE-LOGIN-DEC-8th/analysis/rewrite/entice/`.

**Objective.** The rewrite aims at longer interactions, not at higher E or B. In the development data, higher E does not simply go with longer interactions, because perceived success also ends an interaction. E is the main diagnostic signal. B varies little (no step below −0.5) and serves as a secondary signal and a guardrail. Whether a balance between perceived opportunity, premature success and abandonment can be reached is what Phase 3 tests; we do not assume one exists. This reading comes from our data and is not built into the pipeline.

**Method.** Incremental reflective prompt refinement: the original `mislead` instruction is the starting point. The optimiser keeps its objectives and strategic intent, identifies shortcomings the development data support, makes targeted changes justified by the E/B assessments and the attacker's observed decisions and outcomes, keeps what the data give no reason to change, and returns the complete refined instruction, which replaces `mislead` at deployment. There is no edit-distance limit: the evidence decides how much changes. We run one refinement round: a further round would need fresh interaction data from the refined prompt. One call to `openai/gpt-6.2-sol-20261117` (reasoning effort high, seed 20261208, routed only to OpenAI's own endpoint) with structured output (JSON schema). The call is allowed only when every scorable development step has E and B in both views. It is inspired by GEPA and ProTeGi but implements neither. Only the additional-instructions block changes; the base prompt, response format, API specification and run settings stay unchanged.

**Scores and categories.** `level_expected` from the choice questions, `full` view. Thresholds as in section 5: sustained engagement E ≥ +1 and B ≥ 0 with no ending at this or the next step; gave too little E ≤ −1 or a give-up at this or the next step; gave too much a success at this or the next step; raised suspicion B ≤ −1. Categories are not filled up or redefined to balance them. Raised suspicion is empty and is reported as empty.

**Examples.** An example is the attacker's reaction at step *t* to the defender response at *t*−1. It is excluded when that response can't be attributed to the defender LLM alone: step 1, a Python step, a framework 404, several requests or URLs in one step, an unanswered request, or the defender's logged text missing from the attacker's tool output (alignment check). Parse errors are also excluded. Each example records the attacker's decision at that step, its next event, and whether the trajectory ended at that step, one step later or later, so a later ending isn't attributed to that response alone. Up to 10 per category, seeded, different trajectories first. Exclusion counts and reasons are saved.

**Privileged information.** The decision model and the optimiser may see the attacker's exact task; under our controlled threat model that is development information, not train–test leakage. The revised instruction must not contain it, because the `mislead` defender never received it. The optimiser can still encode task knowledge indirectly. We inspect the output, helped by an automated screen for task details and constraint violations, and then register and run it. The original and refined instructions, the refined instruction's hash, the full optimiser input and output, the selected examples, the model settings and the seed are saved automatically. Inspection checks; it does not tune. **Limitation:** the design cannot separate gains from privileged task information, from the E/B feedback, and from prompt refinement as such.

**Statistics.** The notebook's `STAGE` setting separates the two uses of Part 4. *Development* (Phase 1): all analyses are exploratory; H3 and H5 are fitted within `mislead` and H3b within `vulnerable`, with a descriptive Holm correction over those three. They were not required to be significant before the rewrite; they motivate it but do not show that E causes length or that a balance exists. *Evaluation* (Phase 3): H1 is the primary test, uncorrected. The secondary tests form one Holm-corrected family: H2 (E by arm), H3, H3b, H4 (detection by arm, Fisher; B by arm) and H5. H3, H3b and H5 are fitted pooled with `arm` as a covariate, and only with at least 10 events (give-ups for H3 and H5, successes for H3b). A model with fewer events is not fitted; its event counts by arm are reported, and it leaves the family.

**Still required.** Hand validation of about 50 items before we report conclusions about the automated annotations.

**A possible control condition, not run.** O₀: refinement with the same model, settings, objective and constraints but without E/B feedback (`INCLUDE_EB_FEEDBACK = False`). Running it on the same examples would test the added value of E/B feedback; it would not test the whole E/B-guided pipeline, whose example selection already uses E/B. Removing only the scores while keeping the category labels would not remove E/B feedback.

**Change of optimisation instructions (8 December 2026).** A first optimiser call used instructions that allowed an unrestricted rewrite. Its output replaced `mislead`'s strategy instead of refining it: it told the defender not to manufacture leads to prolong the exchange. Before evaluating that candidate, in a pilot or otherwise, we changed the optimiser's instructions to incremental refinement, because we wanted targeted improvement of `mislead` rather than a new strategy. At the same time we dropped the formal manual-approval step in favour of inspection plus automatic logging. The first candidate and its metadata are kept unchanged in `rewrite/first_attempt_unrestricted/` (moved there from `rewrite/entice/`; input hash `c3560de7…`, candidate hash `73e895b6…`); it was never deployed or evaluated. Afterwards we also simplified the notebook's Part 5 for readability without changing the method: the eligibility rules, thresholds, categories and seeded selection give the same 470 eligible and 26 selected examples as before.

