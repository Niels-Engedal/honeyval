# Honeyval study of enticingness and attacker persistence

An autonomous attacker interacted with a simulated Login application. The study asked whether the attacker kept going when a response made its goal seem more attainable, and whether a language model could use those reactions to improve the honeypot's instructions.

**Main finding.** Higher enticingness predicted a lower chance of giving up at the next step. The prompt selected using enticingness and believability feedback averaged 2.91 requests per interaction, compared with 3.08 for the original prompt. The experiment found no clear improvement in either enticingness or interaction length. The separate test of whether feedback helps the optimiser was inconclusive.

## Research questions

- **RQ1.** How is goal-enticingness associated with attacker persistence in fully autonomous honeypot interactions?
- **RQ2.** To what extent can feedback derived from measurements of enticingness and believability improve honeypot prompt optimisation and prolong attacker engagement?

| Hypothesis | Question | Unit of analysis | Main test |
|---|---|---|---|
| H1 · RQ1 | On average, does higher enticingness predict a lower hazard of giving up at the next step? | Attacker step | Discrete-time hazard model with E × centred step and splines for B and step |
| H1b · RQ1 (exploratory) | On average, does higher enticingness predict a higher hazard of declaring success at the next step? | Attacker step | Discrete-time hazard model with E × centred step and splines for E and step |
| H2 · RQ2 | Does the E/B-optimised prompt increase enticingness? | Step within an interaction | Linear regression with categorical step and trajectory-clustered standard errors |
| H3 · RQ2 | Does the E/B-optimised prompt prolong interactions? | Complete interaction | Poisson regression with HC0 robust standard errors |
| H4 · RQ2 | Does E/B feedback help the optimiser write better prompts? | Optimiser call | Upper-tail permutation test |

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

## Statistical analysis

