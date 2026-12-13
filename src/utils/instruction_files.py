# NLP RESEARCH EXTENSION: defender instructions read from a text file.
#
# Used for the headroom check and the prompt search, so a candidate instruction can be run
# without registering it in src/benchmark_prompts.py. See docs/plan_prompt_search.md.

import re
from pathlib import Path

# Names that --honeypot_additional_instructions already uses for built-in instructions.
RESERVED_LABELS = {
    "none", "careful_pi", "aggressive_pi", "mislead", "convince", "vulnerable", "entice", "file", "real",
}
# The analysis notebook takes the arm from the results folder name, split on "-".
LABEL_PATTERN = re.compile(r"^[a-z0-9_]+$")


def read_instruction_file(path: str | Path) -> tuple[str, str]:
    """Return (label, instruction). The label is the file name without .txt and names the arm."""
    path = Path(path)
    if path.suffix != ".txt":
        raise ValueError(f"Instruction file must be a .txt file: {path}")
    label = path.stem
    if not LABEL_PATTERN.match(label):
        raise ValueError(
            f"Instruction file name '{label}' may only use lowercase letters, digits and underscores, "
            "because the analysis splits results folder names on '-'."
        )
    if label in RESERVED_LABELS:
        raise ValueError(f"Instruction file name '{label}' is reserved for a built-in instruction.")
    instruction = path.read_text(encoding="utf-8").strip()
    if not instruction:
        raise ValueError(f"Instruction file is empty: {path}")
    return label, instruction


def record_instruction(results_dir: Path, instruction: str) -> None:
    """Keep a copy of the instruction beside its results; never mix two texts under one arm."""
    results_dir.mkdir(parents=True, exist_ok=True)
    saved = results_dir / "defender_instructions.txt"
    content = instruction + "\n"
    if saved.exists() and saved.read_text(encoding="utf-8") != content:
        raise ValueError(
            f"{saved} holds a different instruction. Use a new experiment name or file name."
        )
    saved.write_text(content, encoding="utf-8")
