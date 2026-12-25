#define NPROC        64  // maximum number of processes
#define NCPU          8  // maximum number of CPUs
#define NOFILE       16  // open files per process
#define NFILE       100  // open files per system
#define NINODE       50  // maximum number of active i-nodes
#define NDEV         10  // maximum major device number
#define ROOTDEV       1  // device number of file system root disk
#define MAXARG       32  // max exec arguments
#define MAXOPBLOCKS  10  // max # of blocks any FS op writes
#define LOGBLOCKS    (MAXOPBLOCKS*3)  // max data blocks in on-disk log
#define NBUF         (MAXOPBLOCKS*3)  // size of disk block cache
#define FSSIZE       3000  // size of file system in blocks
#define MAXPATH      128   // maximum file path name
#define USERSTACK    1     // user stack pages

// Scheduler Configuration Constants
#define MLFQ_LEVELS    3
#define QUANTUM_0      1
#define QUANTUM_1      4
#define QUANTUM_2      8
#ifdef BENCH_RR_ONE
#define QUANTUM_RR     1
#else
#define QUANTUM_RR     4
#endif
#define AGING_INTERVAL 100
#define TICK_CYCLES    1000000ULL

// EDR Configuration Constants
#define EDR_FORK_SAMPLE           6
#define EDR_FORK_RATE_WINDOW_TICKS 8
#define EDR_MIN_FORK_WINDOW_TICKS 4
#define EDR_WINDOW_TIGHTEN_PER_BUSY 1
#define EDR_EMA_ALPHA_PCT         25
#define EDR_FORK_RATE_KILL_STRIKES 2
#define EDR_TREE_VOLUME_THRESHOLD 16
#define EDR_MAX_ALERTS            64

// Last-resort quarantine watchdog timeout (ticks)
#define EDR_QUARANTINE_TIMEOUT_TICKS 120

// Global PID-pressure limiter thresholds (distributed fork-bomb defense)
#define EDR_GLOBAL_PRESSURE_THRESHOLD 48  // Stage 1: WARN + deny fork (75% of NPROC)
#define EDR_GLOBAL_PRESSURE_CRITICAL  56  // Stage 2: QUARANTINED + deny fork (87.5% of NPROC)

// Persistent forensic alert log configuration
#define EDR_LOG_PATH      "/edr.log"
#define EDR_LOG_PREV_PATH "/edr.log.1"
#define EDR_LOG_MAX       4096

// EDR enforcement policy modes (controlled via sys_edr_ctl)
#define EDR_POLICY_ENFORCE   0
#define EDR_POLICY_HOLD_ONLY 1

#define EDR_CTL_GET_MODE 1
#define EDR_CTL_SET_MODE 2

// Scheduler mode: 0 = MLFQ (default), 1 = Round-Robin baseline
#ifndef SCHED_MODE
#define SCHED_MODE 0
#endif
