# Changelog

All notable changes to `xv6-edr-mlfq` are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and releases follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Per-wakeup latency samples, P95 and build metadata for scheduler benchmarks. The manual profile workflow compares MLFQ, standard RR and one-tick RR across one to four harts.
- Historical MLFQ comparison, GitHub Actions time and image metrics, serial versus parallel QEMU experiments and a self-contained [performance dashboard](docs/CI_PERFORMANCE.md).
- The release workflow runs full CI on the packaged kernels, verifies the archive digest across jobs and publishes the attested tarball after GHCR promotion. Manual runs only validate candidates.
- `scripts/release.py` verifies release provenance, tests both QEMU boot modes and supports local rollback to the previous verified bundle. See [the runbook](docs/RUNBOOK.md).
- **Benchmark Step Summary & regression gate** (`scripts/ci_summary.py`): renders Markdown comparison tables to `$GITHUB_STEP_SUMMARY` and verifies MLFQ interactive latency strictly beats Round-Robin while guarding CPU throughput regressions.
- **Static analysis & linting**: added `make lint-c` (`cppcheck --platform=unix64 -U_WIN32`), `shellcheck`, Python AST checks, YAML validation, and `hadolint` in `.github/workflows/lint.yml`, plus `cppcheck` and `shellcheck` inside the Docker image for dev/CI parity.
- **Container hardening & supply-chain security**: pinned all external GitHub Actions to full commit SHAs, added least-privilege `permissions: contents: read` defaults across workflows, configured `docker/Dockerfile` with OCI labels and non-root `USER ubuntu`, integrated Buildx GHA layer caching and Trivy scanning (report `HIGH,CRITICAL`, gate `CRITICAL`), and added `.github/dependabot.yml`.
- **Governance**: added `.github/PULL_REQUEST_TEMPLATE.md` and `CHANGELOG.md`.

### Changed
- Public releases use the embedded development key. Packaging ignores external HMAC key overrides and uses the commit timestamp for archive metadata.
- Lint, the five-run benchmark, QEMU suites and the Trivy gate must succeed before image publication. CI transfers the scanned image between jobs and checks its identity before pushing.
- Failure logs include console history across commands in the failing VM. Adding the benchmark label now triggers a PR run.
- **Parallelized QEMU CI suites**: split `edr-mlfq-tests` into 3 `fail-fast: false` matrix shards (`edr-detection`, `edr-security-ops`, `mlfq-and-workloads`), removed duplicate `make test-unit` execution, added `if: failure()` uploads for `test-xv6.out`, and gated PR benchmark runs behind the `run-benchmark` label.
- **Resilient lint workflow**: aligned `lint.yml` with `setup-xv6-toolchain`'s APT archive caching, retry/timeout settings, and Ubuntu mirror fallback.
- **GHCR dev image publishing**: added `main`-branch container publishing (`docker-publish`) with SLSA provenance attestation after build and QEMU verification jobs succeed.

### Baseline Features (Pre-Release)
- SMP-safe, cycle-accurate 3-level MLFQ scheduler with `r_time()` anti-gaming, CPU-0 aging, and compile-time Round-Robin baseline (`SCHED_MODE=1`).
- Lineage-aware kernel EDR subsystem with 3-tier fork-bomb containment, boot-verified RFC 2104 HMAC-SHA256 binary whitelist, privilege separation (`edr_trusted` / `edr_admin` / `spawned_by_init`), blocking ring-buffer daemon, tamper-resistant `/edr.log` with rotation, and quarantine watchdog.
- Automated host crypto unit tests (`tests/test_crypto.c`) and QEMU security, scheduler, and 5-run benchmark harnesses (`scripts/test-xv6.py`).
