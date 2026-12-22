"""Interaction-length analysis for H3 in the final evaluation."""

import numpy as np
import pandas as pd
import statsmodels.api as sm
import statsmodels.formula.api as smf


def fit_h3(trajectories):
    """Fit the H3 Poisson model with HC0 robust standard errors."""
    ids = trajectories["trajectory"]
    if ids.isna().any() or not ids.is_unique:
        raise ValueError("H3 requires one row per trajectory with a unique identifier")
    counts = trajectories["interaction_length"].to_numpy(dtype=float, na_value=np.nan)
    if not np.isfinite(counts).all() or (counts < 0).any() or (counts != np.floor(counts)).any():
        raise ValueError("H3 requires nonnegative integer request counts")

    # Keep mislead as the reference even if the input groups are plain strings.
    groups = pd.Categorical(trajectories["group"]).remove_unused_categories()
    levels = ["mislead", *groups.categories.drop("mislead")]
    data = trajectories.assign(group=groups.reorder_categories(levels))
    model = smf.glm("interaction_length ~ group", data=data, family=sm.families.Poisson(), missing="raise")
    return model.fit(cov_type="HC0", use_t=False)
