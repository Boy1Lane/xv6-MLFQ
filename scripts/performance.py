#!/usr/bin/env python3
"""Collect bounded GitHub Actions history and compare matching scheduler runs."""

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile


def seconds(start, end):
    def parse(value):
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    return (parse(end) - parse(start)).total_seconds()


def summarize(run, jobs):
    """Measure the latest attempt only. Parallel job times are additive for usage."""
    jobs = [j for j in jobs if j.get("started_at") and j.get("completed_at")
            and j["conclusion"] != "skipped"]
    start = run["run_started_at"]
    end = max((j["completed_at"] for j in jobs), default=None)
    steps = [s for job in jobs for s in job["steps"]
             if s["conclusion"] == "success" and s.get("completed_at") and s.get("started_at")]

    def durations(prefix):
        return [seconds(s["started_at"], s["completed_at"]) for s in steps
                if s["name"].startswith(prefix)]

    tests = [j for j in jobs if "Security & Scheduler" in j["name"]
             or "Core OS Usertests" in j["name"]]
    setup = durations("Install Toolchain & QEMU")
    docker = durations(("Build & Load Docker Image", "Build Docker Image"))
    suites = [s for s in steps if s["name"] == "Execute Suite Targets"]
    return {
        "id": run["id"], "attempt": run["run_attempt"], "commit": run["head_sha"],
        "timestamp": start, "status": run["conclusion"],
        "kind": "release" if run["path"].endswith("release.yml") else "ci",
        "wall_s": seconds(start, end) if end else None,
        "worker_s": sum(seconds(j["started_at"], j["completed_at"]) for j in jobs),
        "toolchain_s": statistics.median(setup) if setup else None,
        "docker_s": sum(docker) if docker else None,
        "test_jobs": len(tests), "passed": sum(j["conclusion"] == "success" for j in tests),
        "shard_span_s": (seconds(min(s["started_at"] for s in suites),
                                 max(s["completed_at"] for s in suites)) if suites else None),
        "jobs": [{"name": j["name"], "status": j["conclusion"],
                  "seconds": seconds(j["started_at"], j["completed_at"])} for j in jobs],
    }


def api(endpoint):
    return json.loads(subprocess.check_output(
        ["gh", "api", f"repos/{os.environ['GITHUB_REPOSITORY']}/actions/{endpoint}"],
        timeout=45))


def recent(workflow, limit):
    branch = "&branch=main" if workflow == "ci" else ""
    return api(f"workflows/{workflow}.yml/runs?event=push&status=completed"
               f"&per_page={limit}{branch}")["workflow_runs"]


def metrics(run, benchmark_only=False):
    # Download only small, named reports from trusted push runs. Never load code.
    artifacts = api(f"runs/{run['id']}/artifacts?per_page=100")["artifacts"]
    files = {"benchmark-results": "benchmark.json", "image-metrics": "image.json"}
    result = {}
    for artifact in artifacts:
        name = artifact["name"]
        if benchmark_only and name != "benchmark-results":
            continue
        if name not in files or artifact["expired"] or artifact["size_in_bytes"] > 2000000:
            continue
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["gh", "run", "download", str(run["id"]), "--repo",
                            os.environ["GITHUB_REPOSITORY"], "--name", name, "--dir", tmp],
                           check=True, timeout=60)
            path = Path(tmp) / files[name]
            if path.is_file() and path.stat().st_size <= 1000000:
                obj = json.loads(path.read_text())
                if obj.get("commit") == run["head_sha"]:
                    result[name] = obj
    return result


def compatible(current, previous):
    keys = ("schema", "workload", "runs", "cpus", "memory_mib", "rr_quantum", "runner",
            "arch", "host_cpus", "qemu", "gcc")
    return (current["commit"] != previous["commit"]
            and all(k in current and current[k] == previous.get(k) for k in keys))


def baseline(current):
    for run in recent("ci", 12):
        if run["conclusion"] != "success" or run["head_sha"] == current["commit"]:
            continue
        candidate = metrics(run, benchmark_only=True).get("benchmark-results")
        if candidate and compatible(current, candidate):
            return candidate
    return None


