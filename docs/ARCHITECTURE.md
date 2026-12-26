# Architectural Specification: `xv6-edr-mlfq`

This document describes the internal design, data structures, concurrency guarantees, and control flow of the CPU scheduler and Endpoint Detection and Response (EDR) subsystems in `xv6-edr-mlfq`.

---

## 1. Multi-Level Feedback Queue (MLFQ) CPU Scheduler

Implemented across `kernel/proc.c`, `kernel/sched.h`, `kernel/proc.h`, and `kernel/trap.c`, the scheduler replaces stock xv6's flat round-robin loop with a 3-level preemptive priority scheduler while keeping a compile-time Round-Robin baseline (`SCHED_MODE=1`).

### 1.1 Priority Levels & Time Quanta

| Queue Level | Quantum | Target Workload |
| :--- | :--- | :--- |
| Queue 0 (`priority == 0`) | `QUANTUM_0` = 1 tick | Interactive & I/O-bound tasks |
| Queue 1 (`priority == 1`) | `QUANTUM_1` = 4 ticks | Short compute bursts |
| Queue 2 (`priority == 2`) | `QUANTUM_2` = 8 ticks | Long CPU-bound tasks (Round-Robin within Q2) |

Each CPU maintains a per-hart, per-level round-robin scan cursor `rr_cursor[MLFQ_LEVELS]` inside `struct cpu`, avoiding shared mutable scan indices across harts. `scheduler()` skips processes marked `is_sandboxed == 2 && killed == 0`, preventing quarantined trees from consuming CPU slices.

`pick_runnable()` scans the process table once in Q0 cursor order. It returns the first eligible Q0 process with its lock held. For lower queues it remembers the highest priority encountered and breaks ties by circular distance from that queue's cursor. After scanning, it locks the candidate again and checks its state, quarantine status and priority. If another hart changed eligibility or priority, the picker retries after allowing pending interrupts. It holds at most one process lock at a time.

For a stable table of 64 slots, an idle scan takes 64 process lock acquisitions (previously 192). Selecting a Q1 or Q2 process takes 65 including the recheck. The bound applies per attempt. Concurrent changes can force a retry.

### 1.2 Cycle-Accurate Anti-Gaming Accounting

Tick-only accounting can be gamed by sleeping or yielding just before the 100 ms (`TICK_CYCLES = 1,000,000`) timer interrupt, which resets `ticks_used` without demoting the task. To close this gap, `struct proc` tracks hardware time via RISC-V `rdtime` (`r_time()`):

* **`dispatch_time`**: Recorded in `scheduler()` whenever a process enters `RUNNING` state and refreshed on every `mlfq_tick()`.
* **`run_cycles`**: Accumulated across both timer ticks (`mlfq_tick()`) and voluntary/preemptive deschedules (`sched()`).
* **Dual-Condition Demotion**: A process is demoted (`priority = min(priority + 1, MLFQ_LEVELS - 1)`) and both `ticks_used` and `run_cycles` are cleared whenever **either**:
  * `ticks_used >= quantum`, **or**
  * `run_cycles >= (uint64)quantum * TICK_CYCLES` (checked in both `mlfq_tick()` and `sched()`).

Short interactive tasks (`sleep()` after microseconds of user work) accrue negligible `run_cycles` and stay in Queue 0, whereas tasks repeatedly burning sub-tick bursts before `sleep(1)` or `yield()` accumulate cycles across context switches and are demoted down to Queue 2.

### 1.3 Preemption & CPU-0 Anti-Starvation Aging

* **Preemption**: On every timer interrupt, if a running task is not demoted, `mlfq_tick()` calls `has_higher_priority(cur_prio)`. That scan acquires `p->lock` per slot and checks `state == RUNNABLE && !(is_sandboxed == 2 && killed == 0) && priority < cur_prio`, triggering an immediate `yield()` when a higher-priority task is waiting.
* **Aging**: Every `AGING_INTERVAL` (`100`) ticks, CPU 0 invokes `promote_all()` inside `clockintr()`. It resets `priority`, `ticks_used`, and `run_cycles` to `0` for all active, non-quarantined (`is_sandboxed != 2`) processes, guaranteeing starvation freedom even if all cores were idle (`wfi`) or busy in user space at the boundary tick.

