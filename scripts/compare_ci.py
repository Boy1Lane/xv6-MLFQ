#!/usr/bin/env python3
"""Time identical packaged QEMU tests sequentially and in CI's three shards."""

import argparse
import concurrent.futures
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time

SHARDS = {
    "edr-detection": ["edr", "edr_evasion", "global_pressure"],
    "edr-security-ops": ["security", "unquarantine", "persistent_log"],
    "mlfq-and-workloads": ["mlfq", "false_positive"],
}


def measure(prebuilt, parallel, verbose=False):
    def shard(name):
        start = time.perf_counter()
        # The harness already isolates guest disks. Also isolate failure logs.
        with tempfile.TemporaryDirectory(dir=".") as temp:
            work = Path(temp)
            for path in ("scripts", "Makefile"):
                (work / path).symlink_to(Path(path).resolve())
            for test in SHARDS[name]:
                result = subprocess.run(
                    [sys.executable, "scripts/test-xv6.py", "--prebuilt", prebuilt, test],
                    cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                )
                if verbose or result.returncode:
                    print(f"=== {name}: {test} ===\n{result.stdout}", flush=True)
                if result.returncode:
                    log = work / "test-xv6.out"
                    if log.exists():
                        log.replace(f"{name}-run.log")
                    result.check_returncode()
        return round(time.perf_counter() - start, 3)

    start = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(SHARDS) if parallel else 1) as pool:
        durations = dict(zip(SHARDS, pool.map(shard, SHARDS)))
    return {"wall_s": round(time.perf_counter() - start, 3), "shards_s": durations,
            "worker_s": round(sum(durations.values()), 3)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prebuilt", type=Path, required=True)
    parser.add_argument("--suite", action="store_true", help="Run all CI shards once on this host")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", type=Path, default=Path("performance-output/ci_comparison.json"))
    args = parser.parse_args()
    if args.suite:
        print(measure(args.prebuilt.resolve(), parallel=True, verbose=True))
        return
    if args.repeats < 1:
        parser.error("repeats must be positive")
    info = dict(line.split("=", 1) for line in (args.prebuilt / "BUILD_INFO.txt").read_text().splitlines())
    modes = ["serial", "parallel"]
    data = {"build": info, "host_cpus": os.cpu_count(), "cpus": int(os.getenv("CPUS", "3")),
            "shards": SHARDS, "trials": []}
    for index in range(args.repeats):
        trial = {}
        for mode in (modes if index % 2 == 0 else reversed(modes)):
            trial[mode] = measure(args.prebuilt.resolve(), mode == "parallel")
            print(mode, trial[mode], flush=True)
        data["trials"].append(trial)
    for mode in modes:
        data[mode] = {key: statistics.median(t[mode][key] for t in data["trials"])
                      for key in ("wall_s", "worker_s")}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
