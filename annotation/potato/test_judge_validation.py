"""Regression test for exporting Potato's saved radio choices."""

import csv
import json
import tempfile
import unittest
from pathlib import Path

from judge_validation import export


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
