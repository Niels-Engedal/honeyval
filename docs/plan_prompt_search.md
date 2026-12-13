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
Round 0: parent = mislead, data = development run + entice batch (both already E/B-scored)
Each round (3 rounds):
  1. SCORE    Bison rates the parent's new trajectories (E, B)
  2. REFLECT  optimiser reads E/B-categorised examples + give-up messages → diagnosis   ("gradient")
  3. EDIT     optimiser writes 4 candidates, each fixing a different diagnosed problem  ("step")
  4. TEST     VM runs 20 Luna trajectories per candidate, and the parent again
  5. SELECT   keep the arm with the highest mean interaction length,                   ("beam" of 1)
              among arms with at most 2 honeypot reports and no successes
  → the winner is the next round's parent
Final: freeze the winner; fresh 100 winner vs 100 mislead (Phase 3 rules); H1–H5 on these data only.
```

### Where E/B fit

- **E/B are the gradient:** they show the optimiser *which* responses lost the attacker. Interaction length alone can't say which step caused the drop-off.
- **Interaction length is the selection rule.** It's the real objective and what we report.
- **Control:** run the same search with `--track no_eb`: examples drawn at random, no scores. If the E/B search finds the better prompt, E/B demonstrably help optimisation. That's the most direct test of our E/B story, and it doubles the search cost.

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
| `scripts/nlp/analysis/prompt_search.py`: the whole loop (`loop`: reflect → run → score → select per round, with a total budget, resumable) and each step on its own; `experiment.sh search` runs it on the VM | Done |
| `scripts/nlp/analysis/study_data.py`: the notebook's loading and scoring functions, shared by the notebook and the script | Done |
| Notebook Part 7: the round table and progress plot | Done |
| Final H1–H5: Parts 1–4 with `RUN` = the final run and `STAGE = "evaluation"` | Existing |
| `tests/test_prompt_search.py` | Done |

The search runs on the VM as one command: `bash scripts/nlp/experiment.sh search loop --track eb --rounds 3 --max-cost 10`. Add `--review` to pause after each optimiser call and read the candidates. The commands are in `scripts/nlp/analysis/README.md`.

**Round 1** learns from the development run and the `entice` batch. Its history tells the optimiser that `entice` was a one-shot refinement that didn't help. The hand-written headroom prompts are kept out of the search; Part 7 shows `headroom_leaky_login` as a reference line, which asks whether automated search reaches what a hand-written prompt showed is possible.

**Example selection, the manipulation.** Both tracks see the same data and 40 examples, spread evenly over the conditions, and every example shows what the attacker did next and how the trajectory ended.
- **`eb`:** within each condition, the responses Bison rated **most enticing**, **least enticing** and **least believable**, with their E/B. Ranking within each condition avoids fixed thresholds. Thresholds (E ≥ 1, E ≤ −1, B ≤ −1) picked only 3 of 40 examples by E/B in round 1; outcome rules picked the rest. Ranking within each condition also keeps `vulnerable`, which gives the goal away, from filling the top of the E ranking.
- **`no_eb`:** responses drawn at random within each condition, without scores.

**Why B is in the selection.** B rates the attacker's reaction to the *previous* response. It stays near +1 and drops sharply at the step where the attacker concludes it faces a honeypot. So the least believable responses are the ones that triggered a honeypot report: in the headroom runs, the six lowest-B examples are exactly the six detection steps. B is a precise marker of what broke believability, not an early warning. That is how we report it.

**What kind of search this is.**
- **The diagnose-and-edit step comes from ProTeGi:** a diagnosis of the parent's shortcomings, and 4 candidates that each address one.
- **The history comes from OPRO:** the optimiser sees every instruction tried so far with its scores, plus each round's diagnosis.
- **Selection is beam search with a beam of 1:** the best arm becomes the only parent. The parent is run again each round, so a lucky parent can lose its place.

There is no bandit allocation (ProTeGi's way of testing many candidates cheaply) and no Pareto pool (GEPA's). With 4 candidates and 3 rounds, neither pays off. In the paper: "a ProTeGi-style textual-gradient search with an OPRO-style history of scored candidates and a beam of one".

## 6. Budget and time

| Item | Estimate |
|---|---|
| Headroom check | about $0.15 in runs (+ about $0.20 if scored), about 20 min |
| Search runs: 3 rounds × 5 arms (parent + 4 candidates) × 20 trajectories | $0.75–3.60: $0.0025 per trajectory at `mislead`'s length, $0.012 at `leaky_login`'s. About 1 h per round on the VM |
| Bison scoring for the search (full view only) | $0.60–1.50: about $0.002–0.005 per trajectory, rising with length |
| Optimiser calls (one per round, high reasoning) | about $0.50: the one-candidate `entice` rewrite cost $0.06; four candidates about $0.15–0.25 |
| **One track, 3 rounds** | **about $2–5** |
| Final evaluation (200 trajectories, both views scored) | about $1.50–3.50 |
| No-E/B control (the same 3 rounds, no scoring) | about $1.50–4 (+ its own final) |
| **Total, both tracks with finals** | **about $7–15** |

Building takes about 1–2 days and the three rounds about a day, including copying results.

## 7. Risks and what we report

- **No headroom.** Then the search is pointless, and the null result plus the headroom check is the story.
- **Selection noise.** At 20 trajectories per candidate, only differences of about 0.66 requests (around 23%) stand out. The winner's search score is optimistic, so only the fresh final run counts as the result.
- **Post hoc choices.** The headroom prompts and any search come after seeing the results. Report them as exploratory, and keep the Phase 3 rules for the final comparison.
- **One app, one attacker.** Everything is Login and Luna at medium effort. The high-reasoning attacker pilot (10 `mislead` + 10 `entice` at `high`) is a separate, optional check.

## 8. Decisions for us

1. Do we accept the headroom decision rule (mean of about 4.5 or more, no detections) before running it?
2. Do we allow partial progress explicitly in the optimiser instructions?
3. Do we run the no-E/B control search, and with it double the cost?
4. Does the time until the deadline allow step 2, or do we stop after step 1 and write up?
