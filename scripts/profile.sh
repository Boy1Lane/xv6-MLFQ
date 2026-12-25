#!/usr/bin/env bash
# Use a private source copy. The caller's development kernel and disk stay intact.
set -euo pipefail
cpus=${1:-3}
runs=${2:-20}
[[ "$cpus" =~ ^[1-8]$ && "$runs" =~ ^([1-9][0-9]?|100)$ ]] || exit 2
dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
out="$PWD/performance-output"
mkdir -p "$out"
cp -R Makefile README.md LICENSE user kernel mkfs docs scripts tests "$dir/"
export GIT_DIR GIT_WORK_TREE
GIT_DIR=$(git rev-parse --absolute-git-dir)
GIT_WORK_TREE=$dir
cd "$dir"
bash scripts/package.sh v0.0.0-profile
python3 scripts/release.py unpack v0.0.0-profile prebuilt
make kernel/kernel SCHED_MODE=1 BENCH_RR_ONE=1
cp kernel/kernel prebuilt/kernel-rr-one
if ! python3 scripts/test-xv6.py benchmark --prebuilt prebuilt --rr-one --cpus "$cpus" --runs "$runs"; then
  if [[ -f test-xv6.out ]]; then cp test-xv6.out "$out/cpu-$cpus.log"; fi
  exit 1
fi
cp benchmark.json "$out/cpu-$cpus.json"
