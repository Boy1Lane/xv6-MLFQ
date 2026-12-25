"""Exercise the CI cache paths without contacting mirrors or installing packages."""

import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


@unittest.skipUnless(Path("/usr/bin/apt-get").is_file(), "Ubuntu runner")
class PackageCacheTests(unittest.TestCase):
    def test_staged_runtime_is_private_and_falls_back_on_failed_probe(self):
        with tempfile.TemporaryDirectory() as root:
            work = Path(root)
            cache = work / "xv6-apt"
            cache.mkdir()
            package = work / "package"
            binary = package / "usr/bin/qemu-system-riscv64"
            binary.parent.mkdir(parents=True)
            control = package / "DEBIAN/control"
            control.parent.mkdir()
            control.write_text("Package: qemu-system-misc\nVersion: 1\nArchitecture: all\n"
                               "Maintainer: Test <test@example.org>\nDescription: test\n")
            archive = cache / "qemu-system-misc_1_all.deb"
            stub = work / "sudo"
            stub.write_text("#!/bin/sh\necho called >> \"$RUNNER_TEMP/fallback\"\n")
            stub.chmod(0o755)
            env = dict(os.environ, PATH=root + os.pathsep + os.environ["PATH"], RUNNER_TEMP=root,
                       CACHE_HIT="true", PROFILE="runtime", GITHUB_ENV=str(work / "env"),
                       GITHUB_PATH=str(work / "path"), GITHUB_STEP_SUMMARY=str(work / "summary"))

            def check(code):
                binary.write_text(f"#!/bin/sh\nexit {code}\n")
                binary.chmod(0o755)
                subprocess.run(["dpkg-deb", "--build", str(package), str(archive)], check=True,
                               stdout=subprocess.PIPE)
                digest = hashlib.sha256(archive.read_bytes()).hexdigest()
                (cache / "SHA256SUMS").write_text(f"{digest}  ./{archive.name}\n")
                subprocess.run(["bash", ".github/actions/setup-xv6-toolchain/install.sh"],
                               env=env, check=True, stdout=subprocess.PIPE)

            check(1)
            self.assertEqual((work / "fallback").read_text(), "called\n")
            self.assertFalse((work / "path").exists())
            self.assertFalse((work / "env").exists())
            check(0)
            self.assertEqual((work / "fallback").read_text(), "called\n")
            path = Path((work / "path").read_text().strip())
            self.assertTrue(path.is_relative_to(work))
            self.assertTrue((path / binary.name).is_file())
            self.assertIn("offline-staged", (work / "summary").read_text())

    def test_refresh_hit_and_corrupt_archive(self):
        with tempfile.TemporaryDirectory() as root:
            work = Path(root)
            # All privileged commands, including the timed download, use this stub.
            stub = work / "sudo"
            stub.write_text("""#!/usr/bin/env bash
set -eu
echo "$*" >> "$RUNNER_TEMP/calls"
for opt in "$@"; do
  case "$opt" in
    Dir::Cache::Archives=*) stage=${opt#*=} ;;
    --download-only) echo package > "$stage/test.deb" ;;
  esac
done
""")
            stub.chmod(0o755)
            calls = work / "calls"

            def install(hit):
                calls.write_text("")
                env = dict(os.environ, RUNNER_TEMP=root, PROFILE="benchmark", CACHE_HIT=hit,
                           PATH=root + os.pathsep + os.environ["PATH"],
                           GITHUB_STEP_SUMMARY=str(work / "summary"))
                env.pop("GITHUB_ENV", None)
                subprocess.run(["bash", ".github/actions/setup-xv6-toolchain/install.sh"],
                               check=True, env=env, stdout=subprocess.PIPE)
                return calls.read_text()

            cold = install("false")
            self.assertIn("update --error-on=any", cold)
            self.assertIn("python3-matplotlib", cold)
            self.assertNotIn("gcc-riscv64", cold)
            for package in ("libpmem1", "libndctl6", "libdaxctl1", "librdmacm1t64"):
                self.assertIn(package, cold)
            self.assertEqual(cold.count("--reinstall"), 1)
            self.assertIn("--download-only --reinstall", cold)
            warm = install("true")
            self.assertNotIn("update", warm)
            self.assertNotIn("--reinstall", warm)
            self.assertIn("/xv6-apt/test.deb", warm)
            self.assertIn("empty.list", warm)
            (work / "xv6-apt/test.deb").write_text("corrupt")
            self.assertIn("update --error-on=any", install("true"))
