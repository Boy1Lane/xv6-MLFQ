"""Offline coverage for sample aggregation and Actions timing semantics."""

import copy
import json
import re
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

from scripts import compare_ci, performance


class PerformanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.harness = runpy.run_path("scripts/test-xv6.py")
        cls.report = {
            "schema": 1, "commit": "aaaa", "runner": "ubuntu24", "qemu": "8.2",
            "gcc": "13.2", "arch": "x86_64", "cpus": 3, "host_cpus": 4,
            "memory_mib": 128, "rr_quantum": 4, "runs": 5, "workload": "v1",
            "modes": {"MLFQ": {"stats": {"cpu": {"median": 8},
                                         "interactive": {"median": 2}}, "p95_wake": 0}},
        }

    def test_wait_for_complete_serial_sample(self):
        pattern = self.harness["CPU_RESULT"]
        self.assertIsNone(re.search(pattern, "BENCH_DONE total_ticks=1"))
        self.assertEqual(re.search(pattern, "BENCH_DONE total_ticks=14\n")[1], "14")
        partial = "INTERACTIVE_DONE response_ticks=30 latency_ticks=0 avg_x10=2"
        self.assertIsNone(re.search(self.harness["INTERACTIVE_RESULT"], partial))

    def test_latency_is_over_wakeups(self):
        wake = self.harness["wake_samples"]
        sample = "WAKE_LATENCY" + " 0" * 14 + " 3"
        self.assertEqual(wake(sample, 3), [0] * 14 + [3])
        with self.assertRaises(ValueError):
            wake(sample, 4)
        with self.assertRaises(ValueError):
            wake("WAKE_LATENCY 1 2", 3)
        self.assertEqual(self.harness["p95"]([100] + list(range(1, 20))), 19)

    def test_history_rejects_mismatches(self):
        self.assertFalse(performance.compatible(self.report, self.report))
        for key in ("cpus", "runs", "qemu", "host_cpus", "workload", "rr_quantum"):
            different = dict(self.report, commit="bbbb")
            different[key] = "different"
            self.assertFalse(performance.compatible(self.report, different))

    def test_prior_main_fallback_and_regression(self):
        new = copy.deepcopy(self.report)
        new["commit"] = "bbbb"
        new["modes"]["MLFQ"]["p95_wake"] = 1
        new["modes"]["MLFQ"]["stats"]["cpu"]["median"] = 10
        runs = [{"head_sha": sha, "conclusion": status} for sha, status in
                [("bbbb", "success"), ("cccc", "failure"), ("aaaa", "success")]]
        with patch.object(performance, "recent", return_value=runs), patch.object(
                performance, "metrics", return_value={"benchmark-results": self.report}) as fetch:
            old = performance.baseline(new)
            fetch.assert_called_once_with(runs[-1], benchmark_only=True)
        self.assertEqual(len(performance.compare(new, old, 0.15)[1]), 2)
        self.assertFalse(performance.compare(new, None, 0.15)[1])

    def test_parallel_jobs_count_separately(self):
        def stamp(seconds):
            return f"2026-01-01T10:00:{seconds:02}Z"

        run = {"id": 23, "run_attempt": 2, "head_sha": "abc", "path": "ci.yml",
               "run_started_at": stamp(0), "conclusion": "failure"}
        jobs = [{"name": "Security & Scheduler Suite", "started_at": stamp(start),
                 "completed_at": stamp(end), "conclusion": outcome, "steps": []}
                for start, end, outcome in [(2, 12, "success"), (3, 15, "failure"),
                                             (1, 40, "skipped")]]
        row = performance.summarize(run, jobs)
        self.assertEqual((row["wall_s"], row["worker_s"]), (15, 22))
        self.assertEqual((row["passed"], row["test_jobs"]), (1, 2))
        self.assertIsNone(row["docker_s"])

    def test_shards_match_pipeline(self):
        workflow = Path(".github/workflows/ci.yml").read_text()
        self.assertIn("scripts/compare_ci.py --prebuilt prebuilt --suite", workflow)
        self.assertCountEqual(
            [test for group in compare_ci.SHARDS.values() for test in group],
            "edr edr_evasion global_pressure security unquarantine persistent_log mlfq false_positive".split(),
        )

    def test_usertests_fails_on_serial_error_without_waiting_for_timeout(self):
        harness = self.harness
        vm = object.__new__(harness["QEMU"])
        vm.read = unittest.mock.Mock()
        vm.stop = unittest.mock.Mock()
        for message in ("test reparent: FAILED", "SOME TESTS FAILED", "panic: wait"):
            vm.output = message + "\n"
            with patch("builtins.print"), patch("time.sleep", side_effect=[None]), \
                    self.assertRaises(SystemExit) as error:
                vm.monitor("^ALL TESTS PASSED", failure=harness["USERTEST_FAILURE"])
            self.assertEqual(error.exception.code, 1)
            vm.stop.assert_called_once()
            vm.stop.reset_mock()

    def test_dashboard_preserves_data_without_executing_job_names(self):
        data = {"history": [], "repo": "org/project", "job": "</script><script>bad()</script>"}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            performance.render(data, path)
            page = (path / "index.html").read_text(encoding="utf-8")
            self.assertNotIn(data["job"], page)
            self.assertNotIn("__METRICS__", page)
            self.assertEqual(json.loads((path / "history.json").read_text()), data)
