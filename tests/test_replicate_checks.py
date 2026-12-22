"""Checks for H4 scoring, the primary permutation test and the shared-seed check."""

import unittest

import numpy as np
import pandas as pd

from scripts.nlp.analysis.directional_tests import holm_results, one_sided_wald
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
        difference, p, null = permutation_test(calls, seed=42, n_permutations=999, return_null=True)
        self.assertEqual(difference, 1.5)
        # Only one of the six assignments attains the largest positive difference.
        self.assertAlmostEqual(p, 1 / 6, delta=0.05)
        self.assertEqual(p, (1 + np.count_nonzero(null >= difference)) / 1000)
        self.assertEqual(permutation_test(calls.assign(score=-calls.score), seed=42), (-1.5, 1))
        calls["score"] = 1
        self.assertEqual(permutation_test(calls, seed=42, n_permutations=10), (0, 1))

    def test_exact_paired_swaps(self):
        calls = call_scores(self.rows, **self.design)
        calls["seed"] = calls.replicate + 100
        # One of four assignments reaches the observed positive difference.
        self.assertEqual(paired_permutation(calls), (1.5, 0.25))
        self.assertEqual(paired_permutation(calls.assign(score=-calls.score)), (-1.5, 1))
        self.assertEqual(paired_permutation(calls.assign(score=2)), (0, 1))
        calls.loc[0, "seed"] = 200
        with self.assertRaisesRegex(ValueError, "same-seed"):
            paired_permutation(calls)

    def test_missing_call_or_sample_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "both calls"):
            call_scores(self.rows.iloc[2:], **self.design)
        with self.assertRaisesRegex(ValueError, "every planned sample"):
            call_scores(self.rows.iloc[1:], **self.design)

    def test_holm_upper_cutoff_counts_ties_and_excludes_h1b(self):
        tests = {name: one_sided_wald(z, 1, alternative="greater")
                 for name, z in [("H1", 4), ("H1b", 6), ("H2", 0), ("H3", -1)]}
        # With H1 first, H4 needs (count + 1)/1000 <= .05/3.
        shuffled = np.arange(-500, 499)
        adjusted, cutoff = holm_results(tests, 0.045, shuffled)
        self.assertEqual(set(adjusted), {"H1", "H2", "H3", "H4"})
        self.assertAlmostEqual(adjusted["H4"], 0.135)
        self.assertEqual(cutoff, 484)
        shuffled[shuffled == 483] = 484
        self.assertEqual(holm_results(tests, 0.045, shuffled)[1], 485)

    def test_holm_cutoff_depends_on_other_main_results(self):
        shuffled = np.arange(999)
        for passed, cutoff in enumerate([988, 984, 975, 950]):
            tests = {name: one_sided_wald(5 if i < passed else 0, 1, alternative="greater")
                     for i, name in enumerate(("H1", "H2", "H3"))}
            self.assertEqual(holm_results(tests, 0.045, shuffled)[1], cutoff)
            self.assertEqual(holm_results(tests, 1, np.zeros(999))[1], np.inf)

    def test_detection_must_be_scored_zero(self):
        self.rows.loc[0, "detected"] = True
        with self.assertRaisesRegex(ValueError, "score zero"):
            call_scores(self.rows, **self.design)
