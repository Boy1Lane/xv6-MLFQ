#!/usr/bin/env python3
"""Render a Markdown benchmark summary and optionally gate regressions in CI."""

import argparse
import csv
import math
import os
from pathlib import Path
import sys

REQUIRED_COLUMNS = {"mode", "metric", "runs", "min", "median", "max", "stdev"}
REQUIRED_MODES = ("MLFQ", "RR")
REQUIRED_METRICS = ("cpu", "interactive", "latency")


def parse_csv(csv_path: Path) -> dict[str, dict[str, dict[str, str]]]:
  if not csv_path.is_file():
    raise ValueError(f"Benchmark CSV not found: {csv_path}")

  data: dict[str, dict[str, dict[str, str]]] = {}
  with csv_path.open("r", encoding="utf-8", newline="") as handle:
    reader = csv.DictReader(handle)
    fieldnames = set(reader.fieldnames or [])
    missing_cols = sorted(REQUIRED_COLUMNS - fieldnames)
    if missing_cols:
      raise ValueError(
          f"Benchmark CSV missing required columns: {', '.join(missing_cols)}"
      )

    for row in reader:
      mode = (row.get("mode") or "").strip()
      metric = (row.get("metric") or "").strip()
      if mode not in REQUIRED_MODES or metric not in REQUIRED_METRICS:
        raise ValueError(f"Unexpected benchmark entry: {mode}/{metric}")
      if metric in data.get(mode, {}):
        raise ValueError(f"Duplicate benchmark entry: {mode}/{metric}")
      entry = {k: (row.get(k) or "").strip() for k in REQUIRED_COLUMNS}
      lo, mid, hi, std = (float(entry[k]) for k in ("min", "median", "max", "stdev"))
      if (not all(math.isfinite(x) for x in (lo, mid, hi, std))
          or not 0 <= lo <= mid <= hi or std < 0
          or (metric != "latency" and lo == 0) or int(entry["runs"]) <= 0):
        raise ValueError(f"Invalid benchmark values: {mode}/{metric}")
      data.setdefault(mode, {})[metric] = entry

  for mode in REQUIRED_MODES:
    for metric in REQUIRED_METRICS:
      if mode not in data or metric not in data[mode]:
        raise ValueError(
            f"Benchmark CSV missing required entry for mode={mode}, metric={metric}"
        )

  if len({int(row["runs"]) for metrics in data.values() for row in metrics.values()}) != 1:
    raise ValueError("Inconsistent benchmark run counts")
  return data


def _fmt_num(raw: str) -> str:
  val = float(raw)
  return f"{int(val)}" if val.is_integer() else f"{val:.1f}"


def _fmt_cell(entry: dict[str, str]) -> str:
  median = _fmt_num(entry["median"])
  min_v = _fmt_num(entry["min"])
  max_v = _fmt_num(entry["max"])
  stdev = float(entry["stdev"])
  return f"**{median}** (`{min_v}–{max_v}`, ±{stdev:.2f})"


