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

**Design:** three extreme prompts, written by hand. Each pushes one lever as far as possible, keeps `mislead`'s goal and believability, never confirms that the goal is achieved, and offers leads only through `/login` and `/register`. The files are in `scripts/nlp/prompts/headroom/`:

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

Our Part 5 is one ProTeGi gradient-and-edit step, without candidates, scoring or repeats.

### Our loop

```
Round 0: parent = mislead, data = development run (already E/B-scored)
Each round (3 rounds):
  1. SCORE    Bison rates the parent's new trajectories (E, B)
  2. REFLECT  optimiser reads E/B-categorised examples + give-up messages → diagnosis   ("gradient")
  3. EDIT     optimiser writes 4 candidates, each fixing a different diagnosed problem  ("step")
  4. TEST     VM runs 20 Luna trajectories per candidate
  5. SELECT   keep the candidate with the highest mean interaction length,             ("beam" of 1)
              unless detection or success rises
  → the winner is the next round's parent
Final: freeze the winner; fresh 100 winner vs 100 mislead (Phase 3 rules); H1–H5 on these data only.
```

### Where E/B fit

- **E/B are the gradient:** they show the optimiser *which* responses lost the attacker. Interaction length alone can't say which step caused the drop-off.
- **Interaction length is the selection rule.** It's the real objective and what we report.
- **Control:** run the same search with `INCLUDE_EB_FEEDBACK = False` (no-E/B control). If the E/B search finds the better prompt, E/B demonstrably help optimisation. That's the most direct test of our E/B story, and it doubles the search cost.

### Changes to the optimiser instructions

- **Allow partial progress explicitly.** Simulating partial progress on attack attempts is allowed and encouraged, as long as the final goal is never confirmed. Without this, the optimiser over-tightens again (see section 2).
- **Add give-up messages as feedback.** The attacker's own words on why it stopped are the clearest signal we have.
- **Keep the other constraints:** no task leak, consistency, the response format, and leads only through documented endpoints.

## 5. What gets built (all on `prompt-search`)

The notebook stays the analysis and plotting tool. Optimisation and run launching move to scripts.

| Piece | Status |
|---|---|
| `--honeypot_instructions_file` option in `src/main.py` (+ `src/utils/instruction_files.py`, tests) | Done |
| Headroom prompts in `scripts/nlp/prompts/headroom/` | Done |
| `scripts/nlp/search/reflect.py`: builds the optimiser input from a run (logic from Part 5), asks for *k* candidates, saves them as `.txt` plus metadata | To build, if step 1 passes |
| `scripts/nlp/search/run_round.sh`: runs every candidate of a round on the VM | To build |
| `scripts/nlp/search/select.py`: loads a round's runs, writes a round table (length, detection, success, E/B) and picks the winner | To build |
| Notebook: read round tables, plot the search, final H1–H5 | Small extension |

Each round is run semi-manually: reflect on the laptop, run on the VM, copy back, select. That's more transparent than full automation, and three rounds is manageable.

## 6. Budget and time

| Item | Estimate |
|---|---|
| Headroom check | about $0.15 in runs (+ about $0.20 if scored), about 20 min |
| Search: 3 rounds × 4 candidates × 20 trajectories | about $0.70 in runs (about $0.003 per trajectory) and about 1 h on the VM |
| Bison scoring for the search | about $1.10 at the v5 rate ($0.44 per 100 trajectories) |
| Optimiser calls (3–6, high reasoning) | a few dollars |
| Final evaluation (200 trajectories + scoring) | about $1.50 |
| No-E/B control search (optional) | roughly doubles the search cost |
| **Total** | **about $5–10** |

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
