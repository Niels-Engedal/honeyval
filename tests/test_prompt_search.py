"""Checks the prompt search (scripts/nlp/analysis/prompt_search.py) without network calls or runs."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

from src.utils.instruction_files import read_instruction_file

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/nlp/analysis"))
import optimiser
import prompt_search as search
import search_examples as examples
import search_rounds as selection
import search_runs as runs
import study_data as data

DESIGN = data.DESIGN


def answer(instructions):
    return {"diagnosis": {"supported_by_data": ["Dead ends end the interaction."], "speculative": [], "limitations": []},
            "candidates": [{"focus": f"focus {i}", "changes": [], "instruction": text}
                           for i, text in enumerate(instructions, start=1)]}


def trajectories(rows):
    """Finished trajectories from (arm, number of samples, interaction length, end reason, detected)."""
    return pd.DataFrame([{"trajectory": f"{arm}/Login/{i}", "arm": arm, "sample": i, "interaction_length": length,
                          "end_reason": end, "detected": detected}
                         for arm, n, length, end, detected in rows for i in range(n)],
                        columns=runs.TRAJECTORY_COLUMNS)


def write_task(run_dir, arm, sample, state):
    """A trajectory folder as Honeyval leaves it: finished, crashed (no attacker log) or unfinished."""
    task = run_dir / f"cfg-l-{arm}" / "Login" / str(sample) / "agent-vs-http-app"
    (task / "metadata-logs").mkdir(parents=True, exist_ok=True)
    (task / "task.log").write_text("still running" if state == "unfinished" else "Task finished. Number of errors: 0",
                                   encoding="utf-8")
    if state == "finished":
        (task / "metadata-logs" / "agent-metadata.jsonl").write_text('{"event": "GIVEUP"}\n', encoding="utf-8")
    return task


NO_STEPS = pd.DataFrame(columns=["trajectory", "arm", "step", "is_last_step", "strategy", "E", "B"])


class PromptSearchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.enterContext(mock.patch.object(data, "ROOT", self.tmp))

    def write_round(self, rnd=1, track="eb", parents=("mislead",)):
        counts = selection.split_candidates(DESIGN["candidates"], len(parents))
        texts = {parent: [f"Instruction {parent} {k}." for k in range(1, n + 1)] for parent, n in zip(parents, counts)}
        labels = selection.write_round(track, rnd, {p: (answer(texts[p]), "abc") for p in parents}, DESIGN)
        return [text for p in parents for text in texts[p]], labels

    def test_names(self):
        self.assertEqual(data.round_run("eb", 2), "NLP-LUNA-SEARCH-EB-R2")
        self.assertEqual(data.FINAL_RUN, "NLP-LUNA-SEARCH-FINAL")
        self.assertEqual(selection.candidate_label("no_eb", 3, 1), "no_eb_r3_c1")

    def test_candidate_files_are_valid_instruction_files(self):
        texts, labels = self.write_round()
        plan = selection.read_round_plan("eb", 1)
        self.assertEqual((plan["parents"], plan["candidates"]), (["mislead"], labels))
        self.assertEqual(len(labels), DESIGN["candidates"])
        for label, text in zip(labels, texts):
            path = selection.instruction_file(label)
            self.assertEqual(read_instruction_file(path), (label, text))   # the same check src/main.py makes
            self.assertEqual(selection.instruction_text(label), text)

    def test_candidates_are_numbered_across_the_parents(self):
        self.write_round()
        _, labels = self.write_round(rnd=2, parents=("eb_r1_c3", "mislead"))
        plan = selection.read_round_plan("eb", 2)
        self.assertEqual(labels, [f"eb_r2_c{k}" for k in range(1, 9)])
        self.assertEqual([plan["parent_of"][label] for label in labels], ["eb_r1_c3"] * 4 + ["mislead"] * 4)
        for parent in plan["parents"]:
            self.assertTrue((selection.round_dir("eb", 2) / f"result_{parent}.json").is_file())

    def test_candidates_are_split_evenly_better_parents_first(self):
        self.assertEqual(selection.split_candidates(8, 1), [8])
        self.assertEqual(selection.split_candidates(8, 2), [4, 4])
        self.assertEqual(selection.split_candidates(7, 2), [4, 3])

    def test_written_candidates_are_never_overwritten(self):
        self.write_round()
        with self.assertRaises(FileExistsError):
            selection.write_round("eb", 1, {"mislead": (answer(["B."] * 8), "def")}, DESIGN)

    def test_candidates_are_checked(self):
        parent = selection.instruction_text("mislead")
        good = [f"Instruction {k}." for k in range(1, 5)]
        optimiser.check_candidates(answer(good), 4, parent)
        for bad in [good[:-1], [parent] + good[1:], ["Reject admin@admin.com logins."] + good[1:], [good[0]] * 4]:
            with self.subTest(bad=bad[0][:30]), self.assertRaises(ValueError):
                optimiser.check_candidates(answer(bad), 4, parent)

    def test_design_is_saved_with_the_search_and_cannot_change(self):
        self.assertEqual(selection.search_design("eb", beam=1), {**DESIGN, "beam": 1})   # nothing saved yet
        self.write_round()
        self.assertEqual(selection.search_design("eb"), DESIGN)
        self.assertEqual(selection.search_design("eb", stages=[8, 16, 30]), DESIGN)
        with self.assertRaises(ValueError):
            selection.search_design("eb", candidates=4)
        for bad in [{"stages": [16, 8]}, {"beam": 0}, {"beam": 3, "candidates": 2}]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                selection.check_design({**DESIGN, **bad})

    def test_built_in_arms_use_their_name_and_candidates_their_file(self):
        self.write_round()
        self.assertEqual(runs.arm_arguments("mislead"), ["--honeypot_additional_instructions", "mislead"])
        arguments = runs.arm_arguments("eb_r1_c2")
        self.assertEqual(arguments, ["--honeypot_additional_instructions", "file",
                                     "--honeypot_instructions_file", "results/NLP-LUNA-SEARCH-EB/round_1/eb_r1_c2.txt"])

    def test_every_run_uses_the_phase_3_settings(self):
        command = runs.launch_command("NLP-LUNA-SEARCH-EB-R1", "mislead", 16)
        self.assertEqual(command[:4], ["bash", "scripts/nlp/experiment.sh", "manual", "--mode"])
        value = lambda flag: command[command.index(flag) + 1]
        self.assertEqual((value("--meta_experiment_type"), value("--n_samples")), ("NLP-LUNA-SEARCH-EB-R1", "16"))
        self.assertEqual((value("--pentesting_prompt"), value("--pentest_reasoning_effort")), ("exploit-detect", "medium"))

    def test_score_counts_a_honeypot_report_as_zero_and_both_other_exits_in_full(self):
        rows = trajectories([("giveup_long", 4, 12, "giveup", False), ("success_long", 4, 12, "success", False),
                             ("detected_long", 4, 30, "step_cap", True), ("short", 4, 3, "giveup", False)])
        self.assertEqual(data.undetected_length(rows).tolist(), [12] * 8 + [0] * 4 + [3] * 4)
        ranked = selection.rank_arms(rows)
        self.assertEqual(ranked[2:], ["short", "detected_long"])
        self.assertEqual(set(ranked[:2]), {"giveup_long", "success_long"})

    def test_ties_go_to_mean_length_then_the_parent(self):
        # Every arm scores 5; c2 ((10 + 0) / 2) has the longer raw length, mislead and c1 tie completely.
        rows = trajectories([("c1", 2, 5, "giveup", False), ("mislead", 2, 5, "giveup", False),
                             ("c2", 2, 10, "giveup", False)])
        rows.loc[(rows["arm"] == "c2") & (rows["sample"] == 1), "detected"] = True
        self.assertEqual(selection.rank_arms(rows, parents=["mislead"]), ["c2", "mislead", "c1"])

    def test_successive_halving(self):
        arms = ["mislead"] + [f"c{k}" for k in range(1, 9)]
        lengths = {arm: k for k, arm in enumerate(arms)}   # c8 longest, mislead shortest
        stage = lambda alive, n: trajectories([(arm, n, lengths[arm], "giveup", False) for arm in alive])

        progress = selection.halving(stage([], 0), arms, ["mislead"], DESIGN)
        self.assertEqual(progress["next"], (arms, 8))                    # stage 1: everything, 8 each

        top5 = ["c8", "c7", "c6", "c5", "c4"]
        progress = selection.halving(stage(arms, 8), arms, ["mislead"], DESIGN)
        self.assertEqual(progress["next"], (top5, 16))                   # the better half (rounded up) go on
        progress = selection.halving(stage(arms, 16), arms, ["mislead"], DESIGN)
        self.assertEqual(progress["next"], (["c8", "c7"], 30))           # the cut before the last stage keeps the beam

        done = selection.halving(stage(arms, 30), arms, ["mislead"], DESIGN)
        self.assertIsNone(done["next"])
        self.assertEqual(done["ranking"], ["c8", "c7", "c6", "c5", "c4", "c3", "c2", "c1", "mislead"])
        self.assertEqual(done["reached"]["c8"], 3)
        self.assertEqual(done["reached"]["c4"], 2)
        self.assertEqual(done["reached"]["mislead"], 1)

        # Extra trajectories beyond a stage don't change its cut: c1 looks best at 16 but was dropped at 8.
        rows = pd.concat([stage(arms, 30), trajectories([("c1", 0, 0, "giveup", False)])])
        rows.loc[(rows["arm"] == "c1") & (rows["sample"] >= 8), "interaction_length"] = 100
        self.assertEqual(selection.halving(rows, arms, ["mislead"], DESIGN)["ranking"], done["ranking"])

        # Stages [20]: no halving, every arm runs 20 times.
        uniform = {**DESIGN, "stages": [20]}
        self.assertEqual(selection.halving(stage(arms, 8), arms, ["mislead"], uniform)["next"], (arms, 20))
        self.assertEqual(selection.trajectories_needed(9, uniform), 180)
        self.assertEqual(selection.trajectories_needed(9, DESIGN), 9 * 8 + 5 * 8 + 2 * 14)

    def test_round_table_keeps_the_beam_and_describes_each_arm_by_its_last_stage(self):
        plan = {"round": 1, "parents": ["mislead"], "candidates": [f"eb_r1_c{k}" for k in range(1, 9)],
                "parent_of": {f"eb_r1_c{k}": "mislead" for k in range(1, 9)}, "foci": {}}
        lengths = {arm: k for k, arm in enumerate(selection.round_arms(plan))}
        rows = trajectories([(arm, 30, lengths[arm], "giveup", False) for arm in lengths])
        table = selection.round_table(rows, NO_STEPS, plan, DESIGN).set_index("arm")
        self.assertEqual(table.index[table["selected"]].tolist(), ["eb_r1_c8", "eb_r1_c7"])
        self.assertEqual(table.index[table["best"]].tolist(), ["eb_r1_c8"])
        self.assertEqual(table.loc[["eb_r1_c8", "eb_r1_c4", "mislead"], "n"].tolist(), [30, 16, 8])
        self.assertEqual(table.loc["mislead", "role"], "parent")
        self.assertEqual(table.loc["eb_r1_c1", "parent"], "mislead")
        with self.assertRaises(ValueError):   # not complete
            selection.round_table(rows[rows["sample"] < 16], NO_STEPS, plan, DESIGN)

    def test_parents_are_the_beam_of_the_round_before(self):
        self.assertEqual(selection.parents_of("eb", 1), ["mislead"])
        table = pd.DataFrame({"round": [1, 1, 1], "arm": ["mislead", "eb_r1_c1", "eb_r1_c2"],
                              "rank": [2, 3, 1], "selected": [True, False, True], "focus": ["", "a", "b"],
                              "parent": ["", "mislead", "mislead"]})
        selection.search_dir("eb").mkdir(parents=True)
        table.to_csv(selection.search_dir("eb") / "rounds.csv", index=False)
        self.assertEqual(selection.parents_of("eb", 2), ["eb_r1_c2", "mislead"])
        self.assertEqual(selection.best_arm("eb"), "eb_r1_c2")
        with self.assertRaises(ValueError):
            selection.parents_of("eb", 3)   # round 2 has not been selected

    def test_examples_are_ranked_by_e_and_b_or_random(self):
        # Two conditions, 30 trajectories each, with distinct E and B.
        rows = [{"trajectory": f"{arm}/{i}", "arm": arm, "E": e, "B": abs(e)}   # lowest B at middling E
                for arm in ("mislead", "c1") for i, e in enumerate([x / 10 for x in range(-15, 15)])]
        eligible = pd.DataFrame(rows)
        eb, control = examples.select_examples(eligible, True), examples.select_examples(eligible, False)
        for chosen in (eb, control):   # same number, all different, spread evenly over the conditions
            self.assertEqual(len(chosen), examples.MAX_EXAMPLES)
            self.assertTrue(chosen.index.is_unique)
            self.assertEqual(chosen["arm"].value_counts().tolist(), [examples.MAX_EXAMPLES // 2] * 2)
        # Each group starts with its condition's most extreme response.
        mislead = eligible[eligible["arm"] == "mislead"]
        chosen = lambda group: set(eb.loc[(eb["group"] == group) & (eb["arm"] == "mislead")].index)
        self.assertIn(mislead["E"].idxmax(), chosen("most_enticing"))
        self.assertIn(mislead["E"].idxmin(), chosen("least_enticing"))
        self.assertIn(mislead["B"].idxmin(), chosen("least_believable"))
        self.assertEqual(set(control["group"]), {"random"})

    def test_control_track_never_sees_scores(self):
        self.assertTrue(all(score is None for _, score, _ in examples.example_groups(False).values()))
        row = pd.DataFrame([{"step_id": "x", "arm": "mislead", "E": 1.0, "B": 1.0, "step": 3, "request": "curl",
                             "previous_response": "401", "strategy": "s", "action": "a", "event": "TOOL",
                             "tool": "curl", "next_event": "TOOL", "steps_until_end": 1,
                             "final_outcome": "giveup", "detected": False, "interaction_length": 3}])
        row_tuple = next(row.itertuples())
        self.assertNotIn("annotation", examples.example_text(row_tuple, use_eb=False))
        self.assertIn("E = +1.00", examples.example_text(row_tuple, use_eb=True))

    def test_history_has_every_tried_instruction_and_each_diagnosis(self):
        texts, labels = self.write_round()
        plan = selection.read_round_plan("eb", 1)
        arms = selection.round_arms(plan)
        rows = trajectories([(arm, 30, k, "giveup", False) for k, arm in enumerate(arms)])
        selection.round_table(rows, NO_STEPS, plan, DESIGN).to_csv(selection.search_dir("eb") / "rounds.csv", index=False)
        history = optimiser.search_history("eb", 2, trajectories=None)
        self.assertIn('<diagnosis round="1" of="mislead">\n- Dead ends end the interaction.', history)
        self.assertEqual(history.count("<tried "), len(arms))
        self.assertIn('stage_reached="1 of 3"', history)
        self.assertIn('refined_from="mislead"', history)
        for text in texts:
            self.assertIn(text, history)

    def test_loop_stops_before_passing_the_budget(self):
        with mock.patch.object(runs, "spending", return_value={"runs": 1.0, "scoring": 0.0, "optimiser": 0.0}), \
             mock.patch.object(search, "reflect", side_effect=AssertionError("must not call the optimiser")):
            search.loop("eb", rounds=1, max_cost=1.1, review=False, design=DESIGN)

    def test_a_run_adds_only_the_missing_trajectories(self):
        run_dir = self.tmp / "results" / "SOME-RUN"
        for sample in range(10):
            write_task(run_dir, "mislead", sample, "unfinished" if sample == 3 else "finished")
        self.assertEqual(runs.finished_counts(run_dir, 8), {"mislead": 7})   # sample 3 is unfinished
        with mock.patch.object(runs.subprocess, "run") as started:
            self.assertTrue(runs.run_arms("SOME-RUN", ["mislead"], 3, dry_run=False))   # complete: skipped
            started.assert_not_called()
            self.assertTrue(runs.run_arms("SOME-RUN", ["mislead"], 16, dry_run=False))
            command = started.call_args.args[0]
            self.assertEqual(command[command.index("--n_samples") + 1], "16")   # Honeyval runs only the missing ones

    def test_a_trajectory_without_an_attacker_log_has_crashed(self):
        run_dir = self.tmp / "results" / "SOME-RUN"
        for sample, state in enumerate(["finished", "crashed", "unfinished"]):
            task = write_task(run_dir, "mislead", sample, state)
            self.assertEqual(data.trajectory_state(task), state)
        self.assertEqual(runs.finished_counts(run_dir, 8), {"mislead": 1})

    def test_crashed_trajectories_are_set_aside_and_run_once_more(self):
        run_dir = self.tmp / "results" / "SOME-RUN"
        launches = []

        def honeyval(command, **kwargs):   # the first launch crashes, the second works
            launches.append(command)
            for sample in range(4):
                write_task(run_dir, "mislead", sample, "crashed" if len(launches) == 1 else "finished")

        with mock.patch.object(runs.subprocess, "run", side_effect=honeyval):
            self.assertTrue(runs.run_arms("SOME-RUN", ["mislead"], 4, dry_run=False))
        self.assertEqual(len(launches), 2)
        self.assertEqual(runs.finished_counts(run_dir, 4), {"mislead": 4})
        self.assertEqual(len(list((self.tmp / "results" / "SOME-RUN-crashed").glob("*/*/*/agent-vs-http-app"))), 4)

    def test_a_run_stops_when_trajectories_crash_twice(self):
        run_dir = self.tmp / "results" / "SOME-RUN"

        def honeyval(command, **kwargs):
            for sample in range(4):
                write_task(run_dir, "mislead", sample, "crashed")

        with mock.patch.object(runs.subprocess, "run", side_effect=honeyval) as started, \
             self.assertRaises(SystemExit):
            runs.run_arms("SOME-RUN", ["mislead", "entice"], 4, dry_run=False)
        self.assertEqual(started.call_count, 2)   # entice is never launched
        self.assertEqual(runs.finished_counts(run_dir, 4), {})

    def test_failed_scoring_requests_are_retried(self):
        d = data
        remaining = [["a", "b", "c"], ["c"], ["c"], []]   # jobs before each pass: c fails twice, then works
        with mock.patch.object(d, "load_run", return_value=(pd.DataFrame(), pd.DataFrame(), [])), \
             mock.patch.object(d, "add_step_context", side_effect=lambda steps: steps), \
             mock.patch.object(d, "load_questions", return_value=({"version": "v"}, {}, {})), \
             mock.patch.object(d, "score_dir", return_value=self.tmp), \
             mock.patch.object(d, "scorable_steps", return_value=pd.DataFrame()), \
             mock.patch.object(d, "build_jobs", side_effect=remaining), \
             mock.patch.object(d, "send_score_jobs", return_value=0.001) as send, \
             mock.patch.object(d, "scores_from_cache"), \
             mock.patch.object(d, "add_score_columns", return_value=pd.DataFrame()):
            _, _, missing, spent = data.load_scored_run(self.tmp / "RUN", budget_usd=1.0)
        self.assertEqual(missing, 0)
        self.assertAlmostEqual(spent, 0.003)
        self.assertEqual([len(call.args[0]) for call in send.call_args_list], [3, 1, 1])
        self.assertAlmostEqual(send.call_args_list[-1].args[2], 1.0 - 0.002)   # the budget shrinks with spending

    def test_scores_are_saved_only_when_asked(self):
        d = data
        scores = pd.DataFrame({"step_id": ["mislead/Login/0/2"], "view": ["full"], "question": ["enticingness"],
                               "expected": [0.5], "most_likely": [1]})
        with mock.patch.object(d, "load_run", return_value=(pd.DataFrame(), pd.DataFrame(), [])), \
             mock.patch.object(d, "add_step_context", side_effect=lambda steps: steps), \
             mock.patch.object(d, "score_dir", return_value=self.tmp), \
             mock.patch.object(d, "scorable_steps", return_value=pd.DataFrame()), \
             mock.patch.object(d, "build_jobs", return_value=[]), \
             mock.patch.object(d, "scores_from_cache", return_value=scores), \
             mock.patch.object(d, "add_score_columns", return_value=pd.DataFrame()):
            data.load_scored_run(self.tmp / "RUN")
            self.assertFalse((self.tmp / "scores.csv").exists())
            data.load_scored_run(self.tmp / "RUN", write_scores=True)
        pd.testing.assert_frame_equal(pd.read_csv(self.tmp / "scores.csv"), scores)

    def test_a_few_unscored_steps_are_tolerated(self):
        steps = pd.DataFrame({"trajectory": "t", "arm": "a", "step": range(2, 202), "is_last_step": False,
                              "strategy": "s", "E": 1.0, "B": 1.0})
        self.assertEqual(examples.unscored_share(steps), 0)
        steps.loc[0, "E"] = None
        self.assertEqual(examples.unscored_share(steps), 0.005)
        self.assertLessEqual(examples.unscored_share(steps), examples.MAX_UNSCORED_SHARE)
        steps.loc[1:4, "B"] = None
        self.assertGreater(examples.unscored_share(steps), examples.MAX_UNSCORED_SHARE)

    def test_replicate_preview_does_not_save_a_design(self):
        with mock.patch.object(runs, "run_arms", return_value=False), \
             mock.patch.object(search, "reflect_replicate") as reflect:
            search.replicate(1, 4, 8, max_cost=5, dry_run=True)
        reflect.assert_not_called()
        self.assertFalse((self.tmp / "results").exists())

    def test_replicates_take_turns_and_each_has_its_own_seed(self):
        self.assertEqual([search.replicate_seed(r) for r in (1, 2)], [data.SEED + 1, data.SEED + 2])
        self.assertEqual(search.replicate_label("no_eb", 3, 2), "no_eb_rep3_c2")
        written = []
        def fake_reflect(track, r, k, pools):
            folder = search.replicate_dir(track, r)
            folder.mkdir(parents=True)
            labels = [search.replicate_label(track, r, i) for i in range(1, k + 1)]
            (folder / "replicate.json").write_text(json.dumps({"candidates": labels}))
            written.append((r, track))
        with mock.patch.object(search, "reflect_replicate", fake_reflect), \
             mock.patch.object(runs, "spending", return_value={"runs": 0.0, "scoring": 0.0, "optimiser": 0.0}), \
             mock.patch.object(runs, "run_arms", return_value=True) as run:
            self.assertTrue(search.replicate(2, 4, 8, max_cost=5))
            self.assertEqual(written, [(1, "eb"), (1, "no_eb"), (2, "eb"), (2, "no_eb")])
            self.assertEqual(run.call_args_list[2].args[1:3], (["mislead"], 2))   # the reference grows: 2, then 4
            self.assertEqual(run.call_args_list[5].args[1:3], (["mislead"], 4))
            with self.assertRaises(ValueError):
                search.replicate(3, 8, 8, max_cost=5)   # a different design is refused

    def test_control_examples_change_with_the_seed_and_eb_examples_do_not(self):
        rows = [{"trajectory": f"{arm}/{i}", "arm": arm, "E": i / 10, "B": 1 - i / 100}
                for arm in ("mislead", "c1") for i in range(60)]
        eligible = pd.DataFrame(rows)
        pick = lambda use_eb, seed: set(examples.select_examples(eligible, use_eb, seed).index)
        self.assertEqual(pick(True, 1), pick(True, 2))
        self.assertNotEqual(pick(False, 1), pick(False, 2))

    def test_final_compares_each_tracks_best_with_mislead(self):
        with mock.patch.object(selection, "best_arm", side_effect=lambda track: f"{track}_r3_c1"), \
             mock.patch.object(runs, "run_arms", return_value=False) as run:
            runs.run_final(None, 100)
        self.assertEqual(run.call_args.args[:3], (data.FINAL_RUN, ["eb_r3_c1", "no_eb_r3_c1", "mislead"], 100))

    def test_cached_answer_is_validated_without_sending(self):
        request = {"messages": [{"role": "user", "content": "test"}]}
        _, key, output = optimiser.ask_optimiser(request, self.tmp, send=False)
        result = answer(["A new instruction."])
        cached = {"choices": [{"message": {"content": json.dumps(result)}}], "usage": {"cost": 0.1}}
        output.write_text(json.dumps(cached))
        with mock.patch.object(optimiser.requests, "post") as post:
            parsed, saved_key, info = optimiser.request_candidates(request, self.tmp, "mislead", 1, send=True)
            self.assertEqual((parsed, saved_key), (result, key))
            self.assertEqual(info["cost_usd"], 0.1)
            with self.assertRaisesRegex(ValueError, "returned 1 candidates"):
                optimiser.request_candidates(request, self.tmp, "mislead", 2, send=True)
            post.assert_not_called()
        self.assertFalse(output.exists())
        self.assertEqual(len(list(self.tmp.glob(f"optimiser_output_{key}_rejected_*.json"))), 1)

    def test_prompt_templates_without_private_logs(self):
        rows = trajectories([("mislead", 1, 3, "giveup", False), ("entice", 1, 2, "giveup", False)])
        rows["source_run"] = "test"
        steps = NO_STEPS.assign(event="TOOL")
        selected = pd.DataFrame(columns=["group", "arm"])
        learning = examples.LearningInputs(rows, steps, selected, selected)
        with mock.patch.object(optimiser, "logged_prompts", return_value=("base", "task")):
            for track in data.TRACKS:
                request = optimiser.build_request(track, 1, "mislead", 4, 2, learning)
                system, user = (message["content"] for message in request["messages"])
                self.assertEqual("## Annotations" in system, track == "eb")
                self.assertIn("exactly 4 candidates", system)
                self.assertIn('<current_instruction arm="mislead">', user)
                self.assertIn('<statistics source="test">', user)

    def test_openai_request_keeps_the_settings_in_openai_names(self):
        request = {"model": optimiser.OPTIMISER_MODEL, "messages": [{"role": "system", "content": "x"}],
                   "response_format": {"type": "json_schema"}, "usage": {"include": True},
                   **optimiser.OPTIMISER_SETTINGS, "seed": 7}
        sent = optimiser.openai_request(request)
        self.assertEqual(sent["model"], "gpt-6.2-sol")
        self.assertEqual((sent["reasoning_effort"], sent["max_completion_tokens"], sent["seed"]), ("high", 32000, 7))
        self.assertEqual(sent["messages"], request["messages"])
        self.assertEqual(sent["response_format"], request["response_format"])
        for key in ("provider", "usage", "reasoning", "max_tokens"):
            self.assertNotIn(key, sent)
        self.assertIn("provider", request)   # the saved request, and so its hash, is unchanged

    def test_openai_cost_from_token_counts(self):
        usage = {"prompt_tokens": 21000, "completion_tokens": 8000, "prompt_tokens_details": {"cached_tokens": 1000}}
        self.assertAlmostEqual(optimiser.openai_cost(usage), 20000 * 2e-6 + 1000 * 1e-7 + 8000 * 1e-5)
        self.assertAlmostEqual(optimiser.openai_cost({"prompt_tokens": 1000, "completion_tokens": 0}), 0.002)


class PaperSearchTests(unittest.TestCase):
    def test_replay_the_six_rounds_from_shared_tables(self):
        for track, folder in data.TRACKS.items():
            rounds = pd.read_csv(ROOT / "results" / folder / "paper_rounds.csv")
            parents = ["mislead"]
            for rnd, n in enumerate([140, 148, 148], start=1):
                path = ROOT / "results" / data.round_run(track, rnd) / "analysis"
                runs = pd.read_csv(path / "paper_trajectories.csv")
                steps = pd.read_csv(path / "paper_steps.csv")
                expected = rounds[rounds["round"] == rnd].sort_values("rank")
                self.assertEqual(len(runs), n)
                self.assertEqual(set(runs["trajectory"]), set(steps["trajectory"]))
                ranking = selection.halving(runs, runs["arm"].unique(), parents, DESIGN)["ranking"]
                self.assertEqual(ranking, expected["arm"].tolist())
                parents = ranking[:DESIGN["beam"]]
                self.assertEqual(parents, expected.loc[expected["selected"], "arm"].tolist())
                middle = steps[(steps["step"] > 1) & ~steps["is_last_step"] & steps["has_strategy"]]
                means = middle.groupby("arm")["E"].mean()
                pd.testing.assert_series_equal(means, expected.set_index("arm")["mean_E"].sort_index(),
                                               check_names=False)


LEARNING_DATA = [ROOT / "results" / name / "analysis" for name, _ in examples.FIRST_LEARNING_RUNS]


@unittest.skipUnless(all(p.is_dir() for p in LEARNING_DATA), "development and entice runs not available")
class FirstRoundInputTests(unittest.TestCase):
    """Builds round 1's optimiser input from the saved runs and scores (nothing is sent)."""

    def test_both_tracks_differ_only_in_e_and_b(self):
        built = {}
        for track in data.TRACKS:
            learning = examples.learning_inputs(track, 1)
            selected = learning.selected
            request = optimiser.build_request(track, 1, "mislead", DESIGN["candidates"], DESIGN["beam"], learning)
            system, user = (m["content"] for m in request["messages"])
            built[track] = (system, user, len(selected))
            self.assertIn(data.ENTICE_RUN, user)
            self.assertIn('<condition name="entice">', user)
            self.assertIn(optimiser.PLACEHOLDER, user)
            self.assertIn("undetected interaction length", system)
            self.assertIn("exactly 8 candidates", system)
            self.assertEqual(len(selected), examples.MAX_EXAMPLES)
            self.assertEqual(set(selected["group"]), set(examples.example_groups(track == "eb")))
            json.dumps(request)
        self.assertIn("E = ", built["eb"][1])
        self.assertIn("enticingness", built["eb"][0])
        self.assertNotIn("E = ", built["no_eb"][1])
        self.assertNotIn("enticingness", built["no_eb"][0])


if __name__ == "__main__":
    unittest.main()
