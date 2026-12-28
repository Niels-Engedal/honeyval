"""Checks prepare_run.py without network calls or real results."""

from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest import mock

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/nlp/analysis"))
import prepare_run   # noqa: E402
import study_data as data   # noqa: E402


def run_tables(arm):
    """One trajectory with one rated step."""
    trajectories = pd.DataFrame({"trajectory": [f"{arm}/Login/0"], "arm": [arm], "interaction_length": [3],
                                 "detected": [False]})
    steps = pd.DataFrame({"step_id": [f"{arm}/Login/0/2"], "strategy": ["s"], "E": [0.0], "B": [1.0]})
    return trajectories, steps


class PrepareRunTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def test_the_budget_covers_all_sources_together(self):
        loaded = [(*run_tables("a"), 0, 0.4), (*run_tables("b"), 0, 0.5), (*run_tables("c"), 0, 0.0)]
        with mock.patch.object(data, "load_scored_run", side_effect=loaded) as load:
            spent = prepare_run.prepare([(Path(run), None) for run in "abc"], self.tmp, max_cost_usd=1.0)
        budgets = [call.kwargs["budget_usd"] for call in load.call_args_list]
        for budget, expected in zip(budgets, [1.0, 0.6, 0.1]):
            self.assertAlmostEqual(budget, expected)
        self.assertAlmostEqual(spent, 0.9)

    def test_a_subset_never_replaces_the_complete_scores(self):
        path = self.tmp / "scores.csv"
        complete = pd.DataFrame({"step_id": ["mislead/Login/0/2", "entice/Login/0/2"], "view": "full",
                                 "question": "enticingness", "expected": [0.1, 0.2], "most_likely": [0, 0]})
        data.save_scores(complete, path)
        saved = path.read_bytes()
        data.save_scores(complete.iloc[:1], path)
        data.save_scores(complete.iloc[:0], path)   # e.g. no saved answers on this computer
        self.assertEqual(path.read_bytes(), saved)
        data.save_scores(complete.assign(expected=0.5), path)   # the same answers, scored again
        self.assertNotEqual(path.read_bytes(), saved)

    def test_replicate_columns(self):
        for track, record in {"eb": {"seed": 7, "created": "2026-12-13 22:14"},
                              "no_eb": {"seed": 7, "created": "2026-12-14 06:37", "api": "openai"}}.items():
            folder = self.tmp / data.REPLICATES / track / "rep_3"
            folder.mkdir(parents=True)
            (folder / "replicate.json").write_text(json.dumps(record))
        table = pd.DataFrame({"arm": ["eb_rep3_c1", "no_eb_rep3_c4", "mislead"], "interaction_length": [4, 5, 6],
                              "detected": [False, True, False]})
        with mock.patch.object(prepare_run, "RESULTS", self.tmp):
            table = prepare_run.add_replicate_columns(table)
        self.assertEqual(table["track"].tolist(), ["eb", "no_eb", "mislead"])
        self.assertEqual(table["undetected_length"].tolist(), [4, 0, 6])
        self.assertEqual(table["api"].tolist()[:2], ["openrouter", "openai"])
        self.assertEqual(table.loc[1, ["replicate", "call", "candidate", "seed"]].tolist(), ["3", "no_eb_rep3", "4", 7])
        self.assertTrue(table.loc[2, ["replicate", "call", "candidate", "seed", "api"]].isna().all())

    def test_paper_rebuild_skips_published_tables_without_logs(self):
        task = self.tmp / data.FINAL_RUN / "config/Login/0/agent-vs-http-app"
        task.mkdir(parents=True)
        (task / "task.log").touch()
        shared = self.tmp / data.round_run("eb", 1) / "analysis"
        shared.mkdir(parents=True)
        (shared / "paper_steps.csv").touch()
        with mock.patch.object(sys, "argv", ["prepare_run.py", "--paper"]), \
             mock.patch.object(prepare_run, "RESULTS", self.tmp), \
             mock.patch.object(prepare_run, "prepare", return_value=0) as prepare:
            prepare_run.main()
        run = self.tmp / data.FINAL_RUN
        prepare.assert_called_once_with([(run, None)], run / "analysis", 0)

    def test_selected_arms_need_their_own_folder(self):
        with mock.patch.object(sys, "argv", ["prepare_run.py", "RUN:mislead"]), \
             mock.patch.object(prepare_run, "prepare") as prepare, mock.patch("sys.stderr"), \
             self.assertRaises(SystemExit):
            prepare_run.main()
        prepare.assert_not_called()


if __name__ == "__main__":
    unittest.main()
