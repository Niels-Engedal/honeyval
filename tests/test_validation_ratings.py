"""V1 validation must work with incomplete local data and overlapping V2 step IDs."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from annotation.potato import judge_validation as study
from annotation.potato.agreement import comparison_tables, validation_ratings


class PaperAgreementTests(unittest.TestCase):
    def test_saved_counts_match_the_shared_ratings(self):
        paired = validation_ratings()
        tables = comparison_tables(paired)
        for measure in "EB":
            for table in tables[measure].values():
                self.assertEqual(table.to_numpy().sum(), 150)
        paired["Model E"] = 2
        with self.assertRaisesRegex(ValueError, "model scores"):
            comparison_tables(paired)


class ValidationRatingsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ratings = self.root / "shared"
        self.ratings.mkdir()
        self.steps = ["mislead/Login/1/2", "entice/Login/1/2"]
        self.ids = list(map(study.item_id, self.steps))
        dirs = patch.multiple(study, REPO_ROOT=self.root, SHARED_RATINGS=self.ratings,
                              ANALYSIS_DIR=self.root / "local", original_ids=lambda: self.ids)
        dirs.start()
        self.addCleanup(dirs.stop)

    def write_scores(self, run, level):
        folder = self.root / "results" / run / "analysis/decision_model_baseten-bison-1_decision-questions-v5"
        folder.mkdir(parents=True)
        rows = [(step, "full", question, level) for step in self.steps
                for question in ("enticingness", "believability")]
        pd.DataFrame(rows, columns=["step_id", "view", "question", "most_likely"]).to_csv(
            folder / "scores.csv", index=False)

    def test_only_the_original_run_supplies_entice_scores(self):
        self.write_scores(study.DEV_RUN, 1)
        self.write_scores("NLP-LUNA-ENTICE-V2-13th-Dec", -1)
        partial = validation_ratings()
        self.assertEqual(partial["Model E"].iloc[0], 1)
        self.assertTrue(pd.isna(partial["Model E"].iloc[1]))
        self.write_scores(study.ENTICE_RUN, 2)
        self.assertEqual(validation_ratings()["Model B"].tolist(), [1, 2])

    def test_pair_by_id_and_reject_wrong_or_incomplete_sheets(self):
        path = self.ratings / "human_ratings_150_B.csv"
        sheet = pd.DataFrame({"Item": self.ids[::-1], "Human E": [2, -1], "Human B": [0, 1]})
        sheet.to_csv(path, index=False)
        paired = validation_ratings()
        self.assertEqual(paired["B E"].tolist(), [-1, 2])
        self.assertTrue(paired["A E"].isna().all())
        for field, value in [("Item", "wrong"), ("Item", self.ids[0]), ("Human E", 3), ("Human B", None)]:
            with self.subTest(field=field, value=value):
                bad = sheet.copy()
                bad.loc[0, field] = value
                bad.to_csv(path, index=False)
                with self.assertRaises(ValueError):
                    validation_ratings()
