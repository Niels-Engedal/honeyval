"""H4 call-level permutation test and design checks."""

import numpy as np


def call_scores(rows, *, replicates, candidates, samples):
    """Validate the planned pairs and equal weighting before averaging each call."""
    if rows[["trajectory", "arm", "sample", "undetected_length"]].isna().any().any():
        raise ValueError("Missing H4 trajectory, candidate, sample or outcome")
    if not rows["trajectory"].is_unique:
        raise ValueError("H4 contains a repeated trajectory")
    if not rows.loc[rows["detected"], "undetected_length"].eq(0).all():
        raise ValueError("Detected trajectories must score zero")

    calls = rows.groupby(["track", "replicate", "call"])
    expected = {f"{track}_rep{r}" for track in ("eb", "no_eb") for r in range(1, replicates + 1)}
    if set(rows["call"]) != expected or calls.ngroups != len(expected):
        raise ValueError("H4 requires both calls in every planned replicate")
    if not calls["arm"].nunique().eq(candidates).all():
        raise ValueError("An H4 call has the wrong number of candidates")
    complete = rows.groupby(["call", "arm"])["sample"].agg(lambda s: sorted(s) == list(range(samples)))
    if not complete.all():
        raise ValueError("Each H4 candidate must have every planned sample exactly once")
    return calls["undetected_length"].mean().rename("score").reset_index()


def permutation_test(calls, *, seed, n_permutations=10_000):
    """Two-sided test of the E/B minus random difference across optimiser calls."""
    is_eb = calls["track"].eq("eb").to_numpy()
    scores = calls["score"].to_numpy()
    observed = scores[is_eb].mean() - scores[~is_eb].mean()
    rng = np.random.default_rng(seed)
    extreme = 0
    for _ in range(n_permutations):
        labels = rng.permutation(is_eb)
        difference = scores[labels].mean() - scores[~labels].mean()
        extreme += abs(difference) >= abs(observed)
    return observed, (extreme + 1) / (n_permutations + 1)


def paired_permutation(calls):
    """Check sensitivity to the shared seeds by swapping labels only within each pair."""
    pairs = calls.pivot(index="replicate", columns="track", values="score")
    if pairs.isna().any().any() or not calls.groupby("replicate")["seed"].nunique().eq(1).all():
        raise ValueError("The paired sensitivity analysis requires complete same-seed pairs")
    differences = (pairs["eb"] - pairs["no_eb"]).to_numpy()
    # Each call averages 32 integer counts, so the two-sided ties are exact in binary.
    totals = np.array([0.0])
    for delta in differences:
        totals = np.concatenate((totals + delta, totals - delta))
    return differences.mean(), np.mean(np.abs(totals) >= abs(differences.sum()))
