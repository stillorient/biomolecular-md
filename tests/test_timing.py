"""Exercise the timing CLI with synthetic numbers only."""
import json
from pathlib import Path
import subprocess
import sys
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_timing.py"


class TimingTests(unittest.TestCase):
    def invoke(self, dt, steps, expected, *intervals, code=0):
        args = ["--dt-fs", dt, "--steps", steps, "--expected-ns", expected]
        for interval in intervals:
            args.extend(["--interval-steps", interval])
        proc = subprocess.run([sys.executable, "-B", str(SCRIPT), *args],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, code, proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        if code == 2:
            self.assertEqual(proc.stdout, "")
            self.assertIn("error:", proc.stderr)
            return
        result = json.loads(proc.stdout)
        self.assertIs(result["timing_matches"], code == 0)
        return result

    def test_duration_and_mismatch(self):
        self.assertEqual(self.invoke("2", "50000000", "100")["computed_duration_ns"], "100")
        result = self.invoke("4", "50000000", "100", code=1)
        self.assertEqual(result["computed_duration_ns"], "200")

    def test_fractional_scientific_and_reporters(self):
        for dt in (".5", "5e-1"):
            first, second = self.invoke(dt, "7", "3.5E-6", "4", "8")["intervals"]
            self.assertEqual(first["interval_ns"], "0.000002")
            self.assertEqual(first["periodic_outputs_excluding_initial_and_extra_final"], 1)
            self.assertEqual(first["steps_after_last_periodic_output"], 3)
            self.assertIsNone(first["warning"])
            self.assertEqual(second["periodic_outputs_excluding_initial_and_extra_final"], 0)
            self.assertIsNotNone(second["warning"])

    def test_malformed_or_nonpositive(self):
        for dt in ("2__", "0_._5", " 2", "1e", "NaN", "Infinity", "0", "-2"):
            with self.subTest(dt=dt):
                self.invoke(dt, "1", "2e-6", code=2)
        self.invoke("2", "1_0", "2e-5", code=2)
        self.invoke("2", "1", "2e-6_", code=2)
        self.invoke("2", "1", "2e-6", "0", code=2)
        self.invoke("2", "1", "2e-6", "1__", code=2)

    def test_decimal_range(self):
        self.invoke("1e1000000", "1", "1e999994", code=2)
        self.invoke("1e999999", "10", "1e999994", code=2)
        self.invoke("1e999999", "1", "1e999993", "10", code=2)
        self.invoke("1e-999999", "1", "1e-999999", code=2)
