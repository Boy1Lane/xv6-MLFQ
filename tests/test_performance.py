"""Offline coverage for sample aggregation and Actions timing semantics."""

import copy
import json
import queue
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

    def test_boot_waits_for_the_second_prompt_byte(self):
        vm = object.__new__(self.harness["QEMU"])
        vm.proc = unittest.mock.Mock()
        vm.proc.poll.return_value = None
        vm.output = "xv6 kernel is booting\nedr_daemon: started successfully in background.\n$"

        def deliver_space(timeout):
            if vm.read.call_count == 2:
                vm.output += " "

        vm.read = unittest.mock.Mock(side_effect=deliver_space)
        with patch("time.monotonic", side_effect=[0, 1, 2, 61]):
            self.assertTrue(vm.wait_boot())
        self.assertEqual(vm.read.call_count, 2)

    def test_console_waits_for_data_and_drains_split_lines(self):
        vm = object.__new__(self.harness["QEMU"])
        vm.outbytes = bytearray()
        vm.output = ""
        vm.transcript = []
        vm._queue = queue.Queue()
        vm._queue.put(b"edr_daemon: started successfully")
        vm.read()
        vm._queue.put(b" in back$ ground.\r\n")

        def reply(command):
            vm._queue.put(b"BENCH_DONE total_ticks=1")
            vm._queue.put(b"4\r\n")

        vm.cmd = unittest.mock.Mock(side_effect=reply)
        with patch("time.sleep", side_effect=AssertionError):
            self.assertTrue(vm.wait_daemon(timeout=1))
            result = vm.run_prog("bench_rr", self.harness["CPU_RESULT"], 1)
        self.assertEqual(result[1], "14")
        self.assertEqual(vm.output, "BENCH_DONE total_ticks=14\n")
        vm.cmd.assert_called_once_with("bench_rr\n")
        vm.read()
        self.assertEqual(vm.output, result[0])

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

    def test_nearest_rank_and_missing_samples(self):
        self.assertEqual(performance.percentiles([None]), {"n": 0, "median": None, "p95": None})
        self.assertEqual(performance.percentiles([8, 0, None, 3, 4]),
                         {"n": 4, "median": 3.5, "p95": 8})
        self.assertEqual(performance.percentiles(range(1, 21))["p95"], 19)
        self.assertEqual(performance.percentiles(range(1, 22))["p95"], 20)

    def test_distribution_keeps_scope_and_revision_separate(self):
        sample = dict(id=1, attempt=1, status="success", commit="aa", kind="manual",
                      jobs=[{"name": "build"}], wall_s=10, apt_s=5, apt_policy="legacy")
        rows = [sample, dict(sample, id=2, wall_s=16, apt_s=None),
                dict(sample, id=3, commit="bb"), dict(sample, id=4, kind="ci"),
                dict(sample, id=5, jobs=[{"name": "deploy"}]),
                dict(sample, id=6, apt_policy="daily"), dict(sample, id=7, attempt=2),
                dict(sample, id=8, status="failure"), dict(sample, id=9, status="cancelled")]
        groups = performance.distributions(rows)
        self.assertEqual([g["ids"] for g in groups], [[1, 2], [3], [4], [5], [6]])
        self.assertEqual(groups[0]["metrics"]["wall_s"], {"n": 2, "median": 13, "p95": 16})
        self.assertEqual(groups[0]["metrics"]["apt_s"]["n"], 1)

    def test_apt_durations_include_lint_and_parallel_setup(self):
        run = dict(id=1, run_attempt=1, head_sha="abc", path="ci.yml",
                   run_started_at="2026-01-01T10:00:00Z", conclusion="success",
                   event="workflow_dispatch")

        def timed(name, duration, **fields):
            return dict(name=name, conclusion="success", started_at=run["run_started_at"],
                        completed_at=f"2026-01-01T10:00:{duration:02}Z", **fields)

        jobs = [timed("build", 30, steps=[timed("Install Toolchain & QEMU (daily APT)", 12)]),
                timed("lint", 25, steps=[timed("Restore Lint APT Package Cache", 2),
                                         timed("Install Formatters & Static Analyzers", 6)])]
        row = performance.summarize(run, jobs)
        self.assertEqual((row["apt_s"], row["apt_max_s"], row["toolchain_s"]), (20, 12, 12))
        self.assertEqual(row["apt_by_job_s"], {"build": 12, "lint": 8})
        self.assertEqual(performance.distributions([row])[0]["metrics"]["apt:build"]["p95"], 12)
        self.assertEqual((row["apt_policy"], row["kind"]), ("daily", "manual"))
        jobs[0]["steps"][0]["name"] = "Install Toolchain & QEMU (daily APT v2)"
        self.assertEqual(performance.summarize(run, jobs)["apt_policy"], "daily-v2")
        jobs[0]["steps"][0]["name"] = "Install Toolchain & QEMU (staged APT)"
        self.assertEqual(performance.summarize(run, jobs)["apt_policy"], "staged")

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

    def test_quarantine_parser_rejects_interleaved_pid_suffix(self):
        parse = self.harness["quarantined_pids"]
        row = "\x1b[31m{}\t0\t0\t0\tRUN\t[QUARANTINE]\x1b[0m"
        split = row.format("1ed! Re3")
        self.assertEqual(parse(split), [])
        self.assertEqual(parse("\n".join([row.format(8), row.format(7), split])), [8, 7])
        self.assertEqual(parse(row.format(13)[:-1]), [])

    def test_release_requires_resumption_and_never_replays_command(self):
        marker = "BOMB_ALIVE_AFTER_RELEASE"
        for output, file_marker, expected in [
            ("unquaranEDtine: pid 2R 3 relALeased\n" + marker, False, True),
            ("unquarantine: pid 23 released", True, True),
            ("unquarantine: pid 23 released", False, False),
            ("unquarantine: pid 23 denied or not found", True, False),
        ]:
            with self.subTest(output=output):
                vm = unittest.mock.Mock(output=output)
                vm.run_prog.side_effect = [None, marker if file_marker else None]
                self.assertEqual(self.harness["release_and_confirm"](vm, 23), expected)
                calls = [call.args[0] for call in vm.run_prog.call_args_list]
                self.assertEqual(calls[0], "edr-release 23")
                self.assertEqual(calls.count("edr-release 23"), 1)

    def test_dashboard_preserves_data_without_executing_job_names(self):
        data = {"history": [], "repo": "org/project", "job": "</script><script>bad()</script>"}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            performance.render(data, path)
            page = (path / "index.html").read_text(encoding="utf-8")
            self.assertNotIn(data["job"], page)
            self.assertNotIn("__METRICS__", page)
            self.assertEqual(json.loads((path / "history.json").read_text()), data)
