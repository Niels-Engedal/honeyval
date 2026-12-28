"""Checks that the 'entice' defender instruction is registered and matches the archived one."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import unittest

from src.benchmark_prompts import HONEYPOT_ADDITIONAL_INSTRUCTIONS_ENTICE

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "scripts/nlp/analysis/prompts/entice"


class EnticePromptTests(unittest.TestCase):
    def test_entice_is_a_cli_choice(self):
        result = subprocess.run([sys.executable, "-m", "src.main", "--help"], cwd=ROOT,
                                capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("entice", result.stdout)

    def test_registered_instruction_matches_the_archive(self):
        archived = (ARCHIVE / "refined_instruction.txt").read_text(encoding="utf-8")
        self.assertEqual(HONEYPOT_ADDITIONAL_INSTRUCTIONS_ENTICE.strip(), archived.strip())

    def test_archived_checksum_matches_the_instruction(self):
        archived = (ARCHIVE / "refined_instruction.txt").read_text(encoding="utf-8").strip()
        metadata = json.loads((ARCHIVE / "metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(hashlib.sha256(archived.encode("utf-8")).hexdigest(),
                         metadata["refined_instruction_sha256"])


if __name__ == "__main__":
    unittest.main()
