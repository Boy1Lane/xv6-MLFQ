# `xv6-edr-mlfq`: Cycle-Accurate MLFQ Scheduler & Lineage-Aware Kernel EDR for RISC-V

[![CI Build & Test Verification](https://github.com/Boy1Lane/xv6-edr-mlfq/actions/workflows/ci.yml/badge.svg)](https://github.com/Boy1Lane/xv6-edr-mlfq/actions/workflows/ci.yml)
[![Code Quality & Style Check](https://github.com/Boy1Lane/xv6-edr-mlfq/actions/workflows/lint.yml/badge.svg)](https://github.com/Boy1Lane/xv6-edr-mlfq/actions/workflows/lint.yml)
[![Release & Supply-Chain Publish](https://github.com/Boy1Lane/xv6-edr-mlfq/actions/workflows/release.yml/badge.svg)](https://github.com/Boy1Lane/xv6-edr-mlfq/actions/workflows/release.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Architecture: RISC-V 64](https://img.shields.io/badge/Architecture-RISC--V%2064bit-blue.svg)](https://riscv.org/)

**xv6-edr-mlfq** is a systems and kernel-security research extension of MIT's **xv6 RISC-V** teaching operating system. It replaces the default round-robin scheduler with an SMP-safe, cycle-accurate **3-level Multi-Level Feedback Queue (MLFQ)** and integrates an in-kernel **Endpoint Detection and Response (EDR)** subsystem featuring lineage-based fork-bomb containment, boot-verified **HMAC-SHA256** binary identity, tamper-resistant persistent logging, and an isolated userland response daemon.

---

## Core Architecture

```mermaid
graph TD
    subgraph "User Space"
        Daemon["edr_daemon (Singleton edr_trusted, PID 2)"]
        Shell["Root Console sh (edr_admin built-ins)"]
        Monitor["ps_monitor (CLI Snapshot / Live Poll)"]
        Workloads["User Processes (Untrusted Lineages)"]
        LogFile["/edr.log & /edr.log.1 (Inode-Protected)"]
    end

    subgraph "Kernel Space (RISC-V Sv39 SMP)"
        subgraph "MLFQ Scheduler"
            Q0["Queue 0 (Quantum: 1 tick)"]
            Q1["Queue 1 (Quantum: 4 ticks)"]
            Q2["Queue 2 (Quantum: 8 ticks, RR)"]
            Cycle["r_time() Anti-Gaming + CPU-0 Aging"]
        end

        subgraph "EDR & Integrity Engine"
            HMAC["Exec SHA-256 + Boot HMAC-SHA256 Whitelist"]
            Detectors["3-Tier Detector (Fork Rate / Lineage / Global Pressure)"]
            RingBuf["Blocking Sequence Ring Buffer (alert_lock + alert_read_lock)"]
            Contain["Lineage Quarantine & Watchdog Sweep"]
        end
    end

    Workloads -->|fork / exec| Detectors
    Workloads -->|exec ELF| HMAC
    Detectors -->|Threshold Exceeded| Contain
    Detectors -->|Push Alert| RingBuf
    RingBuf -->|sys_get_security_alerts| Daemon
    Daemon -->|O_APPEND + Rotate| LogFile
    Shell -->|sys_edr_ctl / sys_unquarantine| Contain
    Monitor -->|sys_proc_info| Q0
```

---

## Key Capabilities

### 1. Multi-Level Feedback Queue (MLFQ) CPU Scheduler
* **3 Priority Queues**: Queue 0 (`1` tick), Queue 1 (`4` ticks), Queue 2 (`8` ticks), with per-CPU round-robin scan cursors (`rr_cursor[]`).
* **Cycle-Accurate Anti-Gaming**: Tracks RISC-V `rdtime` execution cycles (`run_cycles`) across both `mlfq_tick()` and `sched()` context switches, defeating workloads that `sleep(1)` or `yield()` just before timer interrupts.
* **Preemption & Anti-Starvation Aging**: `has_higher_priority()` triggers immediate preemption (ignoring quarantined tasks), while CPU 0 runs `promote_all()` every `100` ticks inside `clockintr()`.
* **Compile-Time Round-Robin Baseline**: Supports reproducible A/B benchmarking via `SCHED_MODE=1` (`make qemu-rr`).

### 2. Endpoint Detection & Response (EDR) Subsystem
* **Boot-Verified HMAC-SHA256 Binary Whitelist**: `scripts/gen-whitelist.sh` hashes built executables and signs the table with RFC 2104 HMAC-SHA256; `main()` verifies the signature fail-closed (`panic()` on mismatch) and `kexec()` hashes ELF inodes under `ilock(ip)` to prevent TOCTOU swaps.
* **Privilege Separation (No Confused Deputy)**: `edr_trusted` is restricted to a singleton `/edr_daemon` spawned directly by `initproc`; `edr_admin` is restricted to the root console `sh` (providing `edr-mode <enforce|hold>` and `edr-release <pid>` built-ins) and is never inherited across `fork()`. A one-shot `spawned_by_init` flag (set only when `initproc` calls `kfork()` and consumed on `kexec()`) blocks reparented orphans from escalating via `exec("/sh")` or `exec("/edr_daemon")`.
* **3-Tier Containment with Lineage Tracking (`edr_root_pid`)**:
  * **Tier 1 (Fork Rate)**: Detects 6 forks within an adaptive window (`8` ticks idle, tightening down to `4` ticks under legitimate whitelisted EMA load); escalates from `WARN` to full-lineage `QUARANTINED` after 2 bursts.
  * **Tier 2 (Lineage Volume)**: Tracks `edr_root_pid` across `fork()`, `reparent()`, and untrusted `exec()`, immediately quarantining any lineage reaching `16` live processes—defeating both binary-tree and orphan-reparent bombs.
  * **Tier 3 (Global PID Pressure)**: Two-stage system-wide limiter (`48` WARN + fork denial, `56` hard quarantine) against distributed multi-lineage attacks.
* **Blocking Telemetry & Tamper-Resistant `/edr.log`**: Monotonic 64-bit sequence-numbered ring buffer (`64` entries, `sleep`/`wakeup` delivery, overflow tracking via `alerts_dropped`); atomic `O_APPEND` writes in `filewrite()`, `/edr.log` -> `/edr.log.1` rotation, inode and pre-open/reboot path checks (`sys_open`, `sys_link`, `sys_unlink`) blocking untrusted write/create/truncate/unlink/hardlink, and kernel `sys_kill()` protection for `initproc` and `edr_daemon`.
* **Quarantine Watchdog**: CPU 0 force-kills processes stranded in quarantine past `120` ticks so leaked proc slots recover even if the daemon is unavailable.

---

## Performance Benchmarks (`-smp 3`, QEMU TCG)

[Performance measurements and dashboard guide](docs/CI_PERFORMANCE.md) covers the current multi-CPU experiments, one-tick RR sensitivity check, per-wakeup P95, CI timings and raw data. To open the offline report, run `python3 scripts/performance.py dashboard --history docs/performance-snapshot.json` and open `performance-output/site/index.html`.

The earlier reference measurements below used 5 repetitions per workload in one VM per scheduler mode (RR quantum 4 ticks) on QEMU RISC-V (`-smp 3`, `128M` RAM, host TCG emulation; see `scripts/test-xv6.py benchmark`, generated via `make test-benchmark`):

| Metric | MLFQ (median, min–max, stdev) | Round-Robin (median, min–max, stdev) | Comparison |
| :--- | :---: | :---: | :---: |
| **CPU-bound throughput** (`bench_rr`, 4 workers) | **8 ticks** (`8–8`, ±0.00) | 8 ticks (`8–9`, ±0.45) | Matches RR throughput |
| **Interactive response / iter** (`bench_int`, 6 background workers, `sleep(2)`) | **2.0 ticks** (`2.0–2.4`, ±0.18) | 6.3 ticks (`4.5–6.5`, ±0.86) | **~3.15× faster response** |
| **Extra dispatch latency** (across 15 wakeups) | **0 ticks** (`0–6`, ±2.68) | 65 ticks (`38–68`, ±12.86) | Median below one tick of resolution |

---

## Quickstart

### Option A: Docker (Ubuntu 24.04 + RISC-V Toolchain + QEMU)

Pull the prebuilt container image published to GHCR on `main` (non-root `ubuntu` user, RISC-V toolchain, QEMU, and linters):

```bash
docker pull ghcr.io/boy1lane/xv6-edr-mlfq:main
docker run --rm -it -v "$PWD:/workspace" ghcr.io/boy1lane/xv6-edr-mlfq:main /bin/bash
```

Or build locally with Docker Compose:

```bash
git clone https://github.com/Boy1Lane/xv6-edr-mlfq.git
cd xv6-edr-mlfq

# Interactive container shell
docker compose -f docker/docker-compose.yml run --rm xv6-dev

# Or execute the unit + QEMU verification suite directly in Docker
make docker-test
```

### Option B: Native Linux / WSL2

```bash
sudo apt-get update
sudo apt-get install -y build-essential gcc-riscv64-unknown-elf binutils-riscv64-unknown-elf \
  qemu-system-misc clang-format perl python3 python3-matplotlib

# Boot with MLFQ Scheduler (default -smp 3)
make qemu

# Boot with Round-Robin Baseline
make qemu-rr
```

---

## Verification & Test Targets

```bash
make test-unit            # Host C unit tests: FIPS 180-4 SHA-256, RFC 4231 HMAC-SHA256, ct_memcmp
make test                 # Host unit tests + full QEMU security/scheduler suite
make test-edr             # Classic rapid fork-bomb detection & quarantine (multitest)
make test-evasion         # Binary-tree & orphan-reparent evasion tests (bomb_tree, bomb_orphan)
make test-security        # Boot HMAC check, privilege separation, orphan sh, daemon & /edr.log protection (spoof_test)
make test-mlfq            # Q0->Q2 demotion, cycle-accurate anti-gaming (mlfq_gamer), aging (mlfq_aging)
make test-false-positive  # Legitimate I/O & paced multi-process load (stressfs, legit_load)
make test-unquarantine    # Hold-mode policy + root-shell edr-release flow (bomb once)
make test-global-pressure # Distributed multi-lineage PID pressure limiter (pressure)
make test-persistent-log  # /edr.log persistence across QEMU reboot without fs.img reset
make test-usertests       # Core MIT xv6 regression suite (usertests -q)
make test-benchmark       # 5-run MLFQ vs RR benchmark (generates benchmark_results.csv & plot)
make benchmark-profile CPUS=3 RUNS=20  # Isolated MLFQ / RR4 / RR1 profile
make ci-compare PREBUILT=prebuilt      # Three paired serial / parallel test measurements
make fmt-check            # Verify clang-format compliance across all owned C/H sources
make lint-c               # Run cppcheck static analysis across all owned C/H sources
```

---

## CI/CD & Supply-Chain Integrity

The workflows pin external actions to commit SHAs and default to read-only repository access. Dependabot tracks actions and the Docker base image.

| Event | Checks and delivery |
| --- | --- |
| Pull request to `main` or `master` | Lint, host and release tooling tests, QEMU boot checks, three parallel test shards on one runner, single-hart reparent and SMP quick usertests, Docker smoke test and Trivy. Adding `run-benchmark` starts a run with benchmarks. |
| Push to `main` or `master` | Same checks plus a five-run benchmark gate. Only `main` promotes the scanned image to GHCR under `main` and `sha-<short-sha>`. |
| Release workflow dispatched manually | Test a candidate with all gates, including the benchmark. No registry or release publishing, even when dispatched against a tag. |
| Push a valid release tag such as `v1.2.3` | Reuse the full CI workflow, push and attest the scanned image, then attest and publish the tested tarball and `SHA256SUMS`. |

CI packages both kernels and one pristine filesystem once. Each QEMU job verifies the original archive digest and boots a private disk copy. BuildKit exports one compressed OCI archive. CI checks its config digest against the Docker image ID used for smoke tests and Trivy. After all gates pass, a separate job checks the manifest digest, copies the compressed layers to GHCR with Skopeo and attests the same digest. The Docker toolchain smoke build is separate from the release bundle.

The benchmark job uploads raw samples in `benchmark.json` alongside the existing CSV and chart. It warns about changes against comparable successful main builds. The original MLFQ vs RR checks remain mandatory. The separate **Performance dashboard** workflow publishes an Actions artifact after trusted pushes. Use **Manual CI** in the dashboard to compare median and P95 pipeline, runner and APT times across repeated runs by commit. See [sampling and daily cache behavior](docs/CI_PERFORMANCE.md#measuring-apt-and-pipeline-latency). GitHub Pages is opt-in. The manual **Scheduler profiling** workflow runs a 1–4 CPU matrix outside release gates.

The whitelist key is embedded in both kernels. Packaging always uses the public development key and ignores `EDR_SIGNING_KEY`. Release authenticity comes from GitHub attestations. See the [release and rollback runbook](docs/RUNBOOK.md) for local testing, provenance checks, and recovery.

Verify downloaded release artifacts or container images with:

```bash
sha256sum -c SHA256SUMS
gh attestation verify xv6-edr-mlfq-v1.0.0-riscv64.tar.gz --repo Boy1Lane/xv6-edr-mlfq
gh attestation verify "oci://ghcr.io/boy1lane/xv6-edr-mlfq@${IMAGE_DIGEST}" --repo Boy1Lane/xv6-edr-mlfq
```

---

## Threat Model & Honest Non-Goals

`xv6-edr-mlfq` operates within the architectural constraints of MIT xv6 and is explicit about what it does and does not defend against:

* **In-Scope Threats**: Unprivileged user-space DoS via rapid `fork()` floods, binary-tree and orphan-reparent tree expansion, distributed multi-lineage PID exhaustion, scheduler priority gaming (`yield()` / short `sleep()` loops), binary path spoofing (`exec` filename swaps), orphan-reparent privilege escalation (`exec("/sh")`), unprivileged daemon termination or `/edr.log` tampering, and Confused Deputy administrative unquarantine.
* **Out-of-Scope / Non-Goals**:
  * **No Multi-User UID / DAC / MAC Model**: Stock xv6 is single-user without kernel credentials or file permissions beyond read/write open flags; privilege separation here uses binary identity (`HMAC-SHA256`) plus direct-fork `initproc` binding (`spawned_by_init`) rather than UIDs.
  * **Symmetric Whitelist Key vs. Hardware Root of Trust**: Build-time HMAC-SHA256 proves table integrity against accidental corruption or naive binary patching, but because the symmetric verification key resides in the kernel image, an attacker with full disk/kernel image write access outside QEMU could re-sign `kernel/whitelist.h`. Production systems require asymmetric signatures (e.g., Ed25519 public key in kernel, CI-held private key) and TPM measured boot.
  * **QEMU TCG Timing**: Timer ticks (`1,000,000` cycles) and instruction execution run under QEMU software emulation (`-smp 3`), which reflects emulator scheduling dynamics rather than bare-metal hardware cache/bus effects.

---

## Documentation & License

* [Architectural Specification](docs/ARCHITECTURE.md) — Subsystems, data structures, lock ordering, and state machines.
* [Design Document](DESIGN.md) — Threat model, design trade-offs, benchmark evaluation, and future work.
* [Contributing Guidelines](CONTRIBUTING.md) — Formatting, commit style, and verification checks.
* Licensed under the [MIT License](LICENSE).
