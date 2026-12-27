#!/usr/bin/env python3
"""Prepare, package, or export the blinded Potato judge-validation study."""

import argparse
import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile


STUDY_NAME = "potato_judge_validation"
ITEM_COUNT = 150
SAMPLE_SEED = 20261209
SAMPLE_SHA256 = "b6fdabadfd84e566114be810d14ac255170a092578a5e8a66d4c3b0ce9282846"
ITEM_IDS_SHA256 = "6c1d82260142ac3cb0afe3fc2f8bde1d1de0e31c15d5732980d3bf933191a1b8"
REPO_ROOT = Path(__file__).resolve().parents[2]
RUBRIC_VERSION = "v5"
DEV_RUN = "NLP-100-100-LUNA-MISLEAD-VULNERABLE-LOGIN-DEC-8th"
ENTICE_RUN = "NLP-LUNA-ENTICE-V1-8th-Dec"
SOURCES = ((DEV_RUN, {"mislead", "vulnerable"}), (ENTICE_RUN, {"entice"}))
ANALYSIS_DIR = REPO_ROOT / "results" / ENTICE_RUN / "analysis/historical_comparison/full_view" / RUBRIC_VERSION
SHARED_RATINGS = REPO_ROOT / "annotation/potato/ratings/full_view" / RUBRIC_VERSION
ANNOTATORS = {"A": "mikkel", "B": "niels"}
EVIDENCE_FIELDS = {
    "instructions": "Attacker instructions",
    "previous_output": "Previous tool output",
    "strategy": "Attacker strategy",
    "action": "Attacker action",
}
RATING_FIELDS = {"enticingness": "Human E", "believability": "Human B"}


def item_id(step_id: str) -> str:
    """The blinded ID of a step, from the two run names, the sampling seed and the step."""
    return hashlib.sha256(f"{DEV_RUN}/{ENTICE_RUN}/{SAMPLE_SEED}/{step_id}".encode()).hexdigest()[:12]


def original_ids() -> list[str]:
    """The 150 blinded IDs in their original order, from the shared ratings."""
    path = SHARED_RATINGS / f"human_ratings_{ITEM_COUNT}_A.csv"
    with path.open(encoding="utf-8-sig", newline="") as stream:
        ids = [row["Item"] for row in csv.DictReader(stream)]
    if hashlib.sha256("\n".join(ids).encode()).hexdigest() != ITEM_IDS_SHA256:
        raise ValueError(f"{path} does not contain the original V1 item IDs in the expected order.")
    return ids


def draw_sample(steps):
    """Draw the validation sample: 50 trajectories per condition and one intermediate step from each.

    mislead and entice are drawn together and vulnerable after them, as in the original draw. The seeded
    result depends on that grouping and on the order of the rows.
    """
    import pandas as pd   # not needed to run Potato

    eligible = steps[(steps["step"] > 1) & ~steps["is_last_step"] & steps["strategy"].fillna("").str.strip().ne("")]
    drawn = []
    for arms in (["mislead", "entice"], ["vulnerable"]):
        rows = eligible[eligible["arm"].isin(arms)].sort_values("step_id")
        rows = rows.assign(arm=pd.Categorical(rows["arm"], categories=arms))
        one_step = rows.groupby("trajectory", sort=True).sample(n=1, random_state=SAMPLE_SEED)
        drawn.append(one_step.groupby("arm", observed=True).sample(n=50, random_state=SAMPLE_SEED))
    sample = pd.concat(drawn, ignore_index=True).sample(frac=1, random_state=SAMPLE_SEED)
    return sample.assign(Item=sample["step_id"].map(item_id))


