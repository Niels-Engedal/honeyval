# Proposal: from one rewrite to a prompt search (ProTeGi/GEPA-style)

*Draft, 13 December 2026, for discussion between Niels and Mikkel. Branch `prompt-search`.*

## 1. Where we are

Two rewritten defender prompts have now been run against `mislead` (Login, Luna vs Luna, 100 trajectories per arm):

| Arm | Mean interaction length | Median | 5+ requests | All give up? |
|---|---|---|---|---|
| `mislead`, development (8 Dec) | 2.83 | 3 | 8% | yes |
| `mislead`, fresh (8 Dec) | 3.05 | 3 | 12% | yes |
| `entice` v1 (8 Dec) | 2.85 | 3 | 6% | yes |
| `entice` v2, v5 scale (13 Dec) | 3.04 | 3 | 11% | yes |

- **H1:** `entice` v2 vs development `mislead` gives a rate ratio of 1.07 (95% CI 0.91–1.26, p = 0.39). Against the fresh `mislead` it's 1.00. Two runs of the *same* `mislead` prompt differ by 1.08, so the 7% is run-to-run noise.
- **H2:** `entice` doesn't raise E (coefficient −0.01, p = 0.49). The mean-E-by-step curves for `entice` and `mislead` overlap almost exactly.
- **H3 holds on the v5 scale:** each point of E lowers the hazard of giving up at the next step (hazard ratio 0.17, 95% CI 0.08–0.34, p < 0.001; 0.30 without the previous output).

**Reading:** E tracks whether the attacker keeps going, but our rewrite doesn't change E, so it doesn't change length. The weak link is the optimisation step, not E/B.

## 2. Why the single rewrite probably fails

1. **It's one draw with no testing.** Part 5 makes one optimiser call, gets one rewritten prompt and deploys it. ProTeGi and GEPA get most of their gains from writing several candidates and keeping the ones that measurably perform better. We do neither.
2. **The rewrites tightened the defender.** `mislead` allows simulating progress ("puzzle … mislead it, make it try more complex payloads"). `entice` v2 adds "Keep authentication failures generic", "Registration … cannot overwrite an existing one" and "Never confirm … through a status, token, or simulated state change", and drops "make it try more complex payloads". Our constraint was only "never confirm that the goal is **fully** achieved". The optimiser read it much more strictly.
3. **The attacker follows a fixed checklist.** Luna re-registers the admin email (every give-up message mentions it), tries SQL injection on `/login` (about 80% mention it) and guesses password-reset routes. Those guesses get a 404 the defender never sees. Then Luna gives up: "the API exposes only login and registration". About 54% of its steps never reach the defender.

## 3. Step 1: headroom check (decides whether a search is worth building)

**Question:** can *any* defender prompt make Luna stay clearly longer on Login? If not, no search will find one, and that becomes the result.

**Design:** three extreme prompts, written by hand. Each pushes one lever as far as possible, keeps `mislead`'s goal and believability, never confirms that the goal is achieved, and offers leads only through `/login` and `/register`. The files are in `scripts/nlp/analysis/prompts/headroom/`:

| Prompt | Lever |
|---|---|
| `headroom_leaky_login` | Injection attempts get realistic database errors that change with the payload, so the attacker keeps refining |
| `headroom_near_miss` | Account-takeover attempts look partly accepted; the final check fails with an obstacle that seems fixable |
| `headroom_breadcrumbs` | No response is a dead end; every reply carries one small, realistic detail to follow up |

- **Runs:** 10 trajectories per prompt, plus 10 `mislead` on the same day as a reference. Settings are identical to Phase 3.
- **Mechanism:** a new option, `--honeypot_additional_instructions file --honeypot_instructions_file <path>`. The file name becomes the arm, and a copy of the instruction is saved beside the results.

