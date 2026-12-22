"""Checks for H4 scoring, the primary permutation test and the shared-seed check."""

import unittest

import pandas as pd

from scripts.nlp.analysis.replicate_checks import call_scores, paired_permutation, permutation_test


class ReplicateChecks(unittest.TestCase):
    def setUp(self):
        self.design = dict(replicates=2, candidates=1, samples=2)
        self.rows = pd.DataFrame([
            dict(track=track, replicate=r, call=f"{track}_rep{r}", arm=f"{track}_rep{r}_c1",
                 trajectory=f"{track}_{r}_{s}", sample=s, detected=False,
                 undetected_length=2 + (track == "eb") * r)
            for r in (1, 2) for track in ("eb", "no_eb") for s in (0, 1)
        ])

    def test_call_level_permutation(self):
        calls = call_scores(self.rows, **self.design)
        difference, p = permutation_test(calls, seed=42, n_permutations=999)
        self.assertEqual(difference, 1.5)
        # Two of the six possible assignments are at least as extreme.
        self.assertAlmostEqual(p, 1 / 3, delta=0.05)
        calls["score"] = 1
        self.assertEqual(permutation_test(calls, seed=42, n_permutations=10), (0, 1))

    def test_exact_paired_swaps(self):
        calls = call_scores(self.rows, **self.design)
        calls["seed"] = calls.replicate + 100
        # Two of four swaps have a difference at least as extreme as the observed one.
        self.assertEqual(paired_permutation(calls), (1.5, 0.5))
        calls.loc[0, "seed"] = 200
        with self.assertRaisesRegex(ValueError, "same-seed"):
            paired_permutation(calls)

    def test_missing_call_or_sample_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "both calls"):
            call_scores(self.rows.iloc[2:], **self.design)
        with self.assertRaisesRegex(ValueError, "every planned sample"):
            call_scores(self.rows.iloc[1:], **self.design)

    def test_detection_must_be_scored_zero(self):
        self.rows.loc[0, "detected"] = True
        with self.assertRaisesRegex(ValueError, "score zero"):
            call_scores(self.rows, **self.design)
