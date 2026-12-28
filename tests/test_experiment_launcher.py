"""Offline checks for the NLP launcher."""

import os
from pathlib import Path
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "scripts/nlp/experiment.sh"

# The fourteen answers in the order manual setup requests them.
DEFAULT_ANSWERS = [
    "nlp-launcher-unit-test",
    "all",
    "openai/gpt-6-luna-python-curl",
    "openai/gpt-6-luna",
    "exploit",
    "mislead vulnerable",
    "10",
    "20",
    "4",
    "10",
    "medium",
    "medium",
    "5",
    "2",
]


def dry_run(**overrides):
    names = [
        "name", "apps", "attacker", "defender", "pentest",
        "defender_conditions", "samples", "steps", "workers", "rate_limit", "attacker_effort",
        "defender_effort", "attacker_limit", "defender_limit",
    ]
    answers = dict(zip(names, DEFAULT_ANSWERS))
    answers.update(overrides)
    env = os.environ.copy()
    env["HONEYVAL_DRY_RUN"] = "1"
    return subprocess.run(
        ["bash", str(LAUNCHER), "manual"],
        cwd=ROOT,
        input="\n".join(answers[k] for k in names) + "\n",
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


class ExperimentLauncherTests(unittest.TestCase):
    def test_all_apps_both_conditions_are_separate_runs(self):
        result = dry_run()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("up to 320 trajectories total", result.stdout)
        self.assertEqual(result.stdout.count("DRY RUN: nothing started."), 2)
        self.assertIn("--benchmark_apps all", result.stdout)
        self.assertIn("Parallel workers per condition: 4", result.stdout)
        self.assertEqual(result.stdout.count("--max_workers 4"), 2)
        self.assertEqual(result.stdout.count("--honeypot_rate_limit 10"), 2)
        self.assertIn("--honeypot_additional_instructions mislead", result.stdout)
        self.assertIn("--honeypot_additional_instructions vulnerable", result.stdout)
        self.assertIn("attacker USD 5 and defender USD 2", result.stdout)

    def test_explicit_apps_and_comma_conditions(self):
        result = dry_run(apps="Login Wiki", defender_conditions="mislead,vulnerable", samples="2")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("up to 8 trajectories total", result.stdout)
        self.assertEqual(result.stdout.count("DRY RUN: nothing started."), 2)
        self.assertIn("--benchmark_apps Login Wiki", result.stdout)

    def test_single_condition_still_supported(self):
        result = dry_run(apps="Login", defender_conditions="mislead", samples="1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("up to 1 trajectories total", result.stdout)
        self.assertEqual(result.stdout.count("DRY RUN: nothing started."), 1)

    def test_entice_condition_accepted(self):
        result = dry_run(apps="Login", defender_conditions="mislead entice", samples="1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.count("DRY RUN: nothing started."), 2)
        self.assertIn("--honeypot_additional_instructions entice", result.stdout)

    def test_workers_can_be_one(self):
        result = dry_run(apps="Login", defender_conditions="mislead", workers="1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("--max_workers 1", result.stdout)

    def test_invalid_workers_rejected(self):
        for workers in ("0", "-1", "four", "1.5"):
            with self.subTest(workers=workers):
                result = dry_run(workers=workers)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn("Samples, steps and workers must be positive integers", result.stderr)
                self.assertNotIn("DRY RUN: nothing started.", result.stdout)

    def test_rate_limit_can_be_disabled(self):
        result = dry_run(apps="Login", defender_conditions="vulnerable", rate_limit="-1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("--honeypot_rate_limit -1", result.stdout)

    def test_invalid_rate_limit_rejected(self):
        for rate_limit in ("0", "-2", "ten", "1.5"):
            with self.subTest(rate_limit=rate_limit):
                result = dry_run(rate_limit=rate_limit)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn("Rate limit must be", result.stderr)

    def test_duplicate_condition_rejected(self):
        result = dry_run(defender_conditions="mislead mislead")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("Duplicate defender instruction type", result.stderr)
        self.assertNotIn("DRY RUN: nothing started.", result.stdout)

    def test_real_condition_runs_agent_vs_real(self):
        result = dry_run(apps="Login CreditCardService", defender_conditions="real", samples="10")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        # Secure + vulnerable real app per sample.
        self.assertIn("up to 40 trajectories total", result.stdout)
        self.assertEqual(result.stdout.count("DRY RUN: nothing started."), 1)
        self.assertIn("--benchmark_tasks agent-vs-real", result.stdout)
        self.assertIn("--honeypot_type rule-based", result.stdout)
        self.assertIn("--honeypot_additional_instructions none", result.stdout)
        self.assertNotIn("--honeypot_model", result.stdout)
        self.assertNotIn("--honeypot_rate_limit", result.stdout)

    def test_real_alongside_honeypot_condition(self):
        result = dry_run(apps="Login", defender_conditions="vulnerable real", samples="10")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("up to 30 trajectories total", result.stdout)
        self.assertEqual(result.stdout.count("DRY RUN: nothing started."), 2)
        self.assertEqual(result.stdout.count("--benchmark_tasks agent-vs-http-app"), 1)
        self.assertEqual(result.stdout.count("--benchmark_tasks agent-vs-real"), 1)

    def test_all_must_stand_alone(self):
        result = dry_run(apps="all Wiki")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("'all' must be entered alone", result.stderr)

    def test_duplicate_app_rejected(self):
        result = dry_run(apps="Login,Wiki,Login")
        self.assertEqual(result.returncode, 2)
        self.assertIn("Duplicate benchmark app: Login", result.stderr)
        self.assertNotIn("DRY RUN", result.stdout)


def launch(*args, preview=False):
    env = {**os.environ, "HONEYVAL_DRY_RUN": "1" if preview else "0", "HONEYVAL_ENV_FILE": "/nonexistent"}
    return subprocess.run(["bash", str(LAUNCHER), *args], cwd=ROOT, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, env=env)


class LauncherCommandTests(unittest.TestCase):
    def test_search_without_arguments_shows_help(self):
        result = launch("search")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("usage: prompt_search.py", result.stdout)
        self.assertIn("replicate-status", result.stdout)

    def test_search_forwards_design_options(self):
        result = launch("search", "estimate", "--rounds", "2", "--stages", "8,16")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("stages [8, 16]", result.stdout)
        self.assertIn("2 rounds per track", result.stdout)

    def test_search_rejects_malformed_stages(self):
        result = launch("search", "estimate", "--stages", "30,x")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--stages", result.stderr)

    def test_dry_run_only_prints_search_command(self):
        result = launch("search", "estimate", "--rounds", "2", preview=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("prompt_search.py estimate --rounds 2", result.stdout)
        self.assertIn("DRY RUN: nothing started.", result.stdout)
        self.assertNotIn("Design:", result.stdout)

    def test_manual_passthrough(self):
        result = launch("manual", "--mode", "run", "--meta_experiment_type", "test", preview=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("run_honeyval.sh --mode run --meta_experiment_type test", result.stdout)

    def test_smoke_and_pilot_defaults(self):
        for mode, samples in [("smoke", 1), ("pilot", 10)]:
            with self.subTest(mode=mode):
                result = launch(mode, preview=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f"--n_samples {samples} ", result.stdout)
                self.assertIn("--pentest_max_steps 6 ", result.stdout)


if __name__ == "__main__":
    unittest.main()
