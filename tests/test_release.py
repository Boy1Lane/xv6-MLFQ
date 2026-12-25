"""Offline checks for promotion, rollback and benchmark failure handling."""

import io
import json
import runpy
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from scripts import ci_summary, release


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dist = Path(tmp.name)
        self.state = self.dist / "state"
        self.record = self.state / "state.json"
        state = patch.object(release, "STATE", self.state)
        state.start()
        self.addCleanup(state.stop)

    def bundle(self, tag):
        archive = self.dist / release.filename(tag)
        with tarfile.open(archive, "w:gz") as tar:
            for name in sorted(release.REQUIRED):
                content = f"version={tag}\n".encode()
                entry = tarfile.TarInfo("./" + name)
                entry.size = len(content)
                tar.addfile(entry, io.BytesIO(content))
        (self.dist / "SHA256SUMS").write_text(f"{release.digest(archive)}  {archive.name}\n")
        return archive

    def command(self, *args):
        with patch.object(sys, "argv", ["release.py", *map(str, args)]):
            release.main()

    def test_split_shell_prompt_during_boot(self):
        harness = runpy.run_path("scripts/test-xv6.py")
        vm = harness["QEMU"].__new__(harness["QEMU"])
        vm.output = "xv6 kernel is booting\nedr_daemon: star$ted successfully in background. \n"
        with patch.object(vm, "read"), patch("time.sleep"), patch.object(vm, "proc", create=True) as proc:
            proc.poll.return_value = None
            with patch.object(vm, "error", side_effect=AssertionError), patch(
                "time.time", side_effect=[0, 1, 61, 62, 88]
            ):
                self.assertTrue(vm.wait_boot())
                self.assertTrue(vm.wait_daemon())

    def test_version_validation(self):
        self.assertEqual(release.version("v1.2.0-rc.1"), "v1.2.0-rc.1")
        for invalid in ("1.2.0", "v1.2.0-", "v01.2.0", "v1.2.0-01", "v1.2.0-../x"):
            with self.assertRaises(ValueError):
                release.version(invalid)

    @patch("scripts.release.subprocess.run")
    def test_promotion_and_rollback(self, run):
        for tag in ("v1.0.0", "v1.0.1"):
            self.bundle(tag)
            self.command("deploy", tag, "--local", self.dist)
        before = self.record.read_bytes()
        self.assertEqual(json.loads(before)["current"]["tag"], "v1.0.1")

        run.side_effect = subprocess.CalledProcessError(1, "smoke")
        self.bundle("v1.0.2")
        with self.assertRaises(subprocess.CalledProcessError):
            self.command("deploy", "v1.0.2", "--local", self.dist)
        self.assertEqual(self.record.read_bytes(), before)
        with self.assertRaises(subprocess.CalledProcessError):
            self.command("rollback")
        self.assertEqual(self.record.read_bytes(), before)

        run.side_effect = None
        self.command("rollback")
        state = json.loads(self.record.read_text())
        self.assertEqual(state["current"]["tag"], "v1.0.0")
        self.assertEqual(state["previous"]["tag"], "v1.0.1")
        self.assertEqual(run.call_count, 5)
        for call in run.call_args_list:
            self.assertIn("--prebuilt", call.args[0])
            self.assertIn("smoke", call.args[0])

        (self.state / (state["previous"]["sha"] + ".tar.gz")).write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.command("rollback")
        self.assertEqual(state, json.loads(self.record.read_text()))

    def test_reject_tampered_archive_before_smoke(self):
        self.bundle("v1.0.0").write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.command("deploy", "v1.0.0", "--local", self.dist)
        self.assertFalse(self.record.exists())
        with self.assertRaisesRegex(ValueError, "No previous"):
            self.command("rollback")

    @patch("scripts.release.subprocess.run")
    def test_remote_requires_attestation_for_matching_workflow_and_tag(self, run):
        run.side_effect = [None, subprocess.CalledProcessError(1, "gh attestation verify")]
        with self.assertRaises(subprocess.CalledProcessError):
            self.command("deploy", "v1.2.3", "--repo", "org/xv6")
        verify = run.call_args.args[0]
        self.assertEqual(verify[:3], ["gh", "attestation", "verify"])
        self.assertIn("refs/tags/v1.2.3", verify)
        self.assertIn("org/xv6/.github/workflows/release.yml", verify)
        self.assertFalse(self.record.exists())

    def test_benchmark_gate(self):
        path = self.dist / "results.csv"
        rows = ["mode,metric,runs,min,median,max,stdev"]
        for mode, values in [("MLFQ", [10, 2, 0]), ("RR", [9, 6.4, 66])]:
            for metric, value in zip(ci_summary.REQUIRED_METRICS, values):
                rows.append(f"{mode},{metric},5,{value},{value},{value},0")
        csv = "\n".join(rows)
        path.write_text(csv)
        data = ci_summary.parse_csv(path)
        self.assertFalse(ci_summary.build_report(data, True, 1.5)[1])
        data["MLFQ"]["interactive"]["median"] = "6.4"
        data["MLFQ"]["cpu"]["median"] = "14"
        self.assertEqual(len(ci_summary.build_report(data, True, 1.5)[1]), 2)
        for invalid in (csv + "\n" + rows[1], csv.replace(",10,", ",nan,", 1),
                        csv.replace(",5,", ",4,", 1), "\n".join(rows[:-1])):
            path.write_text(invalid)
            with self.assertRaises(ValueError):
                ci_summary.parse_csv(path)
