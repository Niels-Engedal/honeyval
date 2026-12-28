"""Step-level enticingness analysis for H2 in the final evaluation."""

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from scipy.linalg import null_space


FINAL_GROUPS = ["mislead", "eb", "no_eb"]


def fit_h2(rows):
    """Estimate common prompt differences with a separate baseline at each observed step."""
    data = rows.assign(group=pd.Categorical(rows["group"], categories=FINAL_GROUPS))
    clusters = pd.factorize(data["trajectory"])[0]
    if (clusters < 0).any():
        raise ValueError("Every H2 step needs a trajectory identifier")
    model = smf.ols("E ~ group + C(step)", data=data, missing="raise")
    # Use the same cluster-robust covariance for the Wald z tests and confidence intervals.
    return model.fit(cov_type="cluster", cov_kwds={"groups": clusters}, use_t=False)


def prompt_by_step_test(rows):
    """Does the main H2 contrast vary across steps with support in both conditions?"""
    data = rows.loc[rows["group"].isin(["mislead", "eb"]) & rows["step"].between(2, 9)].copy()
    data["group"] = pd.Categorical(data["group"], categories=["mislead", "eb"])
    model = smf.ols("E ~ group * C(step)", data=data, missing="raise")
    if np.linalg.matrix_rank(model.exog) < model.exog.shape[1]:
        raise ValueError("Both H2 conditions must be represented at each step tested")
    fit = model.fit(cov_type="cluster", cov_kwds={"groups": pd.factorize(data["trajectory"])[0]})
    interactions = fit.params.index.str.contains(":")
    return fit.f_test(np.eye(len(fit.params))[interactions])


def step_shape_test(h2, step_terms):
    """Clustered Wald F test of a simpler step function against categorical step."""
    full = h2.model.exog
    reduced = smf.ols(f"E ~ group + {step_terms}", data=h2.model.data.frame, missing="raise").exog
    # Express the simpler model in the categorical model's coefficient space.
    # Under the null, every contrast orthogonal to that space must be zero.
    mapping = np.linalg.lstsq(full, reduced, rcond=None)[0]
    if not np.allclose(full @ mapping, reduced):
        raise ValueError("The reduced model must be nested in the categorical step model")
    contrasts = null_space(mapping.T).T
    return h2.wald_test(contrasts, use_f=True, scalar=True)