### 1.4 Round-Robin Baseline Toggle (`SCHED_MODE=1`)

Building with `SCHED_MODE=1` (`make qemu-rr`) switches `scheduler()` and `mlfq_tick()` to a single-queue Round-Robin policy (`QUANTUM_RR = 4` ticks) without priority demotion or aging. The `.sched-mode` stamp distinguishes MLFQ, RR and RR1. Only `main.o`, `proc.o` and `trap.o` consume mode flags. Add any future consumers to `SCHED_OBJS` in the Makefile. Ordinary source and header dependencies still apply.

---

## 2. Endpoint Detection and Response (EDR) Subsystem

Implemented in `kernel/edr.c`, `kernel/exec.c`, `kernel/sha256.c`, `kernel/sysproc.c`, and `kernel/sysfile.c`.

### 2.1 Binary Identity & Boot-Verified HMAC-SHA256 Whitelist

Trust and whitelist flags attach to ELF file content rather than spoofable filenames:

1. **Build-Time Generation (`scripts/gen-whitelist.sh`)**: Computes SHA-256 digests over the built user executables (`_init`, `_sh`, `_usertests`, `_forktest`, `_edr_daemon`) and signs the concatenated digest table `wl_hashes` using RFC 2104 HMAC-SHA256 (`wl_signature`).
2. **Fail-Closed Boot Verification (`whitelist_verify()`)**: `main()` recomputes `hmac_sha256(wl_hmac_key, strlen(wl_hmac_key), wl_hashes, sizeof(wl_hashes), out)` using constant-time `ct_memcmp()` and calls `panic()` on mismatch.
3. **TOCTOU-Safe Exec-Time Hashing (`kexec()`)**: While holding the filesystem sleep-lock `ilock(ip)` continuously through `hash_inode(ip, binhash)` and ELF segment loading (`loadseg()`), the kernel hashes the executable pages and matches against `wl_hashes` with `ct_memcmp()`.

### 2.2 Privilege Separation & Non-Inheritance

`struct proc` distinguishes three privilege roles:

* **`edr_trusted`**: Granted **exclusively** when `kexec()` loads the `WL_IDX_EDR_DAEMON` hash **and** `p->parent == initproc && p->spawned_by_init` **and** no active singleton `edr_daemon_pid` exists (`edr_global_lock`). Never inherited across `fork()`. Only `edr_trusted` may drain alerts (`sys_get_security_alerts`), mutate `/edr.log`, or kill quarantined processes while bypassing non-trusted `kill()` protections.
* **`edr_admin`**: Granted **exclusively** to the root interactive shell (`WL_IDX_SH` with `p->parent == initproc && p->spawned_by_init`). Because `spawned_by_init` is set solely when `kfork()` runs in `initproc` (never by `reparent()`) and is consumed on `kexec()`, neither nested shells nor reparented orphans can obtain `edr_admin` or `edr_trusted`. Never inherited across `fork()`. Allows the console operator to toggle `edr-mode <enforce|hold>` (`sys_edr_ctl`) and release trees via `edr-release <pid>` (`sys_unquarantine`).
* **`is_whitelisted`**:
  * Level `1` (self-only): `initproc` and root `sh`. Children spawned from `sh` start untrusted (`is_whitelisted = 0`).
  * Level `2` (inheritable): Regression test suites (`usertests`, `forktest`) propagate level `2` across `fork()` so intensive fork tests can run without disabling EDR globally.

### 2.3 Three-Tier Detection & Lineage Containment (`edr_root_pid`)

Tracking only `p->parent` pointers fails when intermediate processes exit and `reparent()` attaches leaves to `initproc`, or when a binary tree keeps per-process fork counts small (`<= 2` per node).

To eliminate both evasion classes, `kfork()` and `kexec()` maintain an immutable **`edr_root_pid`** per untrusted process tree:
* An untrusted process spawned directly by `sh` (or via an untrusted subshell) receives `edr_root_pid = p->pid` on its first untrusted `exec()` or first `fork()`.
* `kfork()` copies `edr_root_pid` to every child. Neither `reparent()` nor subsequent untrusted `exec()` resets `edr_root_pid`.

