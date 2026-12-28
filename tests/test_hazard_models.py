"""Regression checks for the paper's H1 and H1b models, independent of saved runs."""

import unittest

import numpy as np
import pandas as pd
from scipy.interpolate import CubicSpline
from scipy.stats import norm

from scripts.nlp.analysis.directional_tests import hazard_test
from scripts.nlp.analysis.hazard_models import (
    TIME_TERM, check_next_events, e_design, fit_h1, fit_h1b,
    hazard_checks, hazard_model, mean_e_contrast,
)


class HazardModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(42)
        lengths = rng.integers(3, 12, size=120)
        trajectory = np.repeat(np.arange(len(lengths)), lengths)
        step = np.concatenate([np.arange(2, n + 2) for n in lengths])
        cls.rows = pd.DataFrame({
            "trajectory": trajectory,
            "step": step,
            "group": pd.Categorical.from_codes(trajectory % 3, ["mislead", "eb", "no_eb"]),
            "E": rng.normal(size=len(step)),
            "B": rng.uniform(size=len(step)),
            "gives_up_next": (step == lengths[trajectory] + 1).astype(int),
        })
        cls.fit, cls.knots = fit_h1(cls.rows)
        cls.success_rows = cls.rows.drop(columns="group").rename(columns={"gives_up_next": "succeeds_next"})
        cls.success, _ = fit_h1b(cls.success_rows)

    def test_primary_fit(self):
        self.assertEqual(len(self.fit.params), 9)
        self.assertEqual(self.fit.cov_type, "cluster")
        np.testing.assert_array_equal(self.fit.cov_kwds["groups"], self.rows["trajectory"])
        for column in ("B", "step"):
            expected = np.percentile(self.rows[column], [10, 50, 90])
            np.testing.assert_allclose(self.knots[column], expected)

    def test_centring_preserves_fit_and_average_contrast(self):
        for fit in (self.fit, self.success):
            with self.subTest(outcome=fit.model.endog_names):
                rows = fit.model.data.frame
                uncentred = hazard_model(fit.model.formula.replace(TIME_TERM, "E:step"), rows)
                np.testing.assert_allclose(fit.predict(), uncentred.predict(), atol=1e-10)
                at_mean = uncentred.t_test(f"E + {rows.step.mean()} * E:step = 0")
                self.assertAlmostEqual(fit.params["E"], at_mean.effect.item())
                self.assertAlmostEqual(fit.bse["E"], at_mean.sd.item())
                self.assertAlmostEqual(fit.pvalues["E"], at_mean.pvalue.item())
                self.assertAlmostEqual(fit.params[TIME_TERM], uncentred.params["E:step"])
                centred = mean_e_contrast(fit)
                original = mean_e_contrast(uncentred)
                np.testing.assert_allclose(centred.effect, original.effect)
                np.testing.assert_allclose(centred.conf_int(), original.conf_int())
                self.assertAlmostEqual(centred.pvalue.item(), original.pvalue.item())

    def test_h1_contrast_equals_scaled_linear_coefficient(self):
        contrast = mean_e_contrast(self.fit)
        self.assertAlmostEqual(contrast.effect.item(), 0.1 * self.fit.params["E"])
        np.testing.assert_allclose(contrast.conf_int()[0], 0.1 * self.fit.conf_int().loc["E"])
        result = hazard_test(contrast, alternative="less")
        self.assertAlmostEqual(result.pvalue, norm.cdf(self.fit.tvalues["E"]))
        self.assertAlmostEqual(result.bound, np.exp(contrast.conf_int(alpha=0.10)[0, 1]))

    def test_h1b_contrast_includes_e_curvature_in_estimate_and_uncertainty(self):
        fit, rows = self.success, self.success_rows
        high, low = rows.E + 0.05, rows.E - 0.05
        expected = (fit.predict(rows.assign(E=high), which="linear")
                    - fit.predict(rows.assign(E=low), which="linear")).mean()
        weights = (e_design(fit, high) - e_design(fit, low)).mean(axis=0)
        se = np.sqrt(weights @ fit.cov_params().to_numpy() @ weights)
        contrast = mean_e_contrast(fit)
        self.assertAlmostEqual(contrast.effect.item(), expected)
        self.assertAlmostEqual(contrast.sd.item(), se)
        result = hazard_test(contrast, alternative="greater")
        self.assertAlmostEqual(result.pvalue, norm.sf(expected / se))
        self.assertAlmostEqual(result.bound, np.exp(expected - norm.ppf(0.95) * se))
        self.assertNotAlmostEqual(result.pvalue, norm.sf(fit.tvalues["E"]))

    def test_new_steps_use_training_mean_and_figure_design_updates_interaction(self):
        for fit in (self.fit, self.success):
            rows = fit.model.data.frame
            grid = rows.iloc[:2].assign(step=[2, 3], E=0.0, B=0.5)
            delta = fit.predict(grid.assign(E=1), which="linear") - fit.predict(grid, which="linear")
            # At fixed B and the same E interval, only the interaction changes the contrast over time.
            self.assertAlmostEqual(delta.iloc[1] - delta.iloc[0], fit.params[TIME_TERM])
            if fit is self.fit:
                slope = fit.params["E"] + fit.params[TIME_TERM] * (grid.step - rows.step.mean())
                np.testing.assert_allclose(delta, slope)
            for e in (-0.3, 0.0, 0.4):
                linear = e_design(fit, e) @ fit.params.to_numpy()
                np.testing.assert_allclose(linear, fit.predict(rows.assign(E=e), which="linear"))

    def test_natural_cubic_interpolation_and_linear_tails(self):
        # Reconstruct each fitted curve from its values at the knots. Predictions
        # on new rows must use the training knots, even outside the boundaries.
        for column, knots in self.knots.items():
            def predict(values):
                grid = self.rows.iloc[:len(values)].assign(step=4, B=0.5, E=0, group="mislead")
                grid[column] = values
                return self.fit.predict(grid, which="linear")

            curve = CubicSpline(knots, predict(knots), bc_type="natural")
            width = knots[-1] - knots[0]
            x = np.linspace(knots[0] - width, knots[-1] + width, 51)
            clipped = np.clip(x, knots[0], knots[-1])
            expected = curve(clipped) + curve(clipped, 1) * (x - clipped)
            np.testing.assert_allclose(predict(x), expected, atol=1e-9)

    def test_tied_knots_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "step needs three distinct"):
            fit_h1(self.rows.assign(step=2))

    def test_h1b_single_condition_and_sample_knots(self):
        rows = self.success_rows
        subset = rows[rows.step <= 6]
        success, knots = fit_h1b(subset)
        self.assertEqual(set(knots), {"E", "step"})
        for column in knots:
            np.testing.assert_allclose(knots[column], np.percentile(subset[column], [10, 50, 90]))
        self.assertEqual(len(success.params), 7)
        self.assertIn("B", success.params)
        self.assertNotIn("cr(B,", success.model.formula)
        self.assertNotIn("group", success.model.formula)
        index = success.model.exog_names.index(TIME_TERM)
        np.testing.assert_allclose(success.model.exog[:, index], subset.E * (subset.step - subset.step.mean()))
        self.assertEqual(success.model.endog_names, "succeeds_next")
        self.assertEqual(success.cov_type, "cluster")

    def test_same_four_checks_for_both_outcomes(self):
        for fit in (self.fit, self.success):
            with self.subTest(outcome=fit.model.endog_names):
                shapes = hazard_checks(fit)
                self.assertEqual(set(shapes), {"E", "B", "step", "E × step"})
                for check in shapes.values():
                    self.assertEqual(check.df_denom, 1)
                    self.assertTrue(np.isfinite(check.pvalue))

    def test_outcome_alignment_within_trajectory(self):
        rows = pd.DataFrame({
            "trajectory": ["a", "b", "a", "b"], "step": [1, 1, 2, 2],
            "event": ["TOOL", "TOOL", "SUCCESS", "GIVEUP"],
            "is_last_step": [False, False, True, True],
            "next_event": ["SUCCESS", "GIVEUP", None, None],
        })
        check_next_events(rows)
        rows.loc[0, "next_event"] = "GIVEUP"
        with self.assertRaisesRegex(ValueError, "next_event"):
            check_next_events(rows)
