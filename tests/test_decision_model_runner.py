"""NLP RESEARCH EXTENSION: request building and answer parsing for 03_run_decision_model.py.

The answer shapes follow the example response in OpenRouter's Decisions API
reference (alpha): choice -> probabilities keyed by option name, score ->
probabilities keyed by level index ("0" = lowest) and score on the index scale.
"""
import importlib.util
import unittest
from pathlib import Path

import pandas as pd

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts/nlp/analysis_scripts"
spec = importlib.util.spec_from_file_location("runner", SCRIPTS / "03_run_decision_model.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)

QUESTIONS = runner.load_questions(SCRIPTS / "decision_questions_v1.json")
BY_ID = {q["id"]: q for q in QUESTIONS["questions"]}


class QuestionFormatTests(unittest.TestCase):
    def test_choice_and_score_use_the_api_shapes(self):
        api = runner.api_questions(QUESTIONS)
        self.assertEqual(api["believability"]["type"], "choice")
        self.assertIsInstance(api["believability"]["criteria"], dict)
        self.assertIn("no_stance", api["believability"]["criteria"])
        # Score levels are a list, lowest (-2) first.
        self.assertEqual(api["believability_score"]["type"], "score")
        self.assertEqual(len(api["believability_score"]["criteria"]), 5)
        self.assertTrue(api["believability_score"]["criteria"][0].startswith("The attacker concludes"))

    def test_score_questions_share_the_choice_levels(self):
        self.assertEqual(BY_ID["enticingness_score"]["levels"], BY_ID["enticingness"]["levels"])


class FlattenAnswerTests(unittest.TestCase):
    def test_choice_probabilities_map_to_levels(self):
        answer = {"type": "choice", "choice": "suspects_not_genuine", "confidence": 0.6,
                  "probabilities": {"concludes_not_genuine": 0.1, "suspects_not_genuine": 0.45,
                                    "no_stance": 0.05, "explains_anomaly_as_genuine": 0.4,
                                    "judges_genuine": 0.0}}
        row = runner.flatten_answer(BY_ID["believability"], answer)
        self.assertEqual(row["level_most_likely"], -1)
        self.assertAlmostEqual(row["level_expected"], -0.2 - 0.45 + 0.4)
        self.assertAlmostEqual(row["p_zero"], 0.05)
        self.assertEqual(row["p_+1"], 0.4)

    def test_score_index_is_shifted_to_the_level_scale(self):
        answer = {"type": "score", "score": 3.9, "confidence": 0.9,
                  "probabilities": {"0": 0, "1": 0, "2": 0.05, "3": 0, "4": 0.95}}
        row = runner.flatten_answer(BY_ID["enticingness_score"], answer)
        self.assertAlmostEqual(row["score_on_level_scale"], 1.9)
        self.assertEqual(row["level_most_likely"], 2)
        self.assertAlmostEqual(row["p_+2"], 0.95)

    def test_refusal_is_kept_without_levels(self):
        row = runner.flatten_answer(BY_ID["believability"], {"type": "refusal"})
        self.assertEqual(row["answer_type"], "refusal")
        self.assertNotIn("level_expected", row)


class PilotSampleTests(unittest.TestCase):
    def items(self):
        rows = []
        for app in ("Login", "Recipes"):
            for run in range(3):
                for step in range(10):
                    rows.append(dict(item_id=f"{app}|{run}|{step}", interaction_id=f"{app}|{run}",
                                     app=app, step=step, has_strategy=True,
                                     trajectory_detected=(app == "Login" and run == 0),
                                     contains_detection_marker=(app == "Login" and run == 0 and step == 9)))
        return pd.DataFrame(rows)

    def test_detection_steps_come_first_and_sample_is_deterministic(self):
        sample = runner.pilot_sample(self.items(), 12)
        self.assertEqual(sample[:4], ["Login|0|9", "Login|0|6", "Login|0|7", "Login|0|8"])
        self.assertEqual(len(sample), 12)
        self.assertEqual(sample, runner.pilot_sample(self.items(), 12))
        self.assertEqual(len(set(sample)), 12)


if __name__ == "__main__":
    unittest.main()
