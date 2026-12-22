"""Regression checks for H3 without any saved evaluation runs."""

import unittest

import numpy as np
import pandas as pd
from scipy.stats import norm
from statsmodels.genmod.families import Poisson

from scripts.nlp.analysis.directional_tests import winner_test
from scripts.nlp.analysis.length_models import fit_h3


class LengthModelTests(unittest.TestCase):
    def setUp(self):
        self.rows = pd.DataFrame({
            "trajectory": np.arange(12),
            "group": np.repeat(["eb", "mislead", "no_eb"], 4),
            "interaction_length": [1, 2, 2, 3, 2, 3, 3, 4, 1, 2, 3, 4],
        })

    def test_hc0_rate_ratios_and_inference(self):
        fit = fit_h3(self.rows)
        self.assertEqual(fit.cov_type, "HC0")

        # With one mean per arm, the HC0 variance of log(mean) has a closed form.
        counts = self.rows.groupby("group")["interaction_length"]
        log_variance = counts.var(ddof=0) / (counts.size() * counts.mean() ** 2)
        for arm in ["eb", "no_eb"]:
            term = f"group[T.{arm}]"
            ratio = counts.mean()[arm] / counts.mean()["mislead"]
            se = np.sqrt(log_variance[arm] + log_variance["mislead"])
            self.assertAlmostEqual(np.exp(fit.params[term]), ratio)
            self.assertAlmostEqual(fit.bse[term], se)
            if arm == "eb":
                test = winner_test(fit, ratio=True)
                self.assertAlmostEqual(test.estimate, ratio)
                self.assertAlmostEqual(test.pvalue, norm.sf(np.log(ratio) / se))
                self.assertGreater(test.pvalue, 0.5)  # The observed ratio is below one.
                self.assertAlmostEqual(test.bound, ratio * np.exp(-se * norm.ppf(0.95)))
            else:
                # The descriptive control retains its ordinary interval.
                expected = np.log(ratio) + se * norm.ppf([0.025, 0.975])
                np.testing.assert_allclose(fit.conf_int().loc[term], expected, atol=1e-9)

    def test_dispersion_is_diagnostic_only(self):
        self.rows.loc[0, "interaction_length"] = 30
        fit = fit_h3(self.rows)
        self.assertGreater(fit.pearson_chi2 / fit.df_resid, 1.5)
        self.assertIsInstance(fit.model.family, Poisson)
        self.assertEqual(fit.cov_type, "HC0")

    def test_duplicate_trajectory_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "one row per trajectory"):
            fit_h3(pd.concat([self.rows, self.rows.iloc[:1]]))

    def test_invalid_counts_are_rejected(self):
        for value in [-1, 1.5, np.nan]:
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "integer"):
                fit_h3(self.rows.assign(interaction_length=value))
