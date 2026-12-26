#!/usr/bin/env bash
# Run from a clean checkout. Both modes share one immutable userland.
set -euo pipefail
version=${1:?Usage: bash scripts/package.sh v1.2.3}
python3 scripts/release.py check-version "$version"

# The verifier embeds this key in the public ELF. Never import a CI secret.
unset EDR_SIGNING_KEY
export SOURCE_DATE_EPOCH
SOURCE_DATE_EPOCH=$(git log -1 --format=%ct)
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT

make clean
make -j"${BUILD_JOBS:-2}" kernel/kernel fs.img SCHED_MODE=0
cp kernel/kernel "$stage/kernel-mlfq"
cp kernel/kernel.sym "$stage/kernel-mlfq.sym"
cp fs.img LICENSE README.md docs/ARCHITECTURE.md "$stage/"
make -j"${BUILD_JOBS:-2}" kernel/kernel SCHED_MODE=1 BENCH_RR_ONE=0
cp kernel/kernel "$stage/kernel-rr"
cp kernel/kernel.sym "$stage/kernel-rr.sym"
if cmp -s "$stage/kernel-mlfq" "$stage/kernel-rr"; then
  echo "Scheduler binaries must differ" >&2
  exit 1
fi

{
  echo "version=$version"
  echo "commit=$(git rev-parse HEAD)"
  echo "source_date_epoch=$SOURCE_DATE_EPOCH"
  echo "signing_mode=dev-default"
  riscv64-unknown-elf-gcc --version | sed -n '1s/^/gcc=/p'
  qemu-system-riscv64 --version | sed -n '1s/^/qemu=/p'
} > "$stage/BUILD_INFO.txt"

mkdir -p dist
archive="xv6-edr-mlfq-$version-riscv64.tar.gz"
tar --sort=name --mtime="@$SOURCE_DATE_EPOCH" --owner=0 --group=0 \
    --numeric-owner --mode=0644 -C "$stage" -cf - . | gzip -n > "dist/$archive"
(cd dist && sha256sum "$archive" > SHA256SUMS)
cat dist/SHA256SUMS
