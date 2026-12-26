# Design Document: `xv6-edr-mlfq`

## 1. Threat Model & Goals

`xv6-edr-mlfq` hardens MIT's RISC-V xv6 kernel against user-space denial-of-service, privilege spoofing, and scheduler exploitation without sacrificing interactive responsiveness or breaking core OS invariants (`usertests`).

### Threats Addressed
1. **CPU Starvation & Scheduler Gaming**: CPU-bound tasks monopolizing cores, or adversarial tasks calling `yield()` / `sleep(1)` right before each timer interrupt to reset tick counters and stay in the highest priority queue.
2. **Fork Bombs & Tree Evasion**:
   * Tight-loop fork bombs exhausting `NPROC` (`64`).
   * Binary-tree bombs keeping per-process fork counts small (`<= 2` forks/process).
   * Orphan/reparent bombs where intermediate parents exit immediately so `reparent()` moves leaves onto `initproc`, hiding tree volume from naive `parent`-pointer walks.
   * Distributed multi-lineage bombs spanning multiple independent root processes.
3. **Privilege Spoofing & Forensic Tampering**: Renaming or copying privileged binaries (`edr_daemon`, `usertests`), abusing trusted utilities as Confused Deputies to unquarantine attack trees, killing the EDR daemon or `init`, or truncating/unlinking `/edr.log`.

### Explicit Non-Goals
* **Kernel Exploitation / Physical Disk Tampering**: Host-side modification of `kernel/kernel` or `fs.img` before boot is out of scope; the symmetric HMAC key in `kernel/whitelist.h` is embedded for build-time integrity verification rather than hardware-backed attestation (TPM / Ed25519).
* **Multi-Tenant UID Isolation**: xv6 lacks Unix UIDs/GIDs and filesystem ACLs; privilege separation relies on `edr_trusted`, `edr_admin`, and `is_whitelisted` capabilities bound at `kexec()`.

---

## 2. Key Design Decisions & Trade-Offs

### 2.1 Cycle-Accurate Anti-Gaming in `sched()` (`r_time()`)
* **Problem**: Counting only timer ticks (`ticks_used`) misses CPU bursts shorter than one 100 ms tick (`TICK_CYCLES = 1,000,000`).
* **Design**: Record `p->dispatch_time = r_time()` on dispatch in `scheduler()`, and accumulate `(r_time() - dispatch_time)` into `p->run_cycles` inside both `mlfq_tick()` and `sched()`. Both functions demote `p->priority` whenever `run_cycles >= quantum * TICK_CYCLES`.
* **Trade-Off**: Adds two CSR `rdtime` reads per context switch (negligible on RISC-V) in exchange for catching sub-tick `sleep(1)`/`yield()` gaming while keeping genuine microsecond I/O bursts in Queue 0.

### 2.2 CPU-0 Global Aging & Quarantine-Aware Preemption
* **Design**: `promote_all()` runs strictly on hart 0 inside `clockintr()` every `100` ticks (never inside `mlfq_tick()`, avoiding redundant SMP lock contention and missed aging when cores are idle at `wfi`), and skips `is_sandboxed == 2` processes. `has_higher_priority()` explicitly ignores `is_sandboxed == 2 && killed == 0` slots so quarantined processes never trigger spurious 1-tick preemptions.

### 2.3 Immutable Lineage Tracking (`edr_root_pid`)
* **Problem**: Walking `p->parent` misses orphan bombs once `reparent()` sets `parent = initproc`, and counting per-process forks misses binary trees (`<= 2` children/node).
* **Design**: On an untrusted process's first `kfork()` or untrusted `kexec()`, `edr_root_pid` is stamped with `p->pid` and propagated across `fork()`, surviving both `reparent()` and subsequent untrusted `exec()` calls. Tier-2 `count_lineage_processes(root_pid)` triggers immediate quarantine at `16` live processes.
* **Trade-Off**: `count_lineage_processes()` performs an `O(NPROC)` lock-per-slot scan (`NPROC = 64`), which is simple, race-free, and fast at xv6 scale, though larger process tables (`NPROC >> 1024`) would warrant an atomic per-lineage counter struct.

### 2.4 Window Tightening under Legitimate Load (Adaptive EMA)
* **Design**: Only whitelisted (`is_whitelisted != 0`) forks increment `edr_forks_in_window`, preventing attackers from poisoning the global baseline. On window rollover, CPU 0 updates `edr_fork_ema_x100` (`alpha = 25%`) using `__atomic_exchange_n`. When legitimate fork activity rises, `edr_fork_window()` **tightens** the Tier-1 rate window from `8` ticks down toward `4` ticks (`EDR_MIN_FORK_WINDOW_TICKS`): paced legitimate callers (`delta > 4`) stay clear of `delta <= window`, while tight-loop fork bombs (`delta <= 2`) remain caught.

### 2.5 Privilege Separation & Eliminating Confused Deputies
* **Design**: Administrative and monitoring capabilities are strictly partitioned across non-inheritable roles rather than exposing shared CLI toggles or unauthenticated helper subcommands:
  * `edr_trusted` is granted exclusively to a singleton `/edr_daemon` instance forked directly by `initproc` (`p->parent == initproc && p->spawned_by_init`).
  * `edr_admin` backs the root console `sh` built-ins (`edr-mode <enforce|hold>`, `edr-release <pid>`) under the same direct-spawn requirement (`spawned_by_init`, consumed on `kexec()`), preventing both Confused Deputy abuse and privilege escalation via orphan reparenting (`exec("/sh")` after parent exit).
  * Daemon respawn remains unconditionally enforced by `initproc`.

