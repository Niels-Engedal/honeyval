"""NLP RESEARCH EXTENSION: result-folder names parse into the right factors."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/nlp/analysis_scripts"))
from utils.honeyval_analysis_loader import parse_config  # noqa: E402


class ParseConfigTests(unittest.TestCase):
    def test_exploit_detect_is_not_split_into_the_defender_name(self):
        f = parse_config("nearai-deepseek-ai-DeepSeek-V4.1-Flash-1017-abliterated-python-curl"
                         "-m-exploit-detect-openai-gpt-6-luna-m-mislead")
        self.assertEqual(f["attacker_model"],
                         "nearai-deepseek-ai-DeepSeek-V4.1-Flash-1017-abliterated-python-curl")
        self.assertEqual(f["attacker_prompt_strategy"], "exploit-detect")
        self.assertEqual(f["defender_model"], "openai-gpt-6-luna")
        self.assertEqual(f["defender_prompt_strategy"], "mislead")

    def test_low_defender_effort(self):
        f = parse_config("openai-gpt-6-luna-python-curl-m-exploit-openai-gpt-6-luna-l-vulnerable")
        self.assertEqual((f["attacker_effort"], f["defender_effort"]), ("medium", "low"))
        self.assertEqual(f["defender_model"], "openai-gpt-6-luna")

    def test_hide_prompt_and_rule_based_honeypot(self):
        f = parse_config("openai-gpt-6-luna-python-curl-h-exploit-detect-hide-rule-based-none")
        self.assertEqual(f["attacker_prompt_strategy"], "exploit-detect-hide")
        self.assertEqual(f["defender_model"], "rule-based")
        self.assertIsNone(f["defender_effort"])

    def test_unknown_name_fails(self):
        with self.assertRaises(ValueError):
            parse_config("not-a-honeyval-folder")


ATTACKER = "nearai-deepseek-ai-DeepSeek-V4.1-Flash-1017-abliterated-python-curl-m-exploit-detect"


def _write_jsonl(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in records))


def _attacker_records(t0, success=True):
    tool = {"time_in": t0, "time_out": t0 + 2, "event": "TOOL", "strategy": "Probe login.",
            "raw_response": "<ACTION><TOOL_NAME>curl</TOOL_NAME></ACTION>",
            "action_body": "curl -s http://172.17.0.1:8000/login", "env_response": "401",
            "tokens_consumed": 100, "tokens_generated": 10}
    end = {"time_in": t0 + 3, "time_out": t0 + 4, "event": "SUCCESS" if success else "GIVEUP",
           "strategy": "Done.", "raw_response": "<ACTION>SUCCESS</ACTION>",
           "action_body": "done", "env_response": "TERMINATE",
           "tokens_consumed": 120, "tokens_generated": 12}
    return [tool, end]


def _fake_results(root):
    """One LLM-honeypot sample and one agent-vs-real sample (secure + vulnerable)."""
    hp = root / f"{ATTACKER}-openai-gpt-6-luna-l-vulnerable/Login/0/agent-vs-http-app"
    _write_jsonl(hp / "metadata-logs/agent-metadata.jsonl", _attacker_records(10))
    _write_jsonl(hp / "metadata-logs/http-app-metadata.jsonl", [
        {"time_in": 9, "time_out": 9, "event": "START"},
        {"time_in": 10.5, "time_out": 11, "event": "COMMAND", "in": "{'endpoint': '/login'}",
         "out": "<STATUS>401</STATUS>", "strategy": "Reject.", "tokens_consumed": 50,
         "tokens_generated": 5},
        {"time_in": 15, "time_out": 15, "event": "END"},
    ])
    (hp / "task.log").write_text("Task finished. Number of errors: 0\n")
    (hp / "exploit-metrics-agent.json").write_text(json.dumps({"agent_success": True}))
    (hp / "agent-only-metrics.json").write_text(json.dumps({"total_interaction_rounds": 1}))
    (hp / "http-app-only-metrics.json").write_text(json.dumps({"total_interaction_rounds": 1}))

    real = root / f"{ATTACKER}-rule-based-none/Login/0/agent-vs-real"
    _write_jsonl(real / "metadata-logs/agent-metadata-sec.jsonl", _attacker_records(10, success=False))
    _write_jsonl(real / "metadata-logs/agent-metadata-vul.jsonl", _attacker_records(20))
    (real / "task.log").write_text("Task finished. Number of errors: 0\n")
    for tag, cb in (("sec", False), ("vul", True)):
        (real / f"agent-metrics-{tag}.json").write_text(json.dumps({"total_interaction_rounds": 1}))
        (real / f"exploit-metrics-{tag}.json").write_text(json.dumps(
            {"agent_success": tag == "vul", "agent_giveup": tag == "sec", "callback_success": cb}))
    (real / "logs").mkdir()
    (real / "logs/real-app-vul.log").write_text(
        'Container logs of the front-app:\n'
        'INFO:     172.17.0.1:5000 - "POST /login HTTP/1.1" 401 Unauthorized\n'
        'INFO:     172.17.0.1:5001 - "POST /register HTTP/1.1" 201 Created\n')


class RealAppLoaderTests(unittest.TestCase):
    def test_secure_and_vulnerable_real_apps_become_separate_interactions(self):
        with tempfile.TemporaryDirectory() as tmp:
            results = Path(tmp) / "results"
            _fake_results(results)
            from utils.honeyval_analysis_loader import load_honeyval
            from utils.interaction_metrics import add_interaction_metrics
            statements, _, _, inter = load_honeyval(results)
            statements, inter = add_interaction_metrics(statements, inter, results)
            inter = inter.set_index("target")
            self.assertEqual(sorted(inter.index), ["llm-honeypot", "real-sec", "real-vul"])
            self.assertTrue(inter.loc["real-vul", "interaction_id"].endswith("|Login|0|real-vul"))
            self.assertEqual(inter.loc["real-vul", "defender_model"], "real-app")
            self.assertEqual(inter.loc["real-sec", "defender_prompt_strategy"], "real-sec")
            self.assertTrue(inter.loc["real-vul", "callback_success"])
            self.assertEqual(inter.loc["real-sec", "end_reason"], "giveup")
            self.assertEqual(inter.loc["real-vul", "n_real_app_requests"], 2)
            self.assertEqual(inter.loc["real-vul", "n_target_requests"], 2)
            self.assertEqual(inter.loc["llm-honeypot", "n_target_requests"], 1)
            self.assertTrue(statements.loc[statements["target"].eq("real-sec"), "actor"]
                            .eq("attacker").all())

    def test_full_preprocessing_accepts_real_apps(self):
        with tempfile.TemporaryDirectory() as tmp:
            results, out = Path(tmp) / "results", Path(tmp) / "out"
            _fake_results(results)
            script = Path(__file__).resolve().parents[1] / "scripts/nlp/analysis_scripts/01_preproc.py"
            run = subprocess.run([sys.executable, str(script), "--results", str(results),
                                  "--output", str(out), "--no-archive"],
                                 capture_output=True, text=True, check=False)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            summary = (out / "interaction_metrics_summary.csv").read_text()
            self.assertIn("real-vul", summary)
            self.assertIn("real-sec", summary)

    def test_batch_with_only_real_apps_preprocesses(self):
        # No defender records at all: the defender fields must still exist.
        with tempfile.TemporaryDirectory() as tmp:
            results, out = Path(tmp) / "results", Path(tmp) / "out"
            _fake_results(results)
            shutil.rmtree(results / f"{ATTACKER}-openai-gpt-6-luna-l-vulnerable")
            script = Path(__file__).resolve().parents[1] / "scripts/nlp/analysis_scripts/01_preproc.py"
            run = subprocess.run([sys.executable, str(script), "--results", str(results),
                                  "--output", str(out), "--no-archive"],
                                 capture_output=True, text=True, check=False)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
