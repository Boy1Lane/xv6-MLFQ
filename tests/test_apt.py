"""Exercise the CI cache paths without contacting mirrors or installing packages."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest


@unittest.skipUnless(Path("/usr/bin/apt-get").is_file(), "Ubuntu runner")
class PackageCacheTests(unittest.TestCase):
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
