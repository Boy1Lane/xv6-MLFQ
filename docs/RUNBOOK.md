# Release validation and rollback

Run the commands from the repository root on Linux or WSL. Use a clean checkout for packaging. The build requires Git, GNU make, Bash, tar, gzip, Python 3.10+, the RISC-V toolchain and QEMU as provided in the development container. Remote deployment also needs an authenticated GitHub CLI with [attestation verification](https://cli.github.com/manual/gh_attestation_verify).

## Validate a local build

Packaging runs `make clean`. Back up any working `fs.img` first. Use a fresh output directory for each unpack operation.

```bash
python3 -m unittest discover -s tests -p 'test_*.py'
bash scripts/package.sh v0.1.0-rc.1
python3 scripts/release.py unpack v0.1.0-rc.1 prebuilt
python3 scripts/test-xv6.py --prebuilt prebuilt smoke
python3 scripts/test-xv6.py --prebuilt prebuilt all
python3 scripts/test-xv6.py --prebuilt prebuilt -q usertests
python3 scripts/test-xv6.py --prebuilt prebuilt benchmark
python3 scripts/ci_summary.py --check-regression --expected-runs 5
```

Each test uses a private disk. The persistent log test reuses that disk across its two boots. The kernel banner identifies MLFQ or RR. Smoke checks verify the expected mode, whitelist, daemon and shell command output.

The package includes kernel binaries, symbols, a pristine disk, documentation and build metadata. Timestamps come from the commit. Compare `dist/SHA256SUMS` across two builds of the same tag and commit in the same checkout and toolchain. Different toolchains and absolute compiler paths can change the bytes. The whitelist HMAC key is public in the ELF. Never reuse a sensitive signing key here.

## Publish

1. Run **Release & Supply-Chain Publish** manually with a candidate version. Verify the job summaries and download `release-dist` for inspection. Manual runs never publish.
2. To publish, push a reviewed tag such as `v1.2.3` or `v1.2.3-rc.1`. Use a new tag for each release. The accepted format excludes build metadata. Restrict tag creation to release maintainers in repository settings.
3. Check the image digest, release tarball, checksum and attestations. Stable images receive version, major.minor and latest tags. Prereleases receive only their exact version. Prefer immutable digests for recovery.

CI verifies each tarball against the original build job's SHA-256. The release job can start only after image scanning, all tests, benchmark, image publication and image attestation succeed. Registry pushes and GitHub Releases are separate operations. If publication fails partway through, inspect the registry and the release page before retrying. A pushed image may exist without a release. Do not move a published Git tag.

## Diagnose reparent failures

Run `python3 scripts/test-xv6.py --prebuilt prebuilt --cpus 1 reparent` and repeat with three harts. Check the QEMU log for a failed fork, a wrong wait PID or a panic. In a diagnostic build, dump the process table on allocation failure. A runnable, demoted init alongside many zombie grandchildren indicates starvation of the orphan reaper. MLFQ returns runnable init to Q0 on adoption or child exit under the process lock. The normal wait path still reaps each zombie. The single-hart check supplements the full quick suite and uses the same packaged kernel.

## Activate a published release

```bash
python3 scripts/release.py deploy v1.2.3
python3 scripts/release.py boot
python3 scripts/release.py boot --mode rr
```

Replace the example tag with a published version. Forks can supply `--repo owner/repo` to `deploy`. The tool downloads the archive and checksum, verifies the attestation against the repository, release workflow and source tag, checks the checksum and version, then boots both modes. It replaces `.xv6-releases/state.json` atomically only after both pass. A failed deployment leaves the active version unchanged.

For a trusted local build, use `python3 scripts/release.py deploy v0.1.0-rc.1 --local dist`. This bypasses GitHub provenance checks. Only use this option for bundles you built yourself.

## Roll back

```bash
python3 scripts/release.py rollback
python3 scripts/release.py boot
```

Rollback checks the cached archive digest and re-runs both smoke tests before switching versions. It requires two distinct successful deployments. If there is no previous version, deploy a known-good published tag. Keep the cache and state file together and run one deployment at a time.

This changes the local QEMU selection for future boots. It leaves live VMs, remote tags and registry aliases untouched. Exit an interactive QEMU session with Ctrl-A then X. Each boot discards guest writes on exit. Keep using `make qemu` for a persistent development disk.

## Diagnose a failure

| Symptom | Action |
| --- | --- |
| Kernel boot or workload failure | Download the failed job's `qemu-failure-log-*` artifact and inspect `test-xv6.out`. Reproduce with the same bundle and test name. |
| Missing or incorrect checksum, version or provenance | Stop promotion. Re-download from the intended tag and confirm the workflow identity. |
| Benchmark gate failure | Review the CSV and chart. CI requires five samples, a lower interactive median than RR and CPU completion time at most 1.5 times RR. |
| Image identity mismatch or fixable CRITICAL finding | Inspect the original build and scan. Rebuild from reviewed sources and run all checks again. |
| Release unavailable | Boot the last verified local version or roll back. Use the last verified image digest for the toolchain. |

## Performance alerts

The **Performance dashboard** artifact contains `index.html` and `history.json`. Select the affected commit and a successful reference with matching job scope. Check elapsed time and summed runner minutes separately. Inspect individual durations before attributing a change to the scheduler or cache. For scheduler warnings, download both benchmark artifacts and follow [the comparison procedure](CI_PERFORMANCE.md). Missing history leaves the mandatory RR check in place.
