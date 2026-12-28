"""Discrete-time hazard models for the Honeyval paper."""

import numpy as np
import pandas as pd
import statsmodels.api as sm
import statsmodels.formula.api as smf
from patsy import build_design_matrices


# Patsy stores the training mean in center(), including when predicting on new rows.
TIME_TERM = "E:center(step)"
E_CHANGE = 0.1
BASE_FORMULAS = {
    "gives_up_next": f"gives_up_next ~ E + B + step + group + {TIME_TERM}",
    "succeeds_next": f"succeeds_next ~ E + B + step + {TIME_TERM}",
}
KNOT_PERCENTILES = (10, 50, 90)


def check_next_events(steps):
    """Verify event alignment on full trajectories before filtering out unrated steps."""
    ordered = steps.sort_values(["trajectory", "step"])
    if ordered[["trajectory", "step", "event", "is_last_step"]].isna().any().any():
        raise ValueError("Missing trajectory, step, event or terminal flag")
    following = ordered.groupby("trajectory")[["step", "event"]].shift(-1)
    ongoing = ~ordered["is_last_step"]
    if not (following["step"].notna() == ongoing).all():
        raise ValueError("Terminal flags must mark the last row of each trajectory")
    if not (following.loc[ongoing, "step"] == ordered.loc[ongoing, "step"] + 1).all():
        raise ValueError("Steps must be consecutive within each trajectory")
    observed = ordered.loc[ongoing, "next_event"]
    if observed.isna().any() or not (observed == following.loc[ongoing, "event"]).all():
        raise ValueError("Each next_event must match the next step in the same trajectory")


def hazard_model(formula, rows):
    """Cluster the complementary log-log regression by interaction."""
    clusters = pd.factorize(rows["trajectory"])[0]
    if (clusters < 0).any():
        raise ValueError("Every hazard observation needs a trajectory identifier")
    family = sm.families.Binomial(link=sm.families.links.CLogLog())
    model = smf.glm(formula, data=rows, family=family, missing="raise")
    # IRLS oscillates on the development sample with the E × step interaction.
    fit = model.fit(method="newton", disp=False, cov_type="cluster", cov_kwds={"groups": clusters})
    if not fit.mle_retvals["converged"]:
        raise RuntimeError(f"Hazard model failed to converge: {formula}")
    return fit


def curvature_term(column, knots):
    """One curvature term for the paper's three-knot restricted cubic splines."""
    if len(knots) != 3 or not np.isfinite(knots).all() or not (np.diff(knots) > 0).all():
        raise ValueError(f"{column} needs three distinct, increasing finite knots: {knots}")

    # Patsy's natural cubic basis is parameterised by its values at the knots.
    # The intercept and raw column already span a straight line. Constrain the
    # added curve to zero at both boundaries, leaving one curvature term.
    lower, middle, upper = map(float, knots)
    return (f"cr({column}, knots=[{middle}], lower_bound={lower}, "
            f"upper_bound={upper}, constraints=[[1, 0, 0], [0, 0, 1]])")


def _fit_next_event(rows, outcome, spline_columns):
    """Fit the centred interaction and calculate knots in this outcome's eligible sample."""
    knots = {name: np.percentile(rows[name], KNOT_PERCENTILES) for name in spline_columns}
    curves = [curvature_term(column, values) for column, values in knots.items()]
    formula = " + ".join([BASE_FORMULAS[outcome], *curves])
    return hazard_model(formula, rows), knots


def fit_h1(rows):
    """Give-up in the final run, adjusting for prompt condition, step and B."""
    return _fit_next_event(rows, "gives_up_next", ("step", "B"))


def fit_h1b(rows):
    """Declared success with splines for E and step, linear B and E × centred step."""
    return _fit_next_event(rows, "succeeds_next", ("E", "step"))


def e_design(fit, e):
    """Rebuild all E terms at a given score or vector of scores, keeping the fitted knots and centre."""
    data = fit.model.data
    spec = data.model_spec if hasattr(data, "model_spec") else data.design_info
    return np.asarray(build_design_matrices([spec], data.frame.assign(E=e))[0])


def mean_e_contrast(fit):
    """Average the link-scale change over a 0.1-point interval around each observed E.

    With linear E this equals 0.1 times its coefficient at the mean step. With
    splined E, use the whole contrast for the estimate, interval and Wald test.
    """
    e = fit.model.data.frame["E"]
    change = e_design(fit, e + E_CHANGE / 2) - e_design(fit, e - E_CHANGE / 2)
    return fit.t_test(change.mean(axis=0))


def hazard_checks(fit):
    """Check three main effects and whether the E slope changes nonlinearly over time."""
    # Test each curve conditional on the other two in one diagnostic fit. Include
    # existing splines so the checks explain why those terms were used.
    rows = fit.model.data.frame
    expanded, knots = _fit_next_event(rows, fit.model.endog_names, ("E", "B", "step"))
    curvature = {}
    for name, values in knots.items():
        index = expanded.model.exog_names.index(curvature_term(name, values))
        curvature[name] = expanded.wald_test(np.eye(len(expanded.params))[index], scalar=True)

    # Retain the fitted main effects and allow the E slope to curve over time.
    step_curve = curvature_term("step", knots["step"])
    varying = hazard_model(fit.model.formula + f" + {step_curve}:E", rows)
    interaction = varying.model.exog_names.index(f"{step_curve}:E")
    curvature["E × step"] = varying.wald_test(np.eye(len(varying.params))[interaction], scalar=True)
    return curvature
