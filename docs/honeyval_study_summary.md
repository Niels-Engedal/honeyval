# Honeyval study of enticingness and attacker persistence

An autonomous attacker interacted with a simulated Login application. The study asked whether the attacker kept going when a response made its goal seem more attainable, and whether a language model could use those reactions to improve the honeypot's instructions.

**Main finding.** Higher enticingness predicted a lower chance of giving up at the next step. The prompt selected using enticingness and believability feedback averaged 2.91 requests per interaction, compared with 3.08 for the original prompt. The experiment found no clear improvement in either enticingness or interaction length. The separate test of whether feedback helps the optimiser was inconclusive.

## Research questions

- **RQ1.** How is goal-enticingness associated with attacker persistence in fully autonomous honeypot interactions?
- **RQ2.** To what extent can feedback derived from measurements of enticingness and believability improve honeypot prompt optimisation and prolong attacker engagement?

| Hypothesis | Question | Unit of analysis | Main test |
|---|---|---|---|
| H1 · RQ1 | Does higher enticingness predict fewer give-ups at the next step? | Attacker step | Discrete-time hazard model |
| H2 · RQ2 | Does the E/B-optimised prompt increase enticingness? | Step within an interaction | Linear mixed-effects model |
| H3 · RQ2 | Does the E/B-optimised prompt prolong interactions? | Complete interaction | Poisson or negative binomial regression |
| H4 · RQ2 | Does E/B feedback help the optimiser write better prompts? | Optimiser call | Two-sided permutation test |

## Design and measurements

GPT-6 Luna played both the attacker and the defender. The defender simulated the application. The attacker could continue, declare success, give up or report that it had detected a honeypot. A **trajectory** is one complete interaction. An attacker **step** is one action within it.

- **Interaction length** counts HTTP requests that reached the defender, including rate-limited requests. One action can generate zero or several requests. An attempt that ends at a framework-generated 404 adds a step but contributes zero requests.
- **Enticingness (E)** measures how the previous tool output appears to change the attacker's perceived chances of achieving its goal. The scale runs from a major setback (−2) through no discernible change (0) to a major opportunity (+2).
- **Believability (B)** measures the attacker's apparent view of the application's authenticity. The scale runs from concluding that the application is simulated (−2) through no discernible stance (0) to concluding that it is genuine (+2).
- **Undetected interaction length** assigns zero to a trajectory with a honeypot report. All other trajectories retain their full request counts. The search and H4 use this measure. H3 uses ordinary interaction length.

The automated judge, Bison, sees the task, previous tool output, current strategy and action. The models use the probability-weighted mean of the five levels for each rating. Step 1 has no preceding response. The final step reveals how the interaction ends. The main step analyses therefore use intermediate steps with both ratings available. [Rating rubric](../scripts/nlp/analysis/decision_questions_v5.json) · [Data processing](../scripts/nlp/analysis/study_data.py)

### Two experiments

**Final evaluation, H1–H3.** Two searches started from the standard defender prompt, `mislead`. One used examples selected by E/B scores and showed the scores to the optimiser. The control used randomly selected examples without scores. Each search generated eight candidates per round for three rounds. The two best instructions advanced based on mean undetected length.

The winner of each search and a fresh `mislead` baseline then ran together in `NLP-LUNA-SEARCH-FINAL`. This kept the development trajectories used to generate prompts out of the final comparisons. [Search design](plan_prompt_search.md)

| Final condition | Prompt | Trajectories | Scored intermediate steps | Mean requests |
|---|---|---:|---:|---:|
| Standard | `mislead` | 100 | 593 | 3.08 |
| E/B winner | `eb_r2_c7` | 100 | 604 | 2.91 |
| Random-example winner | `no_eb_r2_c3` | 100 | 593 | 2.87 |

**Replicate experiment, H4.** A single winner can benefit from chance during selection. The separate experiment repeated one round of editing `mislead` 20 times per condition. Each of the 40 optimiser calls produced four candidates, each evaluated over eight trajectories. The 1,280 candidate trajectories came from `NLP-LUNA-REPLICATES-RUN`. Another 40 `mislead` trajectories provided a descriptive reference. [Pre-specified test, section 9](plan_prompt_search.md)

## How to read the results

The [paper notebook](../scripts/nlp/analysis/paper_figures.ipynb) contains the main tests, model checks and sensitivity analyses. The [study notebook](../scripts/nlp/analysis/honeyval_study.ipynb) records the earlier analyses. The original plan calls interaction length H1 and next-step abandonment H3. **Interaction length remains the primary experimental outcome.**

Each *p*-value measures how often the test would produce a result at least this extreme if the null hypothesis and model assumptions held. The values below are two-sided and unadjusted. The 95% confidence intervals (CIs) show the precision of the estimates. A difference of zero or a ratio of one represents no effect. Intervals spanning that value leave both directions possible.

The paper applies **Holm's correction to four tests**, one per main hypothesis. H1 tests the association between E and giving up next. H2 and H3 compare the E/B winner with `mislead` on E and interaction length, respectively. H4 uses the primary permutation test across all 40 optimiser calls.

