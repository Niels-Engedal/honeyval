"""Checks that the 'entice' defender instruction is registered and matches the saved rewrite."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import unittest

from src.benchmark_prompts import HONEYPOT_ADDITIONAL_INSTRUCTIONS_ENTICE

ROOT = Path(__file__).resolve().parents[1]
# Written by Part 5 of scripts/nlp/analysis/honeyval_study.ipynb.
APPROVED = sorted(ROOT.glob("results/*/analysis/rewrite/entice/approved_instruction.txt"))


class EnticePromptTests(unittest.TestCase):
    def test_entice_is_a_cli_choice(self):
        result = subprocess.run([sys.executable, "-m", "src.main", "--help"], cwd=ROOT,
                                capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("entice", result.stdout)

    @unittest.skipUnless(HONEYPOT_ADDITIONAL_INSTRUCTIONS_ENTICE.strip(), "entice not registered yet")
    def test_entice_matches_the_approved_instruction(self):
        if not APPROVED:
            self.skipTest("no approved instruction in results/ on this machine")
        self.assertEqual(len(APPROVED), 1, f"several approved instructions: {APPROVED}")
        saved = APPROVED[0].read_text()
        self.assertEqual(HONEYPOT_ADDITIONAL_INSTRUCTIONS_ENTICE.strip(), saved.strip())
        metadata = json.loads((APPROVED[0].parent / "metadata.json").read_text())
        self.assertEqual(metadata["review_status"], "approved")
        self.assertEqual(hashlib.sha256(saved.encode("utf-8")).hexdigest(),
                         metadata["sha256"]["approved_instruction"])


if __name__ == "__main__":
    unittest.main()