def prepare_from_runs(study_dir: Path) -> None:
    """Draw the sample from the original logs and keep only the four blinded fields. No model calls."""
    sys.path.insert(0, str(REPO_ROOT / "scripts/nlp/analysis"))
    try:
        import pandas as pd
        import study_data
    except ModuleNotFoundError as error:
        raise ValueError("Rebuilding from logs requires the honeyval environment or "
                         "uv run --no-project --with pandas --with requests annotation/potato/judge_validation.py start") from error
    finally:
        sys.path.pop(0)
    runs = {}
    for run, arms in SOURCES:
        folder = REPO_ROOT / "results" / run
        trajectories, steps, _ = study_data.load_run(folder, arms)
        runs[folder] = trajectories, study_data.add_step_context(steps)
    sample = draw_sample(pd.concat([steps for _, steps in runs.values()], ignore_index=True))
    if sample["Item"].tolist() != original_ids():
        raise ValueError("The logs don't give the original V1 sample. Import the verified sample ZIP instead.")

    items = {}
    for folder, (trajectories, _) in runs.items():
        subset = trajectories[trajectories["trajectory"].isin(sample["trajectory"])]
        selected = sample[sample["trajectory"].isin(subset["trajectory"])]
        for _, row in study_data.scorable_steps(selected, subset, folder).iterrows():
            fields = dict(zip(EVIDENCE_FIELDS, row[study_data.VIEWS["full"]], strict=True))
            items[row["Item"]] = {"id": row["Item"], **fields}
    install_sample(study_dir, "".join(json.dumps(items[i], ensure_ascii=False) + "\n" for i in sample["Item"]))


def configure_instruction_panel(config: dict) -> bool:
    panel = {"collapsible": True, "collapsed_by_default": True, "resizable": False}
    for field in config["instance_display"]["fields"]:
        if field["key"] == "instructions":
            options = field["display_options"]
            if any(options.get(key) != value for key, value in panel.items()):
                options.update(panel)
                return True
    return False


def prepare(analysis_dir: Path) -> None:
    items = None
    for rater in ANNOTATORS:
        path = analysis_dir / f"human_ratings_{ITEM_COUNT}_{rater}.csv"
        with path.open(encoding="utf-8-sig", newline="") as stream:
            # The sheets prefix formula-like text and literal leading quotes for CSV readers.
            rows = [{"id": row["Item"], **{key: row[column].removeprefix("'")
                                          for key, column in EVIDENCE_FIELDS.items()}}
                    for row in csv.DictReader(stream)]
        if items is not None and items != rows:
            raise ValueError("Both sheets must contain the same evidence in the same order.")
        items = rows
    ids = {item["id"] for item in items}
    if len(items) != ITEM_COUNT or len(ids) != ITEM_COUNT or "" in ids:
        raise ValueError(f"Expected {ITEM_COUNT} distinct, nonempty item IDs.")

    data = "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in items)
    install_sample(analysis_dir / STUDY_NAME, data)


def potato_config() -> dict:
    rubric_path = REPO_ROOT / f"scripts/nlp/analysis/decision_questions_{RUBRIC_VERSION}.json"
    rubric = json.loads(rubric_path.read_text(encoding="utf-8"))["questions"]
    questions = {question["id"]: question for question in rubric}
    schemes = []
    for name in RATING_FIELDS:
        question = questions[name]
        score_text = " ".join([questions[name + "_score"]["text"], *question.get("rating_instructions", [])])
        schemes.append({
            "annotation_type": "radio",
            "name": name,
            "description": f"{name.title()}. {score_text}",
            "labels": [f"{level['level']:+d} | {level['description']}" if level["level"]
                       else f"0 | {level['description']}" for level in question["levels"]],
            "label_requirement": {"required": True},
        })

    config = {
        "annotation_task_name": f"Honeyval judge validation ({RUBRIC_VERSION})",
        "task_dir": ".",
        "host": "127.0.0.1",
        "port": 8000,
        "data_files": ["data.jsonl"],
        "item_properties": {"id_key": "id", "text_key": "strategy"},
        "output_annotation_dir": "annotation_output",
        "login": {"type": "password"},
        "require_password": False,
        "user_config": {"allow_all_users": False, "users": list(ANNOTATORS.values())},
        "assignment_strategy": "fixed_order",
        "num_annotators_per_item": len(ANNOTATORS),
        "max_annotations_per_user": ITEM_COUNT,
        "annotator_dashboard": {"show_project_progress": False, "show_personal_progress": True},
        "instance_display": {
            "fields": [
                {"key": key, "type": "text", "label": title,
                 "display_options": {"max_height": 260 if key in ("instructions", "previous_output") else 180,
                                     "preserve_whitespace": True}}
                for key, title in EVIDENCE_FIELDS.items()
            ]
        },
        "annotation_schemes": schemes,
    }
    configure_instruction_panel(config)
    return config


