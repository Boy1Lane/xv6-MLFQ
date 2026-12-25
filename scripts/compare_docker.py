#!/usr/bin/env python3
"""Compare a layer rebuild and immediate cache reuse without pruning shared caches."""

import json
from pathlib import Path
import subprocess
import tempfile
import time

if __name__ == "__main__":
    result = {}
    with tempfile.TemporaryDirectory() as directory:
        iid = Path(directory) / "id"
        for label, opts in (("rebuild", ["--no-cache"]), ("cached", [])):
            start = time.perf_counter()
            subprocess.run(["docker", "build", *opts, "--iidfile", iid, "-f", "docker/Dockerfile",
                            "."], check=True)
            elapsed = time.perf_counter() - start
            size = subprocess.check_output(
                ["docker", "image", "inspect", "--format", "{{.Size}}", iid.read_text().strip()],
                text=True,
            )
            result[label] = {"wall_s": round(elapsed, 3), "bytes": int(size)}
    Path("performance-output").mkdir(exist_ok=True)
    Path("performance-output/docker_comparison.json").write_text(json.dumps(result, indent=2) + "\n")
    print(result)