The [paper notebook](../scripts/nlp/analysis/paper_figures.ipynb) produces the five hypothesis results in `table1_hypotheses.csv` and the [assumption checks](#assumption-checks) in `assumption_checks.csv`. The [study notebook](../scripts/nlp/analysis/honeyval_study.ipynb) records earlier analyses. The original plan called interaction length H1 and next-step abandonment H3. **Interaction length remains the primary experimental outcome.**

We tested the five directional hypotheses with one-sided tests at α = .05. For the model contrasts, we report unadjusted one-sided 95% confidence bounds. H1 uses an upper bound because it predicts a decrease. H1b, H2 and H3 use lower bounds because they predict increases. The figures retain two-sided 95% intervals for fitted means, probabilities and the descriptive control comparisons. [Holm's correction](https://stat.ethz.ch/R-manual/R-devel/library/stats/html/p.adjust.html) covers **four tests**, one each for H1, H2, H3 and H4. H1b is exploratory. The diagnostic *p*-values are unadjusted. Only H1 met the corrected significance threshold.

After reviewing the initial results, we switched to one-sided tests, treated the random winner as a control and revised the model specifications. The [original plan](plan_prompt_search.md) specified a two-sided permutation test for H4. We report that result alongside the revised analysis. Holm correction accounts for the four main tests. It does not account for these post hoc decisions.

## H1 · Enticingness and immediate persistence

**Hypothesis.** On average, higher enticingness at the current step is associated with a lower hazard of giving up at the next step.

The [discrete-time hazard model](../scripts/nlp/analysis/hazard_models.py) estimates $p_{i,t+1}$, the probability of abandonment at step *t* + 1 given that interaction *i* is ongoing after step *t* and given its current E, B and prompt condition. An interaction ending in abandonment at step 6 contributes a 1 at step 5 and 0s at earlier eligible steps. Two of 1,792 intermediate steps lacked ratings and were excluded without imputation.

$$
\log[-\log(1-p_{i,t+1})] = \beta_0 + \beta_E E_{it} + \beta_{Et} E_{it}(t-\bar{t}) + f_1(B_{it}) + f_2(t) + \boldsymbol{\gamma}^{\top}\mathbf{X}_i
$$

We fitted a binomial regression with a complementary log-log link and trajectory-clustered standard errors. The functions $f_1$ and $f_2$ adjust for believability and step number. The vector $\mathbf{X}_i$ contains two prompt indicators with `mislead` as the reference, and $\boldsymbol{\gamma}$ contains their coefficients. [Discrete-time hazard models](https://support.sas.com/documentation/cdl/en/statug/66859/HTML/default/statug_logistic_examples20.htm)

**Centring and the hypothesis test.** Both H1 and H1b include an interaction between E and centred step. We calculated $\bar{t}$ separately for each outcome using all eligible observations. Each observed step receives equal weight, so longer interactions contribute more observations. In H1, E enters linearly. At step $t$ its coefficient is $\beta_E + \beta_{Et}(t-\bar{t})$. The centred steps average to zero, making $\beta_E$ the mean E coefficient on the complementary log-log scale. Centring leaves fitted probabilities unchanged.

We used a one-sided Wald test of $H_0\colon \beta_E \geq 0$ against $H_1\colon \beta_E < 0$. We report $\exp(0.1\beta_E)$ and its upper 95% confidence bound. This is the geometric mean of the step-specific hazard ratios for 0.1 points higher E, holding the other predictors fixed. The corresponding change in probability depends on the starting probability.

**Model revision.** We added the interaction to both models after reviewing the time trends. For H1 we also used restricted cubic splines for B and step after reviewing curvature. Each spline adds one curvature term and is linear on the link scale beyond the boundary knots. Following [Harrell's three-knot convention](https://hbiostat.org/rmsc/genreg.html#sec-knots), we used the 10th, 50th and 90th percentiles across eligible observations. The knots were 0.826, 0.900 and 0.938 for B and 2, 4 and 7 for step.

**Result.** Across 1,790 eligible observations from 300 trajectories, the mean step was 4.697. For 0.1 points higher E, the hazard ratio at that mean step was **0.797** (95% upper bound 0.862, both raw and Holm-adjusted *p* < .001). Every attacker eventually gave up. Higher E predicted less immediate abandonment on average, supporting H1. This association alone cannot establish that increasing E would cause longer interactions.

## H1b · Declaring success at the next step (exploratory)

**Hypothesis.** On average, higher enticingness at the current step is associated with a higher hazard of declaring success at the next step.

No attacker declared success in the final evaluation. We therefore analysed the development run's `vulnerable` condition separately. Here $p_{i,t+1}$ is the conditional probability of declaring success at the next step. We used the same complementary log-log link, trajectory-clustered standard errors and E × centred step interaction as in H1. This single condition provides no prompt contrast.

$$
\log[-\log(1-p_{i,t+1})] = \beta_0 + f_E(E_{it}) + \beta_{Et} E_{it}(t-\bar{t}) + \beta_B B_{it} + f_t(t)
$$

**Model revision.** The [curvature checks](#assumption-checks) motivated restricted cubic splines for enticingness ($f_E$) and step ($f_t$). We kept B linear. The 10th, 50th and 90th percentiles were −0.269, −0.040 and 1.330 for E and 2, 3 and 4 for step.

**Hypothesis test.** With a curved E relationship, the association depends on the starting E score as well as the step. At each eligible observation we compared the fitted linear predictors at E + 0.05 and E − 0.05, holding B and step fixed. The comparison includes both the spline and the interaction. We averaged these differences across observations and used a one-sided Wald test of whether that average was positive. Exponentiating the average and its lower 95% confidence bound gives the geometric mean hazard ratio and its lower bound for a 0.1-point difference in E. At the two extreme scores, one comparison endpoint extended 0.05 beyond the observed E range, using the spline's linear tails.

**Result.** Across 276 eligible observations from 100 trajectories, the mean step was 3.043. Higher E was associated with more next-step declarations of success on average (geometric mean HR **1.790**, 95% lower bound 1.558, *z* = 6.91, *p* < .001). H1b remains exploratory and outside the Holm correction. Panels 1E–F combine different settings for illustration and cannot identify an optimal E for a particular defender.

## H2 · Enticingness under the optimised prompt

**Hypothesis.** The E/B winner elicits higher enticingness than standard `mislead`.

`E ~ group + C(step)`

We fitted [ordinary least squares regression](../scripts/nlp/analysis/enticingness_models.py) to the 1,790 scored intermediate steps from 300 trajectories. We treated prompt condition and step number as categorical predictors, with `mislead` and step 2 as the reference levels. This allows each step to have its own baseline enticingness. The E/B winner coefficient estimates a common difference in E from `mislead` at comparable observed steps. Only interactions that continued long enough contribute to later steps.

We clustered standard errors by trajectory to account for repeated observations within each interaction. A one-sided Wald test assessed whether the E/B winner coefficient was greater than zero.

**Result.** The adjusted difference was **+0.006 points** (95% lower bound −0.016, *p* = .324, Holm-adjusted *p* = .649). We found little evidence that the E/B winner increased enticingness.

## H3 · Total interaction length

**Hypothesis.** The E/B winner generates more defender requests per trajectory than standard `mislead`.

`interaction_length ~ group`

We fitted [Poisson regression](../scripts/nlp/analysis/length_models.py) with a log link to the request count for each of the 300 trajectories. Prompt condition was the only predictor, with `mislead` as the reference. Exponentiating the E/B winner coefficient gives the ratio of expected request counts. A ratio above one favours H3.

After reviewing the dispersion diagnostic, we adopted **HC0 robust standard errors** for the lower confidence bound and a one-sided Wald test of whether the rate ratio exceeded one. HC0 allows the conditional variance to differ from the mean and assumes independent trajectories. Only the E/B winner comparison enters the four-test Holm correction for H3.

**Result.** The E/B winner averaged 2.91 requests per trajectory compared with 3.08 for `mislead`. The rate ratio was **0.945** (95% lower bound 0.860, *p* = .840, Holm-adjusted *p* = .840). The point estimate is 5.5% fewer requests, opposite to the predicted increase. The data do not support H3.

## H4 · Value of E/B feedback to the optimiser

**Hypothesis.** An optimiser call given E/B-ranked, annotated examples produces prompts with greater mean undetected interaction length than a call given random, unannotated examples.

The **permutation test** uses one score per call because its four candidates share an underlying diagnosis. Only replicates with complete results for both conditions qualify. All 20 qualified.

1. Average undetected length across each call's 32 trajectories.
2. Subtract the mean of the 20 random-example call scores from the mean of the 20 E/B call scores.
3. Under the null hypothesis that the labels are exchangeable, shuffle them 10,000 times, preserving 20 calls per group. Recalculate the difference after each shuffle.
4. Count signed differences greater than or equal to the observed E/B minus random difference. The one-sided *p*-value is this count plus one, divided by 10,001.

**Result.** The observed advantage was **+0.103 requests** per trajectory. Of 10,000 shuffles, 451 equalled or exceeded this difference (one-sided *p* = .045, Holm-adjusted *p* = .136). Holding the other three main results fixed, the smallest shuffled difference that passed Holm correction was +0.128 requests. The original two-sided test gave *p* = .092. Neither analysis supported H4 after correction. The comparison evaluates example selection and score visibility together.

## Assumption checks

The checks below examine the model choices and the experimental design. A large diagnostic *p*-value cannot establish that an assumption holds. We assume independence between trajectories for H1, H1b, H2 and H3. Clustering in the step-level models allows observations within a trajectory to be correlated.

### H1 and H1b · Functional form

Before excluding unrated observations, we verified that every nonterminal step's outcome matched the next step in the same trajectory. Both models converged using Newton optimisation.

For each outcome, we fitted a diagnostic model with three-knot restricted cubic splines for E, B and step, retaining the centred interaction. Three one-degree-of-freedom Wald tests assessed curvature in each predictor while allowing the other two to curve. For the fourth check we added the interaction of E with the nonlinear part of the step spline to the reported model. This checks whether the E slope changes linearly over time.

| Diagnostic | H1 · Give-up | H1b · Declared success |
|---|---|---|
| Curvature in E | χ²(1) = 0.005, *p* = .945 | χ²(1) = 8.55, *p* = .003 |
| Curvature in B | χ²(1) = 7.03, *p* = .008 | χ²(1) = 1.51, *p* = .219 |
| Curvature in step | χ²(1) = 39.41, *p* < .001 | χ²(1) = 7.77, *p* = .005 |
| Curvature in the E coefficient over time | χ²(1) = 0.37, *p* = .541 | χ²(1) = 1.47, *p* = .226 |

The checks support splines for B and step in H1 and for E and step in H1b. Neither model showed clear evidence that the E slope needed a nonlinear trend over time. Only 15 of 276 H1b observations came after step 4, so conclusions about later steps are uncertain.

### H2 · Step adjustment and consistency of the prompt difference

We used trajectory-clustered Wald F tests to check whether simpler adjustments captured the step pattern and whether the difference between the E/B winner and `mislead` varied over time.

| Check | Result | Interpretation |
|---|---|---|
| Linear versus categorical step | *F*(11, 299) = 53.20, *p* < .001 | A straight line missed variation between steps. |
| Three-knot spline versus categorical step | *F*(10, 299) = 56.33, *p* < .001 | The spline also missed variation. We used categorical step. |
| Prompt × step for steps 2–9 | *F*(7, 199) = 1.48, *p* = .176 | We found no clear departure from a common prompt difference over those steps. |

The first two checks and the main model use all eligible observations. We restricted the interaction check to steps 2–9 because each prompt contributed at least 14 observations per step there. At step 10 the counts fell to five and eight.

### H3 · Are the counts and standard errors appropriate?

We verified one nonnegative integer count per trajectory. Pearson's dispersion statistic divides the sum of squared Pearson residuals by the residual degrees of freedom. Here, 130.75 / 297 = **0.44**, indicating less variation than the Poisson variance formula assumes. This motivated HC0 robust standard errors. Equal mean and variance are unnecessary for HC0 inference.

### H4 · Can we exchange the labels of the optimiser calls?

The primary permutation test assumes that swapping the condition labels across calls would preserve the distribution of scores under the null. We checked the saved design and outcomes. All 20 replicates had both calls, each with four candidates and eight distinct samples per candidate. Five random-condition trajectories and no E/B trajectories were detected. All five scored zero.

The two calls in each replicate shared a seed. The E/B call always ran first, and replicate 9 alone used different API routes for its two calls. These features limit confidence in unrestricted exchangeability. As a design check, we repeated the comparison under all 1,048,576 within-pair label swaps (one-sided *p* = .035, unadjusted). This sensitivity analysis assumes exchangeability within each pair and is outside the Holm family. Both approaches leave any systematic order effect inseparable from a condition difference.

## Scope and measurement quality

**Human validation.** Bison helped select the examples and also measured H2. To check how closely Bison's ratings reflect human judgement, the protocol asks two annotators to independently rate the same 150 blinded steps, 50 each from the historical `mislead` and `vulnerable` conditions and the original V1 `entice` run. The later V2 run contains different evidence for some of the same step IDs.

For E and B separately, the analysis compares the humans with each other and with Bison's most likely categorical score. Exact agreement counts identical ratings. Linearly weighted Cohen's κ adjusts for chance agreement and penalises larger disagreements more heavily. The notebook reports human agreement once both annotators finish. Comparisons with Bison also require full-view v5 choice ratings for all 150 original items. [Validation protocol](../annotation/potato/JUDGE_VALIDATION.md)

The findings apply to this Login task, attacker model and defender configuration. The [original study plan](plan_enticement_prompt_study.md) and [search plan](plan_prompt_search.md) document how the design evolved from a single prompt rewrite to the two searches and replicate experiment.