def compare(current, previous, threshold):
    lines = ["## Scheduler measurements", "",
             f"{current['cpus']} harts · {current['runs']} "
             f"{'run' if current['runs'] == 1 else 'runs'} per mode · "
             f"{current['runs'] * 15} wakeups per mode", "",
             "| Mode | Median CPU ticks | Median response | P95 extra wake ticks |",
             "| --- | ---: | ---: | ---: |"]
    for name, sample in current["modes"].items():
        s = sample["stats"]
        lines.append(f"| {name} | {s['cpu']['median']} | {s['interactive']['median']} "
                     f"| {sample['p95_wake']} |")
    warnings = []
    if not previous or not compatible(current, previous):
        lines.extend(["", "No matching prior successful main benchmark. Historical check skipped."])
        return lines, warnings
    lines.extend(["", f"### MLFQ vs {previous['commit'][:12]}", "",
                  "| Metric | Previous | Current | Change |", "| --- | ---: | ---: | ---: |"])
    for key in ("cpu", "interactive", "p95_wake"):
        def value(report):
            mode = report["modes"]["MLFQ"]
            return mode[key] if key == "p95_wake" else mode["stats"][key]["median"]
        old, new = value(previous), value(current)
        change = f"{100*(new-old)/old:+.1f}%" if old else f"{new-old:+g} ticks"
        lines.append(f"| {key} | {old} | {new} | {change} |")
        if new > old * (1 + threshold):
            warnings.append(f"MLFQ {key} increased by {change} from {previous['commit'][:12]}")
    lines.extend([""] + [f"- {w}" for w in warnings])
    return lines, warnings


def collect(source=None):
    if source:
        runs = json.loads((source / "runs.json").read_text())
    else:
        runs = recent("ci", 20) + recent("release", 5)
    history = []
    for run in runs:
        if source:
            jobs = json.loads((source / f"{run['id']}.json").read_text())
            reports = {}
        else:
            jobs = api(f"runs/{run['id']}/attempts/{run['run_attempt']}/jobs?per_page=100")["jobs"]
            reports = metrics(run)
        row = summarize(run, jobs)
        if "image-metrics" in reports:
            row["image_bytes"] = reports["image-metrics"]["bytes"]
        if "benchmark-results" in reports:
            row["benchmark"] = compact(reports["benchmark-results"])
        history.append(row)
    return sorted(history, key=lambda r: r["timestamp"])


def compact(report):
    return {**report, "modes": {name: {"stats": m["stats"], "p95_wake": m["p95_wake"]}
                                for name, m in report["modes"].items()}}


def render(data, output):
    output.mkdir(parents=True, exist_ok=True)
    template = Path(__file__).with_name("dashboard.html").read_text(encoding="utf-8")
    payload = json.dumps(data, ensure_ascii=True, allow_nan=False)
    (output / "history.json").write_text(payload + "\n", encoding="utf-8")
    page = template.replace("__METRICS__", payload.replace("<", "\\u003c"))
    (output / "index.html").write_text(page, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    check = commands.add_parser("compare")
    check.add_argument("--current", type=Path, default=Path("benchmark.json"))
    check.add_argument("--baseline", type=Path)
    check.add_argument("--threshold", type=float, default=0.15)
    check.add_argument("--strict", action="store_true")
    report = commands.add_parser("dashboard")
    report.add_argument("--api-dir", type=Path, help="Offline run and job API snapshots")
    report.add_argument("--history", type=Path, help="Previously exported history.json")
    report.add_argument("--lab", type=Path, help="Local cpu-*.json and ci_comparison.json")
    report.add_argument("--output", type=Path, default=Path("performance-output/site"))
    args = parser.parse_args()
    if args.action == "compare":
        if not 0 <= args.threshold <= 10:
            parser.error("threshold must be between 0 and 10")
        current = json.loads(args.current.read_text())
        try:
            previous = json.loads(args.baseline.read_text()) if args.baseline else baseline(current)
        except (subprocess.SubprocessError, OSError, ValueError, KeyError) as error:
            if args.strict:
                raise
            print(f"::warning::Unable to load benchmark history: {error}")
            previous = None
        lines, warnings = compare(current, previous, args.threshold)
        summary = "\n".join(lines) + "\n"
        print(summary)
        if os.getenv("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as dest:
                dest.write(summary)
        for msg in warnings:
            print(f"::warning::{msg}")
        return int(args.strict and (bool(warnings) or not previous or not compatible(current, previous)))
    if args.history:
        data = json.loads(args.history.read_text())
    else:
        data = {"repo": os.getenv("GITHUB_REPOSITORY", "Boy1Lane/xv6-edr-mlfq"),
                "history": collect(args.api_dir)}
    if args.lab:
        profiles = sorted(args.lab.glob("cpu-*.json"))
        if profiles:
            data["profiles"] = [json.loads(p.read_text()) for p in profiles]
        for name in ("ci_comparison", "docker_comparison"):
            path = args.lab / (name + ".json")
            if path.exists():
                data[name] = json.loads(path.read_text())
    render(data, args.output)
    print(f"Wrote {args.output / 'index.html'}")


if __name__ == "__main__":
    sys.exit(main())