def build_report(
    data: dict[str, dict[str, dict[str, str]]],
    check_regression: bool,
    max_cpu_ratio: float,
) -> tuple[str, list[str]]:
  mlfq_cpu = float(data["MLFQ"]["cpu"]["median"])
  rr_cpu = float(data["RR"]["cpu"]["median"])
  mlfq_int = float(data["MLFQ"]["interactive"]["median"])
  rr_int = float(data["RR"]["interactive"]["median"])
  mlfq_lat = float(data["MLFQ"]["latency"]["median"])
  rr_lat = float(data["RR"]["latency"]["median"])

  runs = data["MLFQ"]["cpu"]["runs"] or data["RR"]["cpu"]["runs"]

  cpu_ratio = (mlfq_cpu / rr_cpu) if rr_cpu > 0 else float("inf")
  cpu_comp = f"{cpu_ratio:.2f}× RR ticks (limit ≤ {max_cpu_ratio:.2f}×)"

  if mlfq_int > 0:
    int_speedup = rr_int / mlfq_int
    int_comp = f"{int_speedup:.2f}× faster interactive response"
  else:
    int_comp = "MLFQ median is 0 ticks"

  lat_delta = mlfq_lat - rr_lat
  lat_comp = f"{lat_delta:+.1f} ticks vs RR"

  failures: list[str] = []
  if check_regression:
    if mlfq_int >= rr_int:
      failures.append(
          f"Interactive response regression: MLFQ median ({mlfq_int:.2f} ticks) "
          f"must be strictly lower than RR median ({rr_int:.2f} ticks)."
      )
    if rr_cpu <= 0 or mlfq_cpu > rr_cpu * max_cpu_ratio:
      failures.append(
          f"CPU throughput regression: MLFQ median ({mlfq_cpu:.2f} ticks) "
          f"exceeds {max_cpu_ratio:.2f}× RR median ({rr_cpu:.2f} ticks)."
      )

  lines = [
      "## MLFQ vs Round-Robin Benchmark Summary",
      "",
      f"Aggregated across **{runs}** runs per scheduler mode (lower ticks is better):",
      "",
      "| Metric | MLFQ (median, min–max, stdev) | Round-Robin (median, min–max, stdev) | Comparison |",
      "| :--- | :---: | :---: | :--- |",
      f"| CPU-bound throughput (`bench_rr`, ticks) | {_fmt_cell(data['MLFQ']['cpu'])} | {_fmt_cell(data['RR']['cpu'])} | {cpu_comp} |",
      f"| Interactive response (`bench_int`, ticks/iter) | {_fmt_cell(data['MLFQ']['interactive'])} | {_fmt_cell(data['RR']['interactive'])} | {int_comp} |",
      f"| Extra dispatch latency (ticks) | {_fmt_cell(data['MLFQ']['latency'])} | {_fmt_cell(data['RR']['latency'])} | {lat_comp} |",
  ]

  if check_regression:
    status = "PASS" if not failures else "FAIL"
    lines.extend(["", f"**Regression Gate:** `{status}`"])
    for failure in failures:
      lines.append(f"- {failure}")

  lines.append("")
  return "\n".join(lines), failures


def main() -> int:
  parser = argparse.ArgumentParser(
      description="Generate a Markdown summary from benchmark_results.csv."
  )
  parser.add_argument(
      "--csv",
      default="benchmark_results.csv",
      help="Path to benchmark CSV file (default: benchmark_results.csv)",
  )
  parser.add_argument(
      "--output",
      default="",
      help="Optional file path to write the Markdown summary to",
  )
  parser.add_argument(
      "--check-regression",
      action="store_true",
      help="Exit non-zero if MLFQ regresses against RR baseline",
  )
  parser.add_argument(
      "--max-cpu-ratio",
      type=float,
      default=1.5,
      help="Maximum allowed MLFQ/RR CPU-bound median tick ratio (default: 1.5)",
  )
  parser.add_argument("--expected-runs", type=int, help="Require this many samples per metric")
  args = parser.parse_args()
  if not math.isfinite(args.max_cpu_ratio) or args.max_cpu_ratio <= 0:
    parser.error("--max-cpu-ratio must be finite and positive")

  try:
    data = parse_csv(Path(args.csv))
    if args.expected_runs is not None and int(data["MLFQ"]["cpu"]["runs"]) != args.expected_runs:
      raise ValueError(f"Expected {args.expected_runs} runs per metric")
  except ValueError as exc:
    print(f"::error::{exc}", file=sys.stderr)
    return 1

  markdown, failures = build_report(
      data,
      check_regression=args.check_regression,
      max_cpu_ratio=args.max_cpu_ratio,
  )

  if args.output:
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(markdown, encoding="utf-8", newline="\n")
  else:
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if step_summary:
      with open(step_summary, "a", encoding="utf-8", newline="\n") as handle:
        handle.write(markdown)

  print(markdown)

  if failures:
    for failure in failures:
      print(f"::error::{failure}", file=sys.stderr)
    return 1

  return 0


if __name__ == "__main__":
  sys.exit(main())
