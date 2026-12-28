"""Regression tests for the validation sample and the export of Potato's saved choices."""

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import judge_validation as study
from judge_validation import export


RUNS = [study.REPO_ROOT / "results" / run for run, _ in study.SOURCES]


@unittest.skipUnless(all(run.is_dir() for run in RUNS), "original V1 runs not available")
class SampleTests(unittest.TestCase):
    def test_the_draw_gives_the_original_items_in_order(self):
        with patch.object(sys, "path", [str(study.REPO_ROOT / "scripts/nlp/analysis"), *sys.path]):
            import pandas as pd
            import study_data
        steps = [study_data.add_step_context(study_data.load_run(run, arms)[1])
                 for run, (_, arms) in zip(RUNS, study.SOURCES)]
        sample = study.draw_sample(pd.concat(steps, ignore_index=True))
        self.assertEqual(sample["Item"].tolist(), study.original_ids())
        self.assertEqual(sample["arm"].value_counts().to_dict(), {"mislead": 50, "vulnerable": 50, "entice": 50})
        self.assertTrue(sample["trajectory"].is_unique)

    def test_rebuilding_from_the_logs_gives_the_rated_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            study.prepare_from_runs(Path(directory))   # checks the evidence against the fixed checksum
            self.assertTrue((Path(directory) / "data.jsonl").is_file())


class StudyTests(unittest.TestCase):
    def test_shared_id_order_is_the_fixed_v1_sample(self):
        ids = study.original_ids()
        self.assertEqual(len(set(ids)), 150)
        self.assertEqual(len(ids), 150)

    def test_start_rejects_other_samples_and_preserves_saves(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            queue = root / study.STUDY_NAME
            queue.mkdir()
            state = queue / "annotation_output/niels/user_state.json"
            state.parent.mkdir(parents=True)
            state.write_text("existing work")
            with self.assertRaisesRegex(ValueError, "existing saves"):
                study.ensure_study(root)
            (queue / "data.jsonl").write_text('{"id":"other"}\n')
            with self.assertRaisesRegex(ValueError, "V1 sample"):
                study.ensure_study(root)
            self.assertEqual(state.read_text(), "existing work")

    def test_start_checks_the_rubric_even_when_the_queue_exists(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(study, "verify_sample") as verify:
            root = Path(directory)
            queue = root / study.STUDY_NAME
            queue.mkdir()
            (queue / "data.jsonl").write_text("sample")
            config = study.potato_config()
            config["annotation_schemes"][0]["labels"] = ["old rubric"]
            (queue / "config.yaml").write_text(json.dumps(config))
            with self.assertRaisesRegex(ValueError, "config.yaml"):
                study.ensure_study(root)
            verify.assert_called_once_with(b"sample")


class ExportTests(unittest.TestCase):
    def test_radio_values_saved_by_the_browser(self):
        with tempfile.TemporaryDirectory() as directory:
            study = Path(directory)
            user_dir = study / "annotation_output" / "mikkel"
            user_dir.mkdir(parents=True)
            labels = {"enticingness": "+1 | Existing belief confirmed", "believability": "0 | No stance"}
            config = {"annotation_schemes": [{"name": name, "labels": [label]} for name, label in labels.items()]}
            (study / "config.yaml").write_text(json.dumps(config), encoding="utf-8")
            (study / "data.jsonl").write_text('{"id": "item-1"}\n', encoding="utf-8")
            choices = [[{"schema": name, "name": label}, label] for name, label in labels.items()]
            state = {"instance_id_to_label_to_value": {"item-1": choices}}
            (user_dir / "user_state.json").write_text(json.dumps(state), encoding="utf-8")

            export(study, "mikkel")

            with (study / "ratings/human_ratings_1_A.csv").open(encoding="utf-8-sig", newline="") as stream:
                self.assertEqual(list(csv.DictReader(stream)), [{"Item": "item-1", "Human E": "1", "Human B": "0"}])
