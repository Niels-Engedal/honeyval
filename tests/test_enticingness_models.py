"""Regression checks for H2 without any saved evaluation runs."""

import unittest

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from scipy.stats import norm

from scripts.nlp.analysis.directional_tests import winner_test
from scripts.nlp.analysis.enticingness_models import fit_h2, prompt_by_step_test, step_shape_test
from scripts.nlp.analysis.hazard_models import curvature_term


class EnticingnessModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(42)
        # Balanced trajectories make the adjusted prompt contrasts easy to verify.
        trajectory = np.repeat(np.arange(90), 6)
        step = np.tile(np.arange(2, 8), 90)
        cls.rows = pd.DataFrame({
            "trajectory": [f"run-{i}" for i in trajectory],
            "group": np.array(["eb", "no_eb", "mislead"])[trajectory % 3],
            "step": step,
            "E": (0.2 * (trajectory % 3 == 0) - 0.6 * (step >= 4)
                  + rng.normal(0, 0.1, 90)[trajectory] + rng.normal(0, 0.2, len(step))),
        })
        cls.fit = fit_h2(cls.rows)

    def test_prompt_contrasts_and_step_means(self):
        means = self.rows.groupby("group")["E"].mean()
        for group in ("eb", "no_eb"):
            self.assertAlmostEqual(self.fit.params[f"group[T.{group}]"], means[group] - means["mislead"])
        np.testing.assert_allclose(self.fit.resid.groupby(self.rows.step).mean(), 0, atol=1e-12)
        self.assertEqual(len(self.fit.params), 8)  # intercept, two prompts and five step indicators
        self.assertEqual(self.fit.cov_type, "cluster")
        self.assertFalse(self.fit.use_t)
        np.testing.assert_array_equal(self.fit.cov_kwds["groups"], np.repeat(np.arange(90), 6))

    def test_step_shape_checks(self):
        # An alternative parameterisation adds an indicator for each non-anchor step.
        # Jointly testing these indicators gives the same test as restricting the full fit.
        for anchors in ([2, 7], [2, 4, 7]):
            terms = "step"
            if len(anchors) == 3:
                terms += " + " + curvature_term("step", anchors)
            test = step_shape_test(self.fit, terms)
            extra = self.rows.step.where(~self.rows.step.isin(anchors), 2)
            model = smf.ols(f"E ~ group + {terms} + C(extra)", self.rows.assign(extra=extra))
            fit = model.fit(cov_type="cluster", cov_kwds={"groups": self.rows.trajectory})
            indicators = fit.params.index.str.startswith("C(extra)")
            expected = fit.f_test(np.eye(len(fit.params))[indicators])
            self.assertEqual(test.df_num, 6 - len(anchors))
            self.assertEqual(test.df_denom, 89)
            self.assertAlmostEqual(test.statistic, expected.fvalue)

    def test_increase_at_the_trajectory_clustered_standard_error(self):
        test = winner_test(self.fit)
        b, se = self.fit.params["group[T.eb]"], self.fit.bse["group[T.eb]"]
        self.assertAlmostEqual(test.pvalue, norm.sf(b / se))
        self.assertAlmostEqual(test.bound, b - norm.ppf(0.95) * se)

    def test_missing_trajectory_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "trajectory identifier"):
            fit_h2(self.rows.assign(trajectory=None))

    def test_interaction_check_uses_only_the_main_contrast(self):
        test = prompt_by_step_test(self.rows)
        self.assertEqual(test.df_num, 5)  # six observed steps
        self.assertEqual(test.df_denom, 59)  # 60 trajectories in the two primary arms
        missing = self.rows[(self.rows.group != "eb") | (self.rows.step != 4)]
        with self.assertRaisesRegex(ValueError, "represented"):
            prompt_by_step_test(missing)
