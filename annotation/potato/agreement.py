"""Read the original V1 human-validation sample for the paper, offline."""

import pandas as pd

from . import judge_validation as study


LEVELS = [-2, -1, 0, 1, 2]
MODEL_QUESTIONS = {"enticingness": "Model E", "believability": "Model B"}


def validation_ratings():
    """Align the humans and the model by blinded ID, even on a clone without a private key."""
    ids = pd.Index(study.original_ids(), name="Item")
    paired = pd.DataFrame(index=ids)
    for rater in study.ANNOTATORS:
        filename = f"human_ratings_{study.ITEM_COUNT}_{rater}.csv"
        paths = [study.SHARED_RATINGS / filename,
                 study.ANALYSIS_DIR / study.STUDY_NAME / "ratings" / filename]
        path = next((p for p in paths if p.is_file()), None)
        if path is None:
            paired[[f"{rater} E", f"{rater} B"]] = float("nan")
            continue
        sheet = pd.read_csv(path, dtype={"Item": str}).set_index("Item")
        if not sheet.index.is_unique or set(sheet.index) != set(ids):
            raise ValueError(f"{path} must cover the original 150 V1 items exactly once.")
        values = sheet[["Human E", "Human B"]]
        if path == paths[0] and values.isna().any().any():
            raise ValueError(f"Incomplete shared ratings in {path}")
        paired[[f"{rater} E", f"{rater} B"]] = values.reindex(ids)

    # V1 and V2 reuse step IDs for different evidence. Read each arm only from its original run.
    # Recreate the blinded IDs with the original seed, without publishing the private step key.
    paired[list(MODEL_QUESTIONS.values())] = float("nan")
    for run, arms in study.SOURCES:
        path = (study.REPO_ROOT / "results" / run / "analysis" /
                "decision_model_baseten-bison-1_decision-questions-v5" / "scores.csv")
        if not path.is_file():
            continue
        scores = pd.read_csv(path)
        selected = scores.loc[
            scores["view"].eq("full") & scores["question"].isin(MODEL_QUESTIONS)
            & scores["step_id"].str.split("/").str[0].isin(arms)
        ]
        model = selected.pivot(index="step_id", columns="question", values="most_likely")
        model.index = model.index.map(study.item_id)
        paired.update(model.rename(columns=MODEL_QUESTIONS))

    if not (paired.isna() | paired.isin(LEVELS)).all().all():
        raise ValueError("Validation ratings must be integers from −2 to +2.")
    return paired


def agreement_table(first, second):
    """Rows are the first rater's levels, columns the second's."""
    return pd.crosstab(first, second).reindex(index=LEVELS, columns=LEVELS, fill_value=0)


def comparison_tables(paired):
    """Check the S3 counts against the human sheets and any complete local V1 model scores."""
    counts = pd.read_csv(study.SHARED_RATINGS / "model_counts.csv")
    counts = counts.set_index(["measure", "rater", "human"]).sort_index()
    counts.columns = counts.columns.astype(int)
    tables = {}
    for measure in "EB":
        a, b, model = (paired[f"{who} {measure}"] for who in ("A", "B", "Model"))
        if a.isna().any() or b.isna().any():
            raise ValueError("Both human rating sheets must be complete.")
        comparisons = {"A vs B": agreement_table(a, b)}
        for rater, human in [("A", a), ("B", b)]:
            table = counts.loc[(measure, rater)].loc[LEVELS, LEVELS]
            if not table.sum(axis=1).eq(human.value_counts().reindex(LEVELS, fill_value=0)).all():
                raise ValueError(f"{measure}: S3 counts disagree with annotator {rater}.")
            # A partial cache can account for at most the recorded count in each cell.
            if (agreement_table(human, model) > table).any().any():
                raise ValueError(f"{measure}: S3 counts disagree with the original V1 model scores.")
            comparisons[f"{rater} vs model"] = table
        first, second = comparisons["A vs model"], comparisons["B vs model"]
        if not first.sum().equals(second.sum()):
            raise ValueError(f"{measure}: model totals differ between annotators.")
        comparisons["Humans vs model"] = (first + second) / 2
        tables[measure] = comparisons
    return tables
