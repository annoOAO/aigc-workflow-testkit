
"""Run the public commands against the committed inputs and expected outputs."""

import csv
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"


class CommandTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name)

    def run_cli(self, script, *args, status=0):
        process = subprocess.run(
            [sys.executable, "-X", "utf8", script, *map(str, args)],
            cwd=ROOT, env={**os.environ, "NO_COLOR": "1"}, capture_output=True,
            encoding="utf-8", timeout=20,
        )
        self.assertEqual(process.returncode, status, process.stdout + process.stderr)
        return process

    def assert_expected(self, name, encoding="utf-8"):
        self.assertEqual(
            (self.out / name).read_text(encoding=encoding),
            (SAMPLES / "expected" / name).read_text(encoding=encoding),
        )

    def test_help_for_each_script(self):
        for name in ("workflow_param_exporter", "prompt_conflict_checker", "log_classifier"):
            with self.subTest(name=name):
                self.assertIn("--help", self.run_cli(f"{name}.py", "--help").stdout)

    def test_workflow_golden_and_sampler_association(self):
        self.run_cli("workflow_param_exporter.py", "samples/workflow_api.json",
                     "samples/workflow_editor.json", "--out-dir", self.out)
        self.assert_expected("workflow_params.csv", "utf-8-sig")
        self.assert_expected("workflow_params.md")
        with (self.out / "workflow_params.csv").open(encoding="utf-8-sig", newline="") as stream:
            first_api, second_api, first_editor, second_editor = csv.DictReader(stream)
        self.assertEqual((first_api["steps"], first_api["seed"], first_api["denoise"]), ("8", "271828", "1"))
        self.assertEqual((second_api["width"], second_api["denoise"]), ("768", "0.22"))
        self.assertIn("bislerp", first_api["upscale_after"])
        self.assertIn("bislerp", second_api["upscale_before"])
        self.assertNotIn("UltraSharp", first_api["upscale_after"])
        self.assertIn("UltraSharp", second_api["upscale_after"])
        self.assertIn("coat_detail.safetensors (model=0.5", second_editor["lora"])
        self.assertEqual(first_api["negative"], first_editor["negative"])
        self.assertEqual((second_editor["steps"], second_editor["denoise"]), ("14", "0.3"))
        self.assertIn(r"street \| neon", (self.out / "workflow_params.md").read_text(encoding="utf-8"))

    def test_workflow_bad_input_still_exports_good_input(self):
        malformed = self.out / "bad.json"
        malformed.write_text("{", encoding="utf-8")
        result = self.run_cli("workflow_param_exporter.py", malformed, "samples/workflow_api.json",
                              "--out-dir", self.out, status=2)
        self.assertIn("bad.json", result.stderr)
        self.assertTrue((self.out / "workflow_params.csv").is_file())

    def test_prompt_golden_and_exit_status(self):
        report = self.out / "prompt_report.md"
        result = self.run_cli("prompt_conflict_checker.py", "samples/prompt.txt", "--trigger",
                              "rain_style", "--trigger", "coat_detail", "--stale", "old_mira",
                              "--max-tags", 16, "--color", "never", "-o", report,
                              "--fail-on", "conflict", status=1)
        self.assert_expected("prompt_report.md")
        self.assertEqual(result.stdout.count("TRAIT_CONFLICT"), 3)
        self.assertNotIn("\033", result.stdout)

    def test_prompt_negative_file_and_short_warning(self):
        positive = self.out / "pos.txt"
        negative = self.out / "neg.txt"
        report = self.out / "report.md"
        positive.write_text("blue_eyes\n", encoding="utf-8-sig")
        negative.write_text("蓝眼\n", encoding="utf-8")
        self.run_cli("prompt_conflict_checker.py", positive, "--negative", negative, "-o", report)
        rendered = report.read_text(encoding="utf-8")
        self.assertIn("POS_NEG", rendered)
        self.assertIn("负向文件第 1 行", rendered)
        self.assertEqual(rendered.count("TOO_SHORT"), 2)

    def test_log_golden_and_redaction(self):
        result = self.run_cli("log_classifier.py", "samples/comfyui_proxy.log",
                              "-o", self.out / "log_report.md")
        self.assertIn("MODEL: 2", result.stdout)
        self.assert_expected("log_report.md")
        report = (self.out / "log_report.md").read_text(encoding="utf-8")
        self.assertIn("[REDACTED]", report)
        self.assertNotIn("DEMO_TOKEN", report)
        self.assertIn(r"Users\[user]", report)

    def test_log_with_windows_encoding_and_no_excerpts(self):
        log = self.out / "legacy.log"
        report = self.out / "report.md"
        log.write_text("加载失败：显存不足", encoding="gb18030")
        result = self.run_cli("log_classifier.py", log, "--encoding", "gb18030",
                              "--max-examples", 0, "-o", report)
        self.assertIn("OOM: 1", result.stdout)
        self.assertNotIn("加载失败", report.read_text(encoding="utf-8"))

    def test_missing_input_reports_cli_error(self):
        for script in ("workflow_param_exporter.py", "prompt_conflict_checker.py", "log_classifier.py"):
            with self.subTest(script=script):
                process = self.run_cli(script, self.out / "missing", status=2)
                self.assertNotIn("Traceback", process.stderr)


if __name__ == "__main__":
    unittest.main()