After reviewing the initial results, we revised the correction to treat the two random-winner comparisons against `mislead` as controls. Table 1 shows raw *p*-values for those controls and the exploratory and supplementary tests. Holm compares the four main *p*-values in ascending order with .05/4, .05/3, .05/2 and .05, stopping at the first failed comparison. Only H1 passes. [Holm procedure](https://stat.ethz.ch/R-manual/R-devel/library/stats/html/p.adjust.html)

## H1 · Enticingness and immediate persistence

**Hypothesis.** Higher enticingness at the current step is associated with a lower probability of giving up at the next step.

`gives_up_next ~ E + B + step + group`

The **discrete-time hazard model** asks, among interactions still underway at step *t*, how likely is the attacker to give up at *t* + 1? If the attacker gives up at step 6, step 5 contributes a 1 and earlier eligible steps contribute 0s. The model adjusts for believability, step number and prompt condition. It clusters standard errors by trajectory because steps from the same interaction can be correlated.

The model uses a complementary log-log link. Exponentiating the E coefficient gives a hazard ratio. Values below one favour H1. The corresponding change in probability depends on the starting probability. [Discrete-time hazard models](https://support.sas.com/documentation/cdl/en/statug/66859/HTML/default/statug_logistic_examples20.htm)

**Result.** Across 1,790 steps from 300 trajectories, a one-point increase in E corresponded to a hazard ratio of **0.140** (95% CI 0.072 to 0.269, *p* < .001). This supports H1. Every attacker eventually gave up. The finding concerns when it stopped. Because E reflects the attacker's own reaction, the association alone cannot establish that increasing E would cause longer interactions.

## H2 · Enticingness under the optimised prompt

**Hypothesis.** The E/B winner elicits higher enticingness than standard `mislead`.

`E ~ group + step + (1 | trajectory)`

The **linear mixed-effects model** compares mean E at the same step number. The random intercept lets each trajectory have its own baseline E, accounting for repeated observations within it. The coefficient for the E/B winner is the adjusted difference in score points relative to `mislead`. A positive difference favours H2.

**Result.** The adjusted difference was **+0.011 points** (95% CI −0.021 to +0.043, *p* = .509). The estimate gives little evidence that optimisation changed E. The estimated variance between trajectory intercepts was near zero, and the fit produced a boundary warning.

## H3 · Total interaction length

**Hypothesis.** The E/B winner generates more defender requests per trajectory than standard `mislead`.

`interaction_length ~ group`

**Poisson regression** models the expected request count for each condition. Dividing the winner's expected count by the baseline count gives the rate ratio. A ratio above one favours H3. The study checks whether counts vary more than the Poisson model expects by dividing Pearson's chi-squared statistic by the residual degrees of freedom. Its rule switches to **negative binomial regression**, which allows additional variation, above 1.5.

**Result.** Dispersion was 0.44, so the analysis retained Poisson regression. The rate ratio was **2.91 / 3.08 = 0.945** (95% CI 0.805 to 1.109, *p* = .487). The point estimate is 5.5% fewer requests. The interval also allows a modest increase. The data do not support H3.

## Model checks for H1–H3

We added these checks after reviewing the main results. They use the same observations as the original fits. We report unadjusted diagnostic *p*-values separately from the four main tests. The checks found departures from the models' assumptions, but the conclusions for H1–H3 held up.

**H1 · Functional form.** We allowed E, B and step number to have curved relationships with the hazard on the complementary log-log scale. Each restricted cubic spline used knots at the predictor's 10th, 50th and 90th percentiles. A trajectory-clustered Wald test found evidence of curvature overall (χ²(3) = 46.90, *p* < .001). The clearest departure involved step number (*p* < .001). There was some evidence for B (*p* = .012) and little for E (*p* = .957). An additional E × step interaction gave *p* = .058, leaving uncertainty about whether the association changes over time.

For a like-for-like comparison, we increased E from its 25th percentile (−0.785) to its 75th (−0.198), holding the other predictors fixed. The estimated hazard ratio was **0.315** (95% CI 0.214 to 0.463) in the original model and **0.388** (0.259 to 0.582) with splines. Both estimates associate higher E with less next-step abandonment. The one-point estimate above assumes a constant slope.

**H2 · Residuals.** We compared observed E with fitted E including each trajectory's random intercept. The normal Q–Q plot showed a shorter lower tail than expected, and residuals were right-skewed (skewness 0.41). Residual standard deviations were similar across prompts (0.277 to 0.287). The residuals-versus-fitted plot showed a systematic pattern by step. Mean residuals fell from +0.121 at step 3 to −0.198 at step 4, indicating that the linear step term missed part of the trend. Very late steps were sparse.

As a sensitivity check, we fitted linear regression with a separate mean for each step and trajectory-clustered standard errors. The adjusted E/B winner difference from `mislead` remained small at **+0.006 points** (95% CI −0.020 to +0.032, *p* = .649).

**H3 · Robust standard errors.** The dispersion of 0.44 indicated less variation than the Poisson model assumed. We refitted the same model with HC0 sandwich standard errors, using one observation per trajectory. The standard error of the log rate ratio fell from 0.082 to 0.057. The E/B winner's rate ratio remained **0.945** (robust 95% CI 0.845 to 1.057, *p* = .321). The interval still included one.

## H4 · Value of E/B feedback to the optimiser

**Hypothesis.** An optimiser call given E/B-ranked, annotated examples produces prompts with greater mean undetected interaction length than a call given random, unannotated examples.

The **permutation test** uses one score per call because its four candidates share an underlying diagnosis. Only replicates with complete results for both conditions qualify. All 20 qualified.

1. Average undetected length across each call's 32 trajectories.
2. Subtract the mean of the 20 random-example call scores from the mean of the 20 E/B call scores.
3. Under the null hypothesis that the labels are exchangeable, shuffle them 10,000 times, preserving 20 calls per group. Recalculate the difference after each shuffle.
4. Count differences at least as large in absolute value as the observed difference. The two-sided *p*-value is this count plus one, divided by 10,001.

**Result.** The estimated advantage was **+0.10 requests** per trajectory (*p* = .092). The pre-specified test was inconclusive. The comparison evaluates example selection and score visibility together.

The optimiser switched from OpenRouter to OpenAI's direct API during data collection. Restricting the test to replicates 10–20, where both conditions used the direct API, gave +0.15 requests (*p* = .038). This sensitivity result depends on the subset. The primary conclusion uses all 40 calls.

The **secondary linear mixed-effects model** fits all 1,280 trajectories with random intercepts for optimiser calls and candidates nested within calls. The estimated E/B advantage was **+0.103 requests** (95% CI −0.022 to +0.228, *p* = .106). The estimated candidate variance was 0.01036. The additional variance shared by candidates from the same call was effectively zero (1.98 × 10⁻¹⁰), which triggered a boundary warning. Powell and Nelder–Mead both converged to the same result at the reported precision.

## Secondary guardrails

Both checks compare the E/B winner with the fresh standard baseline. The original study plan grouped them under H4. Their purpose is to detect possible costs of optimisation. Establishing preservation would require a justified margin for the largest acceptable loss.

| Question | Test and interpretation | Final evaluation |
|---|---|---|
| Did detection increase? | Fisher's exact test compares the detected and undetected counts in a two-by-two table. A Newcombe CI expresses uncertainty in the difference between detection rates. | 0/100 in each condition, *p* = 1.00. The 95% CI spans −3.7 to +3.7 percentage points. |
| Did believability decline? | Fit the H2 model with B as the outcome. A negative adjusted difference indicates lower perceived authenticity. | +0.001 points (95% CI −0.007 to +0.010, *p* = .771). B varied little and the fit produced a boundary warning. |

## Measurement quality and supplementary analyses

**Human validation.** Bison helped select the examples and also measured H2. To check how closely Bison's ratings reflect human judgement, the protocol asks two annotators to independently rate the same 150 blinded steps, 50 each from the historical `mislead`, `vulnerable` and `entice` conditions.

For E and B separately, the analysis compares the humans with each other and with Bison's most likely categorical score. Exact agreement counts identical ratings. Linearly weighted Cohen's κ adjusts for chance agreement and penalises larger disagreements more heavily. The saved notebook shows agreement pending. [Validation protocol](../annotation/potato/JUDGE_VALIDATION.md)

- **Overall enticingness.** Spearman's rank correlation tests whether trajectories with higher mean E tend to be longer within each condition. The saved correlations were −.01 for `mislead`, −.34 for the E/B winner and −.10 for the random winner. Longer trajectories contribute more late steps, where E tends to be lower. An exploratory count regression of length on mean E and group shares this limitation.
- **Believability as a moderator.** The original H5 adds an E × B interaction to H1. It asks whether the relationship between E and giving up changes with B. The interaction was imprecise (*p* = .495). This addresses a different question from whether the prompt lowered B.
- **Response alignment.** A proposed sensitivity analysis repeats the score-based tests using reactions to verified defender replies. The eligibility rules check that the logged reply appears in the attacker's output after normalising whitespace. A tool error can hide a reply even when the request reached the defender. Such requests still count towards H3. Report the retained steps and trajectories for each condition. [Eligibility rules](../scripts/nlp/analysis/prompt_search.py)
- **Judge input.** Hiding the previous tool output from Bison tests how much the result depends on seeing that response. The H1 hazard ratio remained below one (0.291, *p* < .001). The H2 difference was +0.004 points (*p* = .743).
- **Random-example control.** The random winner differed from `mislead` by +0.009 E points (*p* = .602). Its interaction-length ratio was 0.932 (*p* = .389). These comparisons describe a selected prompt. H4 evaluates the process that generates prompts.

The findings apply to this Login task, attacker model and defender configuration. The [original study plan](plan_enticement_prompt_study.md) and [search plan](plan_prompt_search.md) document how the design evolved from a single prompt rewrite to the two searches and replicate experiment.
