// user/bench_rr.c
// Benchmark: measure total ticks to complete N CPU-bound workers.
// Output: "BENCH_DONE total_ticks=<value>"
// Used to compare MLFQ vs Round-Robin throughput overhead.

#include "kernel/types.h"
#include "user/user.h"

#define NUM_WORKERS 4
#define WORK_UNITS 200000000 // Enough CPU work for multiple scheduling ticks

int main(void) {
  int start = uptime();

  for (int i = 0; i < NUM_WORKERS; i++) {
    int pid = fork();
    if (pid < 0) {
      for (int j = 0; j < i; j++)
        wait(0);
      printf("BENCH_FAIL fork\n");
      exit(1);
    }
    if (pid == 0) {
      // Worker: pure CPU-bound loop
      volatile int x = 0;
      for (int j = 0; j < WORK_UNITS; j++)
        x += j;
      exit(0);
    }
  }

  // Parent: wait for all workers
  for (int i = 0; i < NUM_WORKERS; i++)
    wait(0);

  int end = uptime();
  printf("BENCH_DONE total_ticks=%d\n", end - start);
  exit(0);
}