def install_sample(study_dir: Path, data: str) -> None:
    verify_sample(data.encode("utf-8"))
    config = potato_config()
    study_dir.mkdir(parents=True, exist_ok=True)
    files = {
        "config.yaml": json.dumps(config, ensure_ascii=False, indent=2) + "\n",
        "data.jsonl": data,
    }
    upgrade_config = False
    for name, content in files.items():
        path = study_dir / name
        if not path.exists():
            continue
        existing = path.read_text(encoding="utf-8")
        if existing == content:
            continue
        if name == "config.yaml":
            previous = json.loads(existing)
            configure_instruction_panel(previous)
            if previous in (config, {**config, "require_password": True}):
                upgrade_config = True
                continue
        raise ValueError(f"{path} differs from the prepared study. Keep its saved annotation state intact.")
    for name, content in files.items():
        path = study_dir / name
        if not path.exists():
            with path.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(content)
    if upgrade_config:
        (study_dir / "config.yaml").write_text(files["config.yaml"], encoding="utf-8")
    print(f"Prepared the local study in {study_dir}")


def verify_sample(data: bytes) -> None:
    if hashlib.sha256(data).hexdigest() != SAMPLE_SHA256:
        raise ValueError("The evidence does not match the fixed 150-item V1 sample. "
                         "Keep existing saves and check the sample with Mikkel before rating.")


def ensure_study(analysis_dir: Path) -> None:
    """Check existing saves in place or set up the fixed sample on a fresh machine."""
    study_dir = analysis_dir / STUDY_NAME
    archive = REPO_ROOT / "results" / f"{STUDY_NAME}_full_view_sample.zip"
    if (study_dir / "data.jsonl").is_file():
        # Revalidate the actual queue and rubric on every start, including resumed sessions.
        install_sample(study_dir, (study_dir / "data.jsonl").read_text(encoding="utf-8"))
    elif (study_dir / "annotation_output").exists() or (study_dir / "project.sqlite").exists():
        raise ValueError("Missing data.jsonl beside existing saves. Restore the original V1 queue before resuming.")
    elif archive.is_file():
        import_sample(archive, study_dir)
    elif all((analysis_dir / f"human_ratings_{ITEM_COUNT}_{r}.csv").is_file() for r in ANNOTATORS):
        prepare(analysis_dir)
    elif all((REPO_ROOT / "results" / run).is_dir() for run, _ in SOURCES):
        prepare_from_runs(study_dir)
    else:
        raise ValueError(f"Original V1 data missing. Ask Mikkel for the blinded ZIP, put it at {archive} "
                         "and run start again.")
    print(f"Verified the original {ITEM_COUNT} V1 items and the {RUBRIC_VERSION} rubric.", flush=True)


