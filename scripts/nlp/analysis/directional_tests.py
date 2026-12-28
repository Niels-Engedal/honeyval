"""One-sided inference for the paper. Model fits and omnibus diagnostics are unchanged."""

from dataclasses import dataclass

import numpy as np
from scipy.stats import norm
from statsmodels.stats.multitest import multipletests


ALPHA = 0.05
WINNER = "group[T.eb]"
MAIN_TESTS = ("H1", "H2", "H3", "H4")


@dataclass(frozen=True)
class WaldResult:
    estimate: float
    bound: float
    alternative: str
    pvalue: float


def one_sided_wald(estimate, se, *, alternative, ratio=False):
    """Use a signed normal statistic and a marginal 95% bound on the same side."""
    if alternative not in ("less", "greater"):
        raise ValueError("Expected 'less' or 'greater'")
    if not np.isfinite(estimate) or not np.isfinite(se) or se <= 0:
        raise ValueError("Expected a finite estimate and a positive finite standard error")
    sign = 1 if alternative == "greater" else -1
    p = norm.sf(sign * estimate / se)
    bound = estimate - sign * norm.isf(ALPHA) * se
    if ratio:
        estimate, bound = np.exp([estimate, bound])
    return WaldResult(float(estimate), float(bound), alternative, float(p))


def hazard_test(contrast, *, alternative):
    """Test the full average E contrast, including the E spline for H1b."""
    return one_sided_wald(contrast.effect.item(), contrast.sd.item(), alternative=alternative, ratio=True)


def winner_test(fit, *, ratio=False):
    """H2 and H3 both predict an increase relative to mislead."""
    return one_sided_wald(fit.params[WINNER], fit.bse[WINNER], alternative="greater", ratio=ratio)


def holm_results(tests, h4_p, shuffled):
    """Adjust the four main tests and invert the same procedure for the H4 plot."""
    raw = [tests[h].pvalue for h in MAIN_TESTS[:-1]]
    adjusted = multipletests([*raw, h4_p], alpha=ALPHA, method="holm")[1]

    # Count ties inclusively and apply the same plus-one rule as the permutation test.
    values, counts = np.unique(shuffled, return_counts=True)
    tail_p = (np.cumsum(counts[::-1])[::-1] + 1) / (len(shuffled) + 1)
    # Put H4 last to find how many other tests can pass before it. The next
    # Holm threshold is the largest p at which H4 would still be rejected.
    passed = multipletests([*raw, 1.0], alpha=ALPHA, method="holm")[0].sum()
    threshold = ALPHA / (len(MAIN_TESTS) - passed)
    passing = values[tail_p <= threshold]
    cutoff = passing[0] if passing.size else np.inf
    return dict(zip(MAIN_TESTS, adjusted)), cutoff