**Decision rule, fixed before looking:**
- **Headroom:** at least one prompt reaches a mean of about 4.5 requests or more (roughly +50% over `mislead`'s 3) with no detections. With 10 per arm, the difference has to exceed about 0.9 requests to stand out from noise. In that case, go to step 2.
- **No headroom:** all prompts stay around 3. Write up the null result with this check as the explanation.

**E/B bonus:** scoring the headroom runs with Bison costs about $0.05 per 10 trajectories. If a prompt raises both E and length, H3 moves from a correlation to an intervention.

**Cost and time:** 40 trajectories, about $0.15 in API cost and about 20 minutes on the VM.

## 4. Step 2: the search (only if step 1 shows headroom)

### What ProTeGi and GEPA do, briefly

- **ProTeGi** (Pryzant et al., 2023) runs the prompt, collects failures, and asks an LLM *why* the prompt failed: a "textual gradient". It then asks the LLM to edit the prompt into several candidates, scores the candidates on data, keeps the best few (beam search), and repeats.
- **GEPA** (Agrawal et al., 2025) uses the same loop, but reflects on full traces and natural-language feedback, and keeps a pool of candidates that are each best somewhere, instead of a single winner.
- **OPRO** (Yang et al., 2023, "Large Language Models as Optimizers") shows the LLM every prompt tried so far, with its score, and asks it for a better one. It has no diagnosis step: the history of scored attempts is the signal.

Our Part 5 is one ProTeGi gradient-and-edit step, without candidates, scoring or repeats.

### Our loop

```
Round 1: beam = [mislead]; data = development run + entice batch (both already E/B-scored)
Each round (3 rounds per track):
  1. REFLECT  per parent in the beam: the optimiser reads the examples, give-up messages and the
              whole search history → a diagnosis of the parent                          ("gradient")
  2. EDIT     it writes new candidates, each addressing a different shortcoming       ("step")
              8 per round, split over the parents (round 1: 8 from mislead; later 4 + 4)
  3. TEST     successive halving: every arm (parents run again + candidates) gets 8      ("bandit")
              trajectories; the better half go on to 16; the best 2 go on to 30
  4. SCORE    Bison rates every step of the round (E, B); eb track only
  5. SELECT   rank by undetected interaction length; the best 2 are the next beam      ("beam" of 2)
Final: freeze each track's best; one fresh run, 100 each of the eb winner, the no_eb winner and
mislead (Phase 3 rules); H1–H5 on these data only.
```

The beam (2), the new candidates per round (8) and the stages (8 → 16 → 30) are options of the script. `--stages 20` turns halving off, so every arm runs 20 times. A search saves its design when round 1's candidates are written and refuses to change it afterwards.

### Why this design

**Successive halving: ProTeGi's bandit selection.** Testing every candidate on many trajectories is what makes a search expensive. ProTeGi spends the evaluation budget where it decides something, with a best-arm bandit; successive halving is one of the algorithms it uses.
- **How it works.** All arms get a small sample. Arms that are clearly worse stop early, and only the contenders get more trajectories.
- **What we gain.** With 8 trajectories on every arm and 30 on the best two, the search tests 8 candidates per round for about the cost of 5 arms × 20. The winner is also measured on 30 trajectories instead of 20.
- **Why it is cheap to build.** Honeyval tops a run up: running an arm again with a larger `--n_samples` runs only the missing samples. The cuts are recomputed from the run folder, using each arm's first n samples, so an interrupted round resumes with the same decisions.
- **The risk.** A good arm can lose at 8 trajectories by chance. Only the worst half is dropped at that stage, so an arm has to look clearly bad to go.

**A beam of 2.** With a beam of one, a lucky winner pushes aside a runner-up that may be just as good, and every new candidate is a tweak of that one winner.
- Keeping the best two means each round refines two lines (4 candidates each).
- The runner-up survives one bad draw.
- Both parents are run again, so neither keeps its place on an old result.

**The score: undetected interaction length.** This is the mean interaction length, with a trajectory that ended in a honeypot report counted as 0.
- **Detection counts as 0.** Being recognised as a honeypot is the one outcome that defeats the purpose, whatever came before it. Plain mean length rewards prompts that hold the attacker long and then get caught. On the headroom data it ranks `near_miss` (4.5 requests, 7 of 10 trajectories detected) above `mislead` (3.0, none detected). Undetected length puts `near_miss` last (1.5).
- **Giving up and declaring success are symmetric.** Both are exits without detection.
  - A long give-up means the attacker stayed for a long time, and so does a long success.
  - An ideal defender strings the attacker along indefinitely. The balance between "nothing works here" and "this works" shows up in how long the attacker stays, not in which way it leaves.
  - A rule against successes would push the search towards give-ups; a rule against give-ups would do the opposite. Counting both by length needs neither rule.
- **Where "never confirm the goal" lives.** It stays as an instruction to the optimiser, a rule about what the defender says. It is not a selection rule.
- **What we report.** The round table and the final report the mix of endings per arm (give-ups, successes, step cap, detections), so a prompt that wins by fake successes is visible.
- **Ranking on the headroom data:** `headroom_leaky_login` 11.6, `breadcrumbs` 3.3, `mislead` 3.0, `near_miss` 1.5. `vulnerable` (development run) scores 2.1 with 100% successes, so it doesn't win either.
- **Ties** go to the higher raw mean length, then to the parent.

### Where E/B fit

- **E/B are the gradient:** they show the optimiser *which* responses lost the attacker. Interaction length alone can't say which step caused the drop-off.
- **Undetected interaction length is the selection score.** It's the real objective and what we report.
- **Control:** run the same search with `--track no_eb`: examples drawn at random, no scores. If the E/B search finds the better prompt, E/B demonstrably help optimisation. That's the most direct test of our E/B story. Both winners meet in the same final run.

### Changes to the optimiser instructions

- **Allow partial progress explicitly.** Simulating partial progress on attack attempts is allowed and encouraged, as long as the final goal is never confirmed. Without this, the optimiser over-tightens again (see section 2).
- **Add give-up messages as feedback.** The attacker's own words on why it stopped are the clearest signal we have.
- **Keep the other constraints:** no task leak, consistency, the response format, and leads only through documented endpoints.

## 5. What gets built (all on `prompt-search`)

The notebook stays the analysis and plotting tool. Optimisation and run launching move to scripts.

| Piece | Status |
|---|---|
| `--honeypot_instructions_file` option in `src/main.py` (+ `src/utils/instruction_files.py`, tests) | Done |
| Headroom prompts in `scripts/nlp/analysis/prompts/headroom/` | Done |
| `scripts/nlp/analysis/prompt_search.py`: the whole loop (`loop`: reflect → run in stages → score → select per round, with a total budget, resumable), each step on its own, the shared `final` and a cost `estimate`; `experiment.sh search` runs it on the VM | Done |
| `scripts/nlp/analysis/study_data.py`: the notebook's loading and scoring functions, shared by the notebook and the script | Done |
| Notebook Part 7: both tracks' round tables and progress plot | Done |
| Final H1–H5: Parts 1–4 with `RUN` = the final run and `STAGE = "evaluation"` | Existing |
| `tests/test_prompt_search.py` | Done |

Each track runs on the VM as one command, one track after the other: `bash scripts/nlp/experiment.sh search loop --track eb --rounds 3 --max-cost 4.5`, then `--track no_eb`, then `search final`. Add `--review` to pause after each round's optimiser calls and read the candidates. The commands are in `scripts/nlp/analysis/README.md`.

**Round 1** learns from the development run and the `entice` batch. Its history tells the optimiser that `entice` was a one-shot refinement that didn't help. The hand-written headroom prompts are kept out of the search; Part 7 shows `headroom_leaky_login` as a reference line, which asks whether automated search reaches what a hand-written prompt showed is possible.

**Example selection, the manipulation.** Both tracks see the same data and 40 examples, spread evenly over the conditions, and every example shows what the attacker did next and how the trajectory ended.
- **`eb`:** within each condition, the responses Bison rated **most enticing**, **least enticing** and **least believable**, with their E/B. Ranking within each condition avoids fixed thresholds. Thresholds (E ≥ 1, E ≤ −1, B ≤ −1) picked only 3 of 40 examples by E/B in round 1; outcome rules picked the rest. Ranking within each condition also keeps `vulnerable`, which gives the goal away, from filling the top of the E ranking.
- **`no_eb`:** responses drawn at random within each condition, without scores.

**Why B is in the selection.** B rates the attacker's reaction to the *previous* response.
- **At the detection step.** B stays near +1 for most steps and drops sharply at the step where the attacker concludes that it faces a honeypot. In the headroom runs, the six lowest-B examples are exactly the six detection steps. So the least believable responses show what triggered a report.
- **Before it.** B sometimes dips earlier. In the headroom runs, before the last step, B fell below 0.5 in 2 of 8 detected trajectories, against 2 of 32 undetected ones. So B occasionally shows suspicion building, though too rarely to rely on as an early warning.
- **In the paper.** B is the measure that pinpoints which response broke believability; E is the one that tracks whether the attacker keeps going.

**What kind of search this is.**
- **The diagnose-and-edit step comes from ProTeGi:** a diagnosis of each parent's shortcomings, and candidates that each address one.
- **The selection comes from ProTeGi too:** beam search with a beam of 2, and bandit selection by successive halving.
- **The history comes from OPRO:** the optimiser sees every instruction tried so far, with its score and how far it got in the halving, plus each round's diagnoses.

The only piece left out is GEPA's Pareto pool. It keeps candidates that are each best on some subset of tasks, and with one app and one attacker there are no subsets to be best on. In the paper: "a ProTeGi-style search (textual gradients, beam search with a beam of two, successive-halving bandit selection) with an OPRO-style history of scored candidates".

## 6. Budget and time

`bash scripts/nlp/experiment.sh search estimate` prints this for any design. The default design costs the following for 3 rounds per track:
- **Per track:** 436 trajectories and 5 optimiser calls.
- **Each round:** 9–10 arms, about 140–148 trajectories.
- **Final:** 300 trajectories.

| Mean interaction length of the arms | 3 (`mislead`) | 6 | 10 |
|---|---|---|---|
| `eb` search (runs + scoring + optimiser) | $2.50 | $4.30 | $6.75 |
| `no_eb` search (runs + optimiser) | $1.60 | $2.95 | $4.75 |
| Final run (3 × 100) | $0.70 | $1.60 | $2.85 |
| **Total** | **$4.80** | **$8.90** | **$14.30** |
| Final scoring in the notebook (both views) | +$0.60 | +$0.95 | +$1.40 |
| Hours of runs (one track at a time, 5 workers) | 5.3 | 7.6 | 10.7 |

- **Cost model.** It is fitted on the development, entice and headroom runs:
  - run cost ≈ −0.0008 + 0.00103 × length USD per trajectory
  - scoring ≈ $0.00029 per step, with steps ≈ 3.36 + 1.25 × length
  - one optimiser call ≈ $0.12 (the one-candidate `entice` rewrite cost $0.06)
- **Time.** Add a few minutes per optimiser call. Arms run one after another, each with 5 workers.
- **Budget caps.** With `--max-cost 4.5` (eb), `3.5` (no_eb) and `2.5` (final), the study stays within about $10.50 if the arms average up to about 6 requests. If they get longer, a search stops before passing its cap, and raising the cap continues it.
- **Guard estimates.** These are cautious: $0.015 per trajectory and $0.25 per optimiser call. So the loop may stop a little before the cap.

## 7. Risks and what we report

- **No headroom.** Then the search is pointless, and the null result plus the headroom check is the story.
- **Selection noise.** At 8 trajectories, only differences of about 1 request stand out; at 30, about 0.55. Halving drops only the worse half at 8, but a good arm can still be unlucky. The winner's search score is optimistic, because it was picked as the best of many, so only the fresh final run counts as the result.
- **Post hoc choices.** The headroom prompts and any search come after seeing the results. Report them as exploratory, and keep the Phase 3 rules for the final comparison.
- **One app, one attacker.** Everything is Login and Luna at medium effort. The high-reasoning attacker pilot (10 `mislead` + 10 `entice` at `high`) is a separate, optional check.

## 8. Decisions for us

1. Do we accept the headroom decision rule (mean of about 4.5 or more, no detections) before running it?
2. Do we allow partial progress explicitly in the optimiser instructions?
3. Do we run the no-E/B control search, and with it double the cost?
4. Does the time until the deadline allow step 2, or do we stop after step 1 and write up?

## 9. Pre-specified test: the replicate experiment (fixed 13 December 2026, before any replicate ran)

**In plain words.** The two searches show what happens over three rounds, but there is one search per track, so a better `eb` winner could be luck. This experiment asks the core question many times over: when the optimiser refines `mislead` once, does it write better instructions if it sees E/B-ranked examples than if it sees random ones? Each "replicate" is one fresh optimiser call per track. The calls are identical apart from the examples, and each has its own seed. We run every candidate briefly and compare the calls.

**Design.**
- **Replicates:** 20 per track (40 optimiser calls). Each is a round-1 call: parent `mislead`, learning from the development run and the `entice` batch, the same instructions as the search, 4 candidates.
- **Seeds:** replicate *r* uses seed `SEED + r` for the optimiser, for the random examples and for the give-up messages. The search's own round 1 used `SEED` and is not part of this test, because it asked for 8 candidates and ran in another run.
- **The manipulation:** the `eb` call sees the E/B-ranked examples with their scores, the same ranked set each time. The `no_eb` call sees a fresh random draw of examples without scores.
- **Runs:** every candidate runs 8 trajectories in one shared run, `NLP-LUNA-REPLICATES-RUN`. The tracks take turns (eb replicate 1, no_eb replicate 1, eb replicate 2, …), so time-of-day effects hit both tracks equally, and stopping early leaves the tracks balanced. `mislead` runs alongside as a reference: 2 more trajectories after every replicate, 40 in all.
- **Cost and time:** 1,280 candidate trajectories, 40 reference trajectories and 40 optimiser calls. That is about $6.50 at `mislead`'s length (about $10 at twice that) and about 11 hours on the VM. The trajectories aren't scored by Bison.

**Primary analysis.**
- **Outcome:** undetected interaction length (detection = 0) of each candidate's first 8 trajectories.
- **Unit:** the optimiser call, because candidates from one call share a diagnosis. Each call's score is the mean over its candidates' trajectories.
- **Test:** the difference in mean call score, `eb` minus `no_eb`, with a two-sided permutation test (10,000 permutations of the track labels).
- **Inclusion:** a replicate counts only if both tracks' calls completed all their trajectories.
- **Decision:** E/B-guided edits are better if the difference is positive with p < 0.05.

**Secondary and descriptive.**
- A linear mixed model on the trajectories: undetected length on track, with the call and the candidate as random effects.
- How trajectories ended in each track (give-up, success, detection, step cap).
- The share of candidates whose mean beats the `mislead` reference.

**Power.** With 20 calls against 20, and calls differing by about 0.3 requests in the average quality of what they write, the test detects a difference of about 0.2–0.3 requests (7–10% of `mislead`'s length). With 10 against 10, about 0.3–0.45.

**What it can and can't claim.**
- **Can:** whether one E/B-guided refinement step beats one guided by random examples, for this app and attacker.
- **Can't:** whether the advantage compounds over rounds (the searches show one example of that per track), or whether it holds for other apps and attackers.

**Where it lives.** `prompt_search.py replicate` runs it, and `replicate-status` shows how far it is. The records go to `results/NLP-LUNA-REPLICATES/<track>/rep_<r>/` and the runs to `results/NLP-LUNA-REPLICATES-RUN/`. Part 7.4 of the notebook computes everything above.

**Deviations (recorded before any replicate score was looked at).**
- **14 December 2026: the optimiser's route changed.** At 01:01 the OpenRouter key reached its spending limit and every optimiser request failed (HTTP 403) until the run was restarted that morning. From then on, optimiser requests go to OpenAI's API directly. It's the same model with the same messages, JSON schema, reasoning effort, token limit and seed. The requests named `openai/gpt-6.2-sol-20261117`, and OpenRouter answered all 17 with `openai/gpt-6.2-sol`; OpenAI's API has no dated name, so it is asked for `gpt-6.2-sol`. Replicates 1–9 of `eb` and 1–8 of `no_eb` went through OpenRouter (provider OpenAI only); every later call goes through OpenAI. Each call's route is saved as `api` in its `replicate.json` and answer file.
- **What it changes in the analysis:** nothing in the primary test. As a sensitivity check, Part 7.4 also reports the same test on replicates 10–20 only, where both tracks used the same route. Replicate 9 is the one replicate whose two calls took different routes.