The kernel enforces three containment tiers in `sys_fork()`:

| Tier | Trigger Condition | Action & Escalation |
| :--- | :--- | :--- |
| **Tier 1: Fork Rate** (`EDR_REASON_FORK_RATE`) | `EDR_FORK_SAMPLE` (6) forks within `edr_fork_window()` ticks (`fork_times[]` ring buffer) | Strike 1: `is_sandboxed = 1` (WARN) + alert, reset sample window. Strike 2 (`EDR_FORK_RATE_KILL_STRIKES = 2`): quarantine entire `edr_root_pid` lineage (`is_sandboxed = 2`, `severity = 2`). |
| **Tier 2: Lineage Volume** (`EDR_REASON_TREE_VOLUME`) | `count_lineage_processes(edr_root_pid) >= EDR_TREE_VOLUME_THRESHOLD` (16) | Immediate containment of all live processes sharing `edr_root_pid` (`is_sandboxed = 2`, `severity = 2`), defeating binary-tree and orphan/reparent bombs. |
| **Tier 3: Global PID Pressure** (`EDR_REASON_GLOBAL_PRESSURE`) | `count_live_processes()` across system hits `48` (Stage 1) or `56` (Stage 2) for non-whitelisted processes | Stage 1 (`>= 48`): deny `fork()` (`-1`), mark `is_sandboxed = 1` (WARN), emit single alert. Stage 2 (`>= 56`): quarantine lineage (`is_sandboxed = 2`, `severity = 2`) and deny `fork()`. |

#### Adaptive Fork-Rate Window

`edr_record_system_fork()` increments `edr_forks_in_window` exclusively on whitelisted (`wl != 0`) forks so untrusted workloads cannot poison the baseline. On each `EDR_FORK_RATE_WINDOW_TICKS` (8 ticks) rollover, CPU 0 updates a fixed-point EMA (`edr_fork_ema_x100`, `alpha = 25%`) using `__atomic_exchange_n`. `edr_fork_window()` tightens the detection window as legitimate fork activity rises:

```text
window = max(EDR_MIN_FORK_WINDOW_TICKS,
             EDR_FORK_RATE_WINDOW_TICKS - busy * EDR_WINDOW_TIGHTEN_PER_BUSY)
```

where `busy = edr_fork_ema_x100 / 100`, bounded between `8` ticks (idle baseline) and `4` ticks (`EDR_MIN_FORK_WINDOW_TICKS`). Tightening the window under heavy legitimate load keeps well-paced activity out of false positives while rapid fork bursts (`<= 4` ticks) remain caught.

### 2.4 Quarantine Enforcement, Watchdog & Release

* **Scheduler Isolation**: `scheduler()` and `has_higher_priority()` ignore processes with `is_sandboxed == 2 && killed == 0`.
* **Syscall Blocking**: Quarantined (`is_sandboxed == 2`) processes are denied `fork`, `exec`, `sbrk`, `kill`, `open` (write/create/trunc), `unlink`, `link`, `mkdir`, and `mknod` with `-1`.
* **Post-Yield Kill Check**: `usertrap()` re-checks `killed(p)` immediately after `yield()` before returning to user mode.
* **Watchdog Timeout**: `edr_quarantine_timeout_sweep()` runs on CPU 0 every 16 ticks and force-kills any process left in `is_sandboxed == 2` beyond `EDR_QUARANTINE_TIMEOUT_TICKS` (120 ticks), preventing leaked proc slots if the daemon is unavailable. Console diagnostics are printed outside `p->lock`.
* **Administrative Release (`sys_unquarantine`)**: Releases the entire lineage (`pp == root || pp->edr_root_pid == root->edr_root_pid || is_descendant(pp, root)`), resetting `is_sandboxed`, `sandbox_reason`, `quarantine_tick`, `fork_rate_strikes`, `fork_times[]`, `priority`, `ticks_used`, and `run_cycles`.

### 2.5 Blocking Sequence-Numbered Alert Ring Buffer

`alerts[EDR_MAX_ALERTS]` (`64` entries) uses monotonic 64-bit sequence indices (`alert_head_seq`, `alert_tail_seq`) guarded by `alert_lock` and a consumer sleep-lock (`alert_read_lock`):

