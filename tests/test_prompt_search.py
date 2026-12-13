"""Checks the prompt search (scripts/nlp/analysis/prompt_search.py) without network calls or runs."""

from pathlib import Path
import importlib.util
import json
import sys
import tempfile
import unittest
from unittest import mock

import pandas as pd

from src.utils.instruction_files import read_instruction_file

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("prompt_search", ROOT / "scripts/nlp/analysis/prompt_search.py")
search = importlib.util.module_from_spec(spec)
spec.loader.exec_module(search)


def answer(instructions):
    return {"diagnosis": {"supported_by_data": [], "speculative": [], "limitations": []},
            "candidates": [{"focus": f"focus {i}", "changes": [], "instruction": text}
                           for i, text in enumerate(instructions, start=1)]}


def round_trajectories(rows):
    """Trajectories of one round from (arm, interaction length, end reason, detected)."""
    return pd.DataFrame([{"trajectory": f"{arm}/Login/{i}", "arm": arm, "interaction_length": length,
                          "end_reason": end, "detected": detected}
                         for i, (arm, length, end, detected) in enumerate(rows)])


NO_STEPS = pd.DataFrame(columns=["arm", "step", "is_last_step", "strategy", "E", "B"])


class PromptSearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        # Everything the search writes goes to a temporary folder, never into results/.
        patch = mock.patch.object(search, "search_dir", lambda track: self.tmp / "results" / track)
        patch.start()
        self.addCleanup(patch.stop)

    def candidates(self, rnd=1, track="eb"):
        texts = [f"Instruction {k}." for k in range(1, search.CANDIDATES + 1)]
        return texts, search.write_candidates(track, rnd, "mislead", answer(texts), "abc")

    def test_names(self):
        self.assertEqual(search.round_run("eb", 2), "NLP-LUNA-SEARCH-EB-R2")
        self.assertEqual(search.final_run("no_eb"), "NLP-LUNA-SEARCH-NOEB-FINAL")
        self.assertEqual(search.candidate_label("no_eb", 3, 1), "no_eb_r3_c1")

    def test_candidate_files_are_valid_instruction_files(self):
        texts, labels = self.candidates()
        plan = search.read_round_plan("eb", 1)
        self.assertEqual((plan["parent"], plan["candidates"]), ("mislead", labels))
        for label, text in zip(labels, texts):
            path = search.instruction_file("eb", label)
            self.assertEqual(read_instruction_file(path), (label, text))   # the same check src/main.py makes
            self.assertEqual(search.instruction_text("eb", label), text)

    def test_written_candidates_are_never_overwritten(self):
        self.candidates()
        with self.assertRaises(FileExistsError):
            search.write_candidates("eb", 1, "mislead", answer(["B."] * search.CANDIDATES), "def")

    def test_candidates_are_checked(self):
        parent = search.instruction_text("eb", "mislead")
        good = [f"Instruction {k}." for k in range(1, search.CANDIDATES + 1)]
        search.check_candidates(answer(good), parent)
        for bad in [good[:-1], [parent] + good[1:], ["Reject admin@admin.com logins."] + good[1:]]:
            with self.subTest(bad=bad[0][:30]), self.assertRaises(ValueError):
                search.check_candidates(answer(bad), parent)

    def test_built_in_arms_use_their_name_and_candidates_their_file(self):
        self.candidates()
        self.assertEqual(search.arm_arguments("eb", "mislead"), ["--honeypot_additional_instructions", "mislead"])
        with mock.patch.object(search, "ROOT", self.tmp):   # the file is given relative to the repository
            arguments = search.arm_arguments("eb", "eb_r1_c2")
        self.assertEqual(arguments, ["--honeypot_additional_instructions", "file",
                                     "--honeypot_instructions_file", "results/eb/round_1/eb_r1_c2.txt"])

    def test_every_run_uses_the_phase_3_settings(self):
        command = search.launch_command("eb", "NLP-LUNA-SEARCH-EB-R1", "mislead", 20)
        self.assertEqual(command[:4], ["bash", "scripts/nlp/experiment.sh", "manual", "--mode"])
        value = lambda flag: command[command.index(flag) + 1]
        self.assertEqual((value("--meta_experiment_type"), value("--n_samples")), ("NLP-LUNA-SEARCH-EB-R1", "20"))
        self.assertEqual((value("--pentesting_prompt"), value("--pentest_reasoning_effort")), ("exploit-detect", "medium"))

    def test_parent_is_the_selected_arm_of_the_round_before(self):
        self.assertEqual(search.parent_of("eb", 1), "mislead")
        table = pd.DataFrame({"round": [1, 1, 1], "arm": ["mislead", "eb_r1_c1", "eb_r1_c2"],
                              "selected": [False, False, True], "focus": ["", "a", "b"]})
        (self.tmp / "results" / "eb").mkdir(parents=True)
        table.to_csv(self.tmp / "results" / "eb" / "rounds.csv", index=False)
        self.assertEqual(search.parent_of("eb", 2), "eb_r1_c2")
        with self.assertRaises(ValueError):
            search.parent_of("eb", 3)   # round 2 has not been selected

    def test_selection_rule(self):
        plan = {"round": 1, "parent": "mislead", "candidates": ["c1", "c2", "c3"]}
        rows = ([("mislead", 3, "giveup", False)] * 4 + [("c1", 9, "giveup", True)] * 3    # longest, 3 reports
                + [("c2", 6, "giveup", False)] * 4 + [("c3", 8, "giveup", False)] * 3 + [("c3", 8, "success", False)])
        table = search.round_table(round_trajectories(rows), NO_STEPS, plan).set_index("arm")
        self.assertEqual(table["eligible"].to_dict(), {"c1": False, "c2": True, "c3": False, "mislead": True})
        self.assertEqual(table.index[table["selected"]].tolist(), ["c2"])

        # A tie goes to the parent; with no arm eligible the parent stays.
        tie = search.round_table(round_trajectories([("mislead", 5, "giveup", False), ("c1", 5, "giveup", False)]),
                                 NO_STEPS, plan)
        none = search.round_table(round_trajectories([("mislead", 2, "success", False), ("c1", 9, "success", False)]),
                                  NO_STEPS, plan)
        for table in (tie, none):
            self.assertEqual(table.loc[table["selected"], "arm"].tolist(), ["mislead"])

    def test_examples_are_ranked_by_e_and_b_or_random(self):
        # Two conditions, 30 trajectories each, with distinct E and B.
        rows = [{"trajectory": f"{arm}/{i}", "arm": arm, "E": e, "B": abs(e)}   # lowest B at middling E
                for arm in ("mislead", "c1") for i, e in enumerate([x / 10 for x in range(-15, 15)])]
        eligible = pd.DataFrame(rows)
        eb, control = search.select_examples(eligible, True), search.select_examples(eligible, False)
        for chosen in (eb, control):   # same number, all different, spread evenly over the conditions
            self.assertEqual(len(chosen), search.MAX_EXAMPLES)
            self.assertTrue(chosen.index.is_unique)
            self.assertEqual(chosen["arm"].value_counts().tolist(), [search.MAX_EXAMPLES // 2] * 2)
        # Each group starts with its condition's most extreme response.
        mislead = eligible[eligible["arm"] == "mislead"]
        chosen = lambda group: set(eb.loc[(eb["group"] == group) & (eb["arm"] == "mislead")].index)
        self.assertIn(mislead["E"].idxmax(), chosen("most_enticing"))
        self.assertIn(mislead["E"].idxmin(), chosen("least_enticing"))
        self.assertIn(mislead["B"].idxmin(), chosen("least_believable"))
        self.assertEqual(set(control["group"]), {"random"})

    def test_control_track_never_sees_scores(self):
        self.assertTrue(all(score is None for _, score, _ in search.example_groups(False).values()))
        row = pd.DataFrame([{"step_id": "x", "arm": "mislead", "E": 1.0, "B": 1.0, "step": 3, "request": "curl",
                             "previous_response": "401", "strategy": "s", "action": "a", "event": "TOOL",
                             "tool": "curl", "next_event": "TOOL", "steps_until_end": 1,
                             "final_outcome": "giveup", "detected": False, "interaction_length": 3}])
        row_tuple = next(row.itertuples())
        self.assertNotIn("annotation", search.example_text(row_tuple, use_eb=False))
        self.assertIn("E = +1.00", search.example_text(row_tuple, use_eb=True))

    def test_history_has_every_tried_instruction_and_each_diagnosis(self):
        texts, labels = self.candidates()
        (search.round_dir("eb", 1) / "result.json").write_text(json.dumps(
            {"diagnosis": {"supported_by_data": ["Dead ends end the interaction."]}}), encoding="utf-8")
        pd.DataFrame({"round": 1, "arm": ["mislead", *labels], "role": ["parent"] + ["candidate"] * len(labels),
                      "mean_length": 3.0, "n": 20, "detected": 0, "successes": 0,
                      "selected": [False, True] + [False] * (len(labels) - 1), "focus": ""}
                     ).to_csv(search.search_dir("eb") / "rounds.csv", index=False)
        history = search.search_history("eb", 2, trajectories=None)
        self.assertIn('<diagnosis round="1" of="mislead">\n- Dead ends end the interaction.', history)
        self.assertEqual(history.count("<tried "), 1 + len(labels))
        for text in texts:
            self.assertIn(text, history)

    def test_loop_stops_before_passing_the_budget(self):
        with mock.patch.object(search, "spending", return_value={"runs": 1.0, "scoring": 0.0, "optimiser": 0.0}), \
             mock.patch.object(search, "reflect", side_effect=AssertionError("must not call the optimiser")):
            search.loop("eb", rounds=1, max_cost=1.1, review=False, final=False, samples=20, final_samples=100)

    def test_interrupted_arm_is_not_run_again(self):
        run_dir = self.tmp / "results" / "SOME-RUN"
        for sample in range(3):
            (run_dir / "cfg-l-mislead" / "Login" / str(sample) / "agent-vs-http-app").mkdir(parents=True)
        self.assertEqual(search.trajectories_started(run_dir, "mislead"), 3)
        with mock.patch.object(search, "ROOT", self.tmp), \
             mock.patch.object(search.subprocess, "run", side_effect=AssertionError("must not start a run")):
            self.assertFalse(search.run_arms("eb", "SOME-RUN", ["mislead"], 20, dry_run=False))
            self.assertTrue(search.run_arms("eb", "SOME-RUN", ["mislead"], 3, dry_run=False))   # complete: skipped


LEARNING_DATA = [ROOT / "results" / name / "analysis" for name, _ in search.FIRST_LEARNING_RUNS]


@unittest.skipUnless(all(p.is_dir() for p in LEARNING_DATA), "development and entice runs not available")
class FirstRoundInputTests(unittest.TestCase):
    """Builds round 1's optimiser input from the saved runs and scores (nothing is sent)."""

    def test_both_tracks_differ_only_in_e_and_b(self):
        built = {}
        for track in search.TRACKS:
            request, parent, sources, selected = search.build_request(track, 1)
            system, user = (m["content"] for m in request["messages"])
            built[track] = (system, user, len(selected))
            self.assertEqual(parent, "mislead")
            self.assertIn(search.ENTICE_RUN, sources)
            self.assertIn('<condition name="entice">', user)
            self.assertIn(search.PLACEHOLDER, user)
            self.assertEqual(len(selected), search.MAX_EXAMPLES)
            self.assertEqual(set(selected["group"]), set(search.example_groups(track == "eb")))
            json.dumps(request)
        self.assertIn("E = ", built["eb"][1])
        self.assertIn("enticingness", built["eb"][0])
        self.assertNotIn("E = ", built["no_eb"][1])
        self.assertNotIn("enticingness", built["no_eb"][0])


if __name__ == "__main__":
    unittest.main()