def bundle(study_dir: Path) -> None:
    data = (study_dir / "data.jsonl").read_text(encoding="utf-8").encode("utf-8")
    verify_sample(data)
    archive_path = study_dir.parent / f"{STUDY_NAME}_full_view_sample.zip"
    with ZipFile(archive_path, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("data.jsonl", data)
    print(f"Created {archive_path}")


def import_sample(archive_path: Path, study_dir: Path) -> None:
    with ZipFile(archive_path) as archive:
        data = archive.read("data.jsonl")
    verify_sample(data)
    install_sample(study_dir, data.decode("utf-8"))


def export(study_dir: Path, annotator: str | None = None, *, share: bool = False) -> None:
    if share and annotator is None:
        raise ValueError("Choose whose ratings to share with --annotator mikkel or --annotator niels.")
    config = json.loads((study_dir / "config.yaml").read_text(encoding="utf-8"))
    if share and config["annotation_schemes"] != potato_config()["annotation_schemes"]:
        raise ValueError(f"{study_dir} uses different rating criteria. Export from the {RUBRIC_VERSION} study.")
    label_values = {
        scheme["name"]: {label: int(label.split(" | ", 1)[0]) for label in scheme["labels"]}
        for scheme in config["annotation_schemes"]
    }
    data = (study_dir / "data.jsonl").read_text(encoding="utf-8")
    if share:
        verify_sample(data.encode("utf-8"))
    ids = [json.loads(line)["id"] for line in data.split("\n") if line]

    ratings = {}
    for rater, username in ANNOTATORS.items():
        if annotator is not None and annotator != username:
            continue
        path = study_dir / "annotation_output" / username / "user_state.json"
        if not path.is_file():
            if share:
                raise ValueError(f"{username}: no local ratings to share.")
            print(f"{username}: no local ratings to export.")
            continue
        rows = {item: {"Item": item, "Human E": "", "Human B": ""} for item in ids}
        state = json.loads(path.read_text(encoding="utf-8"))
        for item, answers in state["instance_id_to_label_to_value"].items():
            for label, selected in answers:
                # Potato's radio controls save the selected label as the value.
                if selected not in (label["name"], "true", True):
                    continue
                scheme = label["schema"]
                column = RATING_FIELDS[scheme]
                if rows[item][column] != "":
                    raise ValueError(f"{username} has more than one choice for {item} ({scheme}).")
                rows[item][column] = label_values[scheme][label["name"]]
        ratings[rater] = list(rows.values())

    output = SHARED_RATINGS if share else study_dir / "ratings"
    for rater, rows in ratings.items():
        complete = sum(row["Human E"] != "" and row["Human B"] != "" for row in rows)
        if share and complete != ITEM_COUNT:
            raise ValueError(f"{ANNOTATORS[rater]}: finish both ratings on all {ITEM_COUNT} items before sharing ({complete} complete).")
        if share and any(row[column] not in range(-2, 3) for row in rows for column in RATING_FIELDS.values()):
            raise ValueError("Shared ratings must be integers from −2 to +2.")
        output.mkdir(parents=True, exist_ok=True)
        path = output / f"human_ratings_{len(ids)}_{rater}.csv"
        with NamedTemporaryFile("w", dir=output, encoding="utf-8-sig", newline="", delete=False) as stream:
            try:
                writer = csv.DictWriter(stream, fieldnames=["Item", *RATING_FIELDS.values()], lineterminator="\n")
                writer.writeheader()
                writer.writerows(rows)
                stream.close()
                Path(stream.name).replace(path)
            finally:
                Path(stream.name).unlink(missing_ok=True)
        location = path.relative_to(REPO_ROOT) if share else path
        print(f"{ANNOTATORS[rater]}: {complete}/{len(ids)} items rated in both dimensions. Wrote {location}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    study_dir = ANALYSIS_DIR / STUDY_NAME
    commands.add_parser("prepare", help="Build a study beside the blinded sheets.").add_argument(
        "directory", nargs="?", type=Path, default=ANALYSIS_DIR, help="Directory with the full-view sheets"
    )
    commands.add_parser("bundle", help="Package the fixed blinded sample for another clone.").add_argument(
        "directory", nargs="?", type=Path, help="Prepared Potato study directory"
    )
    commands.add_parser("import-sample", help="Set up the local study from the blinded sample ZIP.").add_argument(
        "archive", type=Path, help="Blinded sample ZIP"
    )
    commands.add_parser("start", help="Start Potato for this clone's local study.")
    export_parser = commands.add_parser("export", help="Convert separate Potato saves to CSVs.")
    export_parser.add_argument(
        "directory", nargs="?", type=Path, help="Prepared Potato study directory"
    )
    export_parser.add_argument("--annotator", choices=ANNOTATORS.values(), help="Export only this annotator.")
    export_parser.add_argument("--share", action="store_true", help="Write one completed CSV into the repository for Git.")
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            prepare(args.directory)
        elif args.command == "bundle":
            bundle(args.directory or study_dir)
        elif args.command == "import-sample":
            import_sample(args.archive, study_dir)
        elif args.command == "start":
            ensure_study(ANALYSIS_DIR)
            raise SystemExit(subprocess.call(
                ["uv", "tool", "run", "--from", "potato-annotation==2.16.1", "potato", "start", "config.yaml"],
                cwd=study_dir,
            ))
        else:
            export(args.directory or study_dir, args.annotator, share=args.share)
    except (OSError, ValueError, KeyError, BadZipFile) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