* **Producers (`edr_push_alert`)**: Receive pre-snapshotted `pid`, `parent_pid`, `reason`, `severity`, `tick`, and `name` (never dereferencing `struct proc` inside `alert_lock`), overwrite oldest entries on overflow while incrementing monotonic `alerts_dropped`, advance `alert_head_seq`, and call `wakeup(&alert_head_seq)`.
* **Consumer (`sys_get_security_alerts`)**: Copies up to `max` entries into a `kalloc()` staging page while holding `alert_read_lock`, blocks on `sleep(&alert_head_seq, &alert_lock)` when empty, copies out to user space outside spinlocks, and advances `alert_tail_seq` **only** if `copyout()` succeeds.

### 2.6 Protected Persistent Forensic Log & Atomic `O_APPEND`

* **Atomic `O_APPEND`**: `struct file` carries an `append` flag. `sys_open()` runs `itrunc()` before initializing `f->off`, and `filewrite()` seeks `f->off = f->ip->size` inside `ilock(f->ip)` so concurrent or multi-write appends never clobber prior records.
* **Inode & Path Protection**: `edr_daemon` opens `/edr.log` at boot, registering its `(dev, inum)` (and rotated `/edr.log.1`) in `kernel/edr.c`. Pre-open and post-reboot `edr_is_protected_path()` guards inside `sys_open`, `sys_link`, and `sys_unlink` alongside `(dev, inum)` checks allow untrusted processes to open `/edr.log` with `O_RDONLY` (`edr_log`, `cat`) while blocking writes, creates, truncations, unlinks, and hardlinks (including relative paths such as `edr.log` and `./edr.log`). When `/edr.log` exceeds `EDR_LOG_MAX` (`4096` bytes), `edr_daemon` rotates it to `/edr.log.1` instead of truncating historical records.
* **Daemon & `init` Self-Defense**: `sys_kill()` unconditionally blocks killing `initproc`, and blocks killing `edr_trusted` processes from any non-trusted caller.

---

## 3. System Call Extensions

| Number | Kernel / User Prototype | Required Caller Privilege | Behavior |
| :---: | :--- | :--- | :--- |
| `22` | `SYS_proc_info` / `int proc_info(struct p_info *)` | Any process | Snapshots `pid`, `state`, `priority`, `ticks_used`, `total_runtime`, `is_sandboxed`, and `alerts_dropped` via a `kalloc()` staging buffer. |
| `23` | `SYS_get_security_alerts` / `int get_security_alerts(struct alert_entry *, int max)` | `edr_trusted` only | Serialized by `alert_read_lock`; blocks on `sleep(&alert_head_seq, &alert_lock)` until alerts arrive and advances `alert_tail_seq` after `copyout()` succeeds. |
| `24` | `SYS_unquarantine` / `int unquarantine(int pid)` | `edr_trusted` or `edr_admin` | Releases the target process and its entire `edr_root_pid` / descendant lineage, clearing strike counters, fork timestamps, and cycle accumulators. |
| `25` | `SYS_edr_ctl` / `int edr_ctl(int cmd, int arg)` | `edr_trusted` or `edr_admin` | Reads (`EDR_CTL_GET_MODE`) or updates (`EDR_CTL_SET_MODE`) global enforcement mode (`EDR_POLICY_ENFORCE` vs `EDR_POLICY_HOLD_ONLY`). |

---

## 4. Lock Ordering Invariant

To guarantee deadlock-free execution across SMP harts (`-smp 3`), locks must always be acquired strictly in this order:

1. `alert_read_lock` (`sleeplock`)
2. `wait_lock` (`spinlock`)
3. `alert_lock` (`spinlock`)
4. `tickslock` (`spinlock`)
5. `p->lock` (`spinlock`)
6. `edr_global_lock` (`spinlock`)
7. `pr.lock` (`spinlock`, inside `printf()`)

In particular, `edr_push_alert()` is never called while holding `p->lock` (because it invokes `wakeup()` while holding `alert_lock`), and `edr_quarantine_timeout_sweep()` defers `printf()` until all `p->lock` acquisitions are released.