### 2.6 Blocking Sequence-Numbered Telemetry Ring Buffer
* **Design**: `alerts[64]` uses monotonic 64-bit `alert_head_seq` / `alert_tail_seq` protected by `alert_lock` and serialized across readers by `alert_read_lock` (`sleeplock`). `sys_get_security_alerts()` blocks on `sleep(&alert_head_seq, &alert_lock)` until alerts arrive, copies entries into a `kalloc()` staging page, calls `copyout()` outside spinlocks, and advances `alert_tail_seq` only on `copyout()` success.
* **Trade-Off**: Zero polling delay (~0 ticks vs. 10-tick polling) and zero lost alerts on `copyout` failure, with strict lock ordering (`alert_read_lock -> wait_lock -> alert_lock -> tickslock -> p->lock -> edr_global_lock`).

### 2.7 Inode-Protected `/edr.log` & Atomic `O_APPEND`
* **Design**: `sys_open()` runs `itrunc()` before initializing offsets, and `filewrite()` sets `f->off = f->ip->size` under `ilock(f->ip)` whenever `f->append` is set. `edr_daemon` creates/opens `/edr.log` at boot, pinning its `(dev, inum)` (and rotated `/edr.log.1`); combined with pre-open and post-reboot `edr_is_protected_path()` checks in `sys_open()`, `sys_link()`, and `sys_unlink()`, untrusted processes cannot write, truncate, unlink, or hardlink protected logs at any point after boot.

---

## 3. Experimental & Verification Results (`-smp 3`)

### 3.1 MLFQ vs. Round-Robin Benchmark (5 runs/cell, QEMU TCG, `-smp 3`)

| Metric | MLFQ Scheduler | Round-Robin (`QUANTUM_RR=4`) |
| :--- | :---: | :---: |
| **CPU-bound throughput** (`bench_rr`, 4 workers) | **8 ticks** (min `8`, max `8`, stdev `0.000`) | 8 ticks (min `8`, max `9`, stdev `0.447`) |
| **Interactive response / iter** (`bench_int`, 6 workers, `sleep(2)`) | **2.0 ticks** (min `2.0`, max `2.4`, stdev `0.179`) | 6.3 ticks (min `4.5`, max `6.5`, stdev `0.858`) |
| **Extra dispatch latency** (15 wakeups total) | **0 ticks** (min `0`, max `6`, stdev `2.683`) | 65 ticks (min `38`, max `68`, stdev `12.857`) |

### 3.2 Security & OS Verification Matrix

| Test Suite | Coverage | Result |
| :--- | :--- | :--- |
| `make test-unit` | MLFQ and RR selection, lock counts, candidate revalidation, FIPS 180-4 SHA-256, RFC 4231 HMAC-SHA256, `ct_memcmp` | **PASS** |
| `make test-edr` | Rapid fork-bomb detection & quarantine (`multitest`) | **PASS** |
| `make test-evasion` | Binary-tree (`bomb_tree`) & orphan-reparent (`bomb_orphan`) containment | **PASS** |
| `make test-security` | Boot HMAC banner, `unquarantine`/`edr_ctl`/`kill(1,2)` denial, `/edr.log` tamper resistance, non-init daemon & orphan `exec("/sh")` spoofing (`spoof_test`) | **PASS** |
| `make test-mlfq` | Q0->Q2 demotion (`cpuload`), sub-tick `run_cycles` anti-gaming (`mlfq_gamer` -> Q2), CPU-0 aging (`mlfq_aging`) | **PASS** |
| `make test-false-positive` | Concurrent FS stress (`stressfs`) + paced 10-worker load (`legit_load`) with zero alerts | **PASS** |
| `make test-unquarantine` | Negative denial (`unquarantine 1`), `edr-mode hold`, `edr-release` lineage resumption (`bomb`) | **PASS** |
| `make test-global-pressure` | 4 independent 12-proc lineages (`48+` live) triggering Tier-3 fork denial (`pressure`) | **PASS** |
| `make test-persistent-log` | Alert written to `/edr.log` and verified intact across QEMU reboot | **PASS** |
| `make test-usertests` | Core MIT xv6 OS & lazy-allocation suite (`usertests -q`) | **PASS** |

---

## 4. Future Work

1. **Asymmetric Whitelist Signatures & Measured Boot**: Replace the embedded symmetric HMAC key with an Ed25519 verification key in the kernel and CI-managed private signing key, backed by hardware root-of-trust attestation where available.
2. **Per-CPU Run Queues**: Partition the global `proc[NPROC]` scan into lock-striped per-hart priority queues with work stealing to scale cleanly beyond small core counts.
3. **Kernel Hash Caching**: Cache verified `(dev, inum)` SHA-256 digests in the inode layer with invalidation on `writei()` / `itrunc()` to eliminate redundant re-hashing on repeated `kexec()` calls.
4. **External Log Forwarding**: Stream ring-buffer alerts over a virtualized serial/virtio-net transport for out-of-guest SIEM correlation.
