# Scheduler and delivery measurements

[Download the recorded data](performance-snapshot.json) or regenerate the interactive report from the repository root, offline.

```bash
python3 scripts/performance.py dashboard --history docs/performance-snapshot.json
```

Open `performance-output/site/index.html`. The HTML includes its data and uses no external scripts. Select the hart count and RR quantum, compare two workflow runs, or inspect individual jobs. The snapshot combines a local development build based on `2a8cdeb` with earlier GitHub Actions runs. Local measurements include uncommitted changes.

## Scheduler

The local Docker environment reported 12 host CPUs, RISC-V GCC 13.2.0 and QEMU 8.2.2 with 128 MiB guest RAM. Each row shows median ticks for MLFQ, the project's four-tick RR, and experimental one-tick RR, in that order.

| Harts | Runs per mode | Interactive ticks per iteration | CPU completion ticks | P95 extra wake ticks |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 2 | 2.40 / 24.00 / 6.00 | 16 / 17 / 21 | 4 / 22 / 4 |
| 2 | 2 | 2.05 / 12.00 / 5.45 | 10 / 10 / 10 | 0 / 10 / 4 |
| 3 | 5 | 2.00 / 6.30 / 2.70 | 9 / 8 / 8 | 0 / 7 / 2 |
| 4 | 2 | 2.00 / 4.15 / 2.15 | 6.5 / 7 / 6 | 0 / 5 / 1 |

With three harts, MLFQ reduced median response time by 68.3% against RR4 and 25.9% against RR1. CPU completion took one additional tick (+12.5%) against either baseline. The difference between the RR baselines shows why the time slice matters. The two-run rows are exploratory. Results vary with host scheduling.

- `bench_rr` measures elapsed ticks for four CPU workers. Fewer ticks mean faster completion.
- `bench_int` measures 15 sleeps of two ticks under load from six workers. The existing mean response per run is truncated to one decimal place. The median uses those run means. P95 uses the nearest rank across all individual extra delays, each equal to `max(0, response - 2)`. For three harts the sample contains 75 wakeups per mode. Zero ticks is the timer's resolution limit.
- Modes run in fixed order, one fresh VM per mode and multiple repetitions in each. The benchmark records measurements after the timed loop. Repetitions share a VM and can be correlated. Avoid running other heavy jobs during dedicated profiling.

### Single-pass selection check

