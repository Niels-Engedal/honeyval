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
REFINED = sorted(ROOT.glob("results/*/analysis/rewrite/decision-questions-v5/entice/refined_instruction.txt"))


class EnticePromptTests(unittest.TestCase):
    def test_entice_is_a_cli_choice(self):
        result = subprocess.run([sys.executable, "-m", "src.main", "--help"], cwd=ROOT,
                                capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("entice", result.stdout)

    @unittest.skipUnless(HONEYPOT_ADDITIONAL_INSTRUCTIONS_ENTICE.strip(), "entice not registered yet")
    def test_entice_matches_the_refined_instruction(self):
        if not REFINED:
            self.skipTest("no refined instruction in results/ on this machine")
        registered = HONEYPOT_ADDITIONAL_INSTRUCTIONS_ENTICE.strip()
        self.assertEqual(registered, REFINED[0].read_text().strip())
        metadata = json.loads((REFINED[0].parent / "metadata.json").read_text())
        self.assertEqual(hashlib.sha256(registered.encode("utf-8")).hexdigest(),
                         metadata["refined_instruction_sha256"])


if __name__ == "__main__":
    unittest.main()
