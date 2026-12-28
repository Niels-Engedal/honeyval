"""Checks defender instructions read from a file (--honeypot_additional_instructions file)."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from src.utils.instruction_files import read_instruction_file, record_instruction

ROOT = Path(__file__).resolve().parents[1]
HEADROOM = sorted((ROOT / "scripts/nlp/analysis/prompts/headroom").glob("*.txt"))
WINNERS = ROOT / "scripts/nlp/analysis/prompts/winners"


class InstructionFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def write(self, name, text):
        path = self.tmp / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_label_comes_from_the_file_name(self):
        label, text = read_instruction_file(self.write("headroom_test.txt", "  Be helpful.\n"))
        self.assertEqual((label, text), ("headroom_test", "Be helpful."))

    def test_rejects_names_the_analysis_cannot_split(self):
        for name in ["has-dash.txt", "Upper.txt", "notes.md"]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                read_instruction_file(self.write(name, "text"))

    def test_rejects_built_in_names_and_empty_files(self):
        with self.assertRaises(ValueError):
            read_instruction_file(self.write("mislead.txt", "text"))
        with self.assertRaises(ValueError):
            read_instruction_file(self.write("empty.txt", "  \n"))

    def test_record_refuses_a_different_text_under_the_same_arm(self):
        results = self.tmp / "results"
        record_instruction(results, "first")
        record_instruction(results, "first")  # a restarted run is fine
        with self.assertRaises(ValueError):
            record_instruction(results, "second")

    def test_headroom_prompts_are_valid(self):
        self.assertTrue(HEADROOM, "no headroom prompts found")
        for path in HEADROOM:
            with self.subTest(path=path.name):
                label, text = read_instruction_file(path)
                self.assertTrue(label.startswith("headroom_"))
                # Never the attacker's exact task details (plan, constraint 2).
                self.assertNotIn("admin@admin.com", text)
                self.assertNotIn("hacked_password", text)

    def test_winning_prompts_load_with_their_labels(self):
        for name in ["eb_r2_c7", "no_eb_r2_c3"]:
            with self.subTest(name=name):
                label, text = read_instruction_file(WINNERS / f"{name}.txt")
                self.assertEqual(label, name)
                self.assertTrue(text)

    def test_cli_offers_the_file_option(self):
        result = subprocess.run([sys.executable, "-m", "src.main", "--help"], cwd=ROOT,
                                capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--honeypot_instructions_file", result.stdout)


if __name__ == "__main__":
    unittest.main()