A separate three-hart check used five samples per mode on the same local toolchain. Both `41e26d5` and the updated MLFQ kernel recorded a median of 2.0 ticks per interactive iteration and P95 extra delay of 0 ticks. In the final run RR4 recorded 5.8 ticks and P95 of 7 ticks. CPU medians were 9 ticks for both modes on the baseline and 8 ticks for both on the final run. Both moved together, so the one-tick change cannot be attributed to the picker. The measurable kernel improvement is the [reduction in lock acquisitions per scan](ARCHITECTURE.md#11-priority-levels--time-quanta).

### Repeat or check a regression

```bash
make test-benchmark
python3 scripts/ci_summary.py --check-regression --expected-runs 5
python3 scripts/performance.py compare --baseline previous/benchmark.json --strict
make benchmark-profile CPUS=3 RUNS=20
```

The normal path still produces the original two-mode CSV and plot plus `benchmark.json` with samples, per-wakeup values, workload fingerprint and environment. The optional profile operates in a private directory and writes `performance-output/cpu-3.json`. Repeating with another hart count preserves earlier files. The manual **Scheduler profiling** workflow runs 1, 2, 3 and 4 harts in parallel with 5, 20 or 30 repetitions. Its extra RR kernel stays out of the release.

The blocking check requires a strictly smaller MLFQ interactive median and at most 1.5 times RR4 CPU ticks. An additional history check searches the 12 most recent completed main pushes for an earlier successful, different commit with matching workload, sample count, scheduler settings, host architecture, runner image family, CPU counts, QEMU and GCC. A rise above 15% in CPU time, interactive response or P95 triggers a warning. A positive P95 after zero is reported in ticks. The 15% default is a provisional noise allowance. Calibrate it using comparable runner data before making it mandatory. Missing history, including expired artifacts, skips this advisory comparison. Locally, `--strict` fails on a regression or a missing compatible baseline.

## Delivery

### Scheduler build and console timings

Five alternating pairs on the same Docker host compared revision `41e26d5` with the single-pass picker and updated build and test scripts. The host reported 12 CPUs, GCC 13.2.0 and QEMU 8.2.2. Each cell gives median wall seconds with the observed range in parentheses.

| Operation | Baseline | Updated | Median reduction |
| --- | ---: | ---: | ---: |
| Clean package with both kernels | 4.566 (3.747–5.229) | 1.947 (1.886–2.156) | 57.4% |
| Switch from RR to RR1 after packaging | 1.155 (1.044–1.391) | 0.226 (0.203–0.249) | 80.4% |
| Boot and smoke-test both kernels | 1.930 (1.918–1.964) | 1.045 (0.992–1.102) | 45.9% |

The package script defaults to two build jobs. Set `BUILD_JOBS=1` for a serial build. Switching schedulers recompiles three objects instead of 29. Clean builds matched the incremental kernel and disk byte for byte in all three modes.

To repeat, time `bash scripts/package.sh v0.0.0-lab` in separate clean checkouts, then time `make kernel/kernel SCHED_MODE=1 BENCH_RR_ONE=1` immediately after each package. For the console comparison, run each revision's `scripts/test-xv6.py --prebuilt prebuilt smoke` from the same updated checkout against the same unpacked bundle. The harness waits for console data instead of sleeping for 300 ms on each read. Forty additional smoke runs passed after the split-prompt fix. These local timings cover individual operations. Hosted runner usage requires separate workflow measurements.

### Controlled local comparisons

| Measurement | Sequential or rebuilt | Parallel or cached | Change |
| --- | ---: | ---: | ---: |
| Median QEMU elapsed time | 57.82 s | 26.17 s | −54.7% |
| Median summed worker time | 57.82 s | 59.91 s | +3.6% |
| Docker build | 235.479 s | 3.245 s | −98.6% |

Sharding saved 31.65 seconds of waiting while using 2.09 more summed worker seconds. The Docker image measured 2102.7 MiB in both builds. These are local values. A hosted end-to-end speedup is still unmeasured.

```bash
# Use a clean checkout for packaging and a new unpack directory.
bash scripts/package.sh v0.0.0-lab
python3 scripts/release.py unpack v0.0.0-lab prebuilt
make ci-compare PREBUILT=prebuilt
python3 scripts/compare_docker.py
python3 scripts/performance.py dashboard --history docs/performance-snapshot.json --lab performance-output
```

CI runs `python3 scripts/compare_ci.py --prebuilt prebuilt --suite` once. All three shards share one runner and one verified download. Only the build job needs the cross-compiler. A failure preserves per-shard logs and fails the job. The benchmark and usertests still run on separate hosts. Compare the combined Docker build and promotion jobs across versions because the OCI import is now a separate step.

The QEMU comparison runs the same eight tests against the same archive, alternating serial-first and parallel-first order across three pairs. Each worker has its own disk and logs. Any failed test aborts the measurement. The wall clock includes test process and VM startup. Summed worker seconds add each shard's duration even when they overlap. The calculation excludes hosted runner provisioning, cache transfers and other CI jobs.

Docker compares one `--no-cache` layer rebuild with an immediate repeat using the same Dockerfile. The base image was already available. The experiment leaves shared caches intact. Package downloads, host load and image export can dominate the rebuild. Docker and some QEMU tests overlapped on this host. These results describe a local experiment.

### GitHub Actions baseline

The [last green main run before these workspace changes](https://github.com/Boy1Lane/xv6-edr-mlfq/actions/runs/48452119413) took 193 seconds elapsed and 451 summed job-seconds (7.52 runner-minutes). Median toolchain setup was 34 seconds and Docker build took 58 seconds. The benchmark job finished last. Faster test shards alone therefore cannot guarantee a shorter pipeline. Across the recorded 12 runs, seven passed, four failed and one was cancelled. Earlier runs covered different jobs. Compare the new pipeline with equivalent future runs before claiming a hosted improvement.

## Measuring APT and pipeline latency

The **Performance dashboard** workflow runs after trusted main or release pushes and supports manual refresh. It queries up to 20 completed main CI pushes, 30 manual CI runs on main and five release pushes. Only push runs supply scheduler and image artifacts. Manual CI uses job timestamps and never publishes a container. Each row links to the underlying GitHub run.

To compare two revisions, dispatch **CI Build & Test Verification** on main repeatedly with the same benchmark setting, once per completed run. Finish the baseline before pushing changes. Wait for the new push CI to finish, repeat the manual trials, then dispatch **Performance dashboard** and select **Manual CI**. For staged runs the dashboard prefers a successful first attempt with the same jobs under daily APT v2. Other daily-cache runs prefer the legacy policy. Select another run to change it. Inspect the individual runs to identify queue delays and outliers.

- Elapsed time starts at attempt start and ends when the last active job finishes. Runner minutes sum job durations without billing rounding. APT setup includes cache handling within the install steps, including lint, and excludes post-job hooks. The total sums parallel work. The slowest step measures the longest single setup within a run. Toolchain setup excludes lint.
- The chart and success rate use the latest attempt. Failures count against success rate and cancellations are excluded. Distribution tables include only successful first attempts with the same event category, executed job names and APT policy. Manual runs also require the same commit. Missing observations are excluded separately per metric.
- Median averages the middle two observations for even samples. P95 uses the observation at rank `ceil(0.95 × N)` in ascending order. For fewer than 20 observations this is the maximum. Treat these values as exploratory until more samples are available. Pushes include promotion on main, so compare their elapsed times separately.
- The JSON export includes each run's `apt_by_job_s` and the contributing run IDs, counts, medians and P95s in `distributions`. Durations in JSON are seconds. The dashboard converts runner time to minutes.

### Package cache behavior

The shared setup action uses separate base, runtime, benchmark and lint package sets. The exact cache key includes UTC date, runner image version, architecture, package profile and action content hash. QEMU profiles fetch the PMEM and RDMA libraries even when the runner already has them. Other machines with the same image version can lack those dependencies. A refresh uses Ubuntu repositories and retries a failed mirror. The action saves the downloaded archives before project tests. Pull requests only read the cache. Two runtime jobs can race to populate the same immutable key on a cold run.

On a hit the action compares the complete archive list and SHA-256 checksums with its cached manifest. A refresh obtains packages from Ubuntu with APT in download-only mode. The installer runs `stage.sh` without sudo to unpack the packages into a job-private directory under `RUNNER_TEMP`. Only the RISC-V binary is extracted from the large multi-architecture QEMU package. The normal path avoids changing the host dpkg database and running man-db triggers. The runner removes the directory at job teardown.

Before publishing paths to subsequent steps, the action checks the selected tools, including a RISC-V link test for builds, a Cppcheck probe for lint and a headless PNG render for benchmarks. The system APT installation path remains available if these checks fail. The cache manifest detects corruption. Trust in the cache depends on GitHub Actions scope. For an immediate refresh after a package advisory, delete the matching `xv6-apt-v2-` cache entries and rerun.

Job summaries distinguish `offline-staged` (cache hit) and `refresh-staged` (download). Plain `offline` or `refresh` indicates a system install. Setup metrics include cache handling, extraction and probes. Check the job logs for warnings before attributing a timing change to staging.

The `performance-dashboard` artifact contains HTML and a JSON export. Save the export for comparisons beyond Actions retention. For a live refresh outside CI, authenticate the GitHub CLI with Actions read access and run `GITHUB_REPOSITORY=Boy1Lane/xv6-edr-mlfq python3 scripts/performance.py dashboard`. For optional hosting, choose GitHub Actions as the repository's Pages source and set the repository variable `PUBLISH_PERFORMANCE_PAGES=true`. This deploys the report to the repository's Pages site. Leave it unset if the site is already in use.
