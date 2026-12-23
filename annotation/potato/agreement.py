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
