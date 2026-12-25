// user/bench_int.c
// Benchmark: measure interactive task wakeup response & dispatch latency
// under SMP CPU-bound contention (6 background workers across 3 harts).

#include "kernel/types.h"
#include "user/user.h"

#define ITERATIONS 15
#define LOAD_WORKERS 6
#define SLEEP_TICKS 2

static void load_worker(void) {
  volatile int x = 0;
  for (;;)
    x++;
}

int main(void) {
  int total_resp = 0;
  int total_lat = 0;
  int pids[LOAD_WORKERS];
  int wake_latency[ITERATIONS];

  for (int i = 0; i < LOAD_WORKERS; i++) {
    int pid = fork();
    if (pid == 0)
      load_worker();
    if (pid < 0) {
      for (int j = 0; j < i; j++) {
        kill(pids[j]);
        wait(0);
      }
      printf("INTERACTIVE_FAIL fork\n");
      exit(1);
    }
    pids[i] = pid;
  }

  // Let background workers start and settle into CPU contention.
  sleep(2);

  for (int i = 0; i < ITERATIONS; i++) {
    int t1 = uptime();
    sleep(SLEEP_TICKS);
    int t2 = uptime();
    int resp = t2 - t1;
    int lat = resp - SLEEP_TICKS;
    if (lat < 0)
      lat = 0;
    total_resp += resp;
    total_lat += lat;
    wake_latency[i] = lat;
  }

  for (int i = 0; i < LOAD_WORKERS; i++) {
    if (pids[i] > 0)
      kill(pids[i]);
  }
  for (int i = 0; i < LOAD_WORKERS; i++) {
    if (pids[i] > 0)
      wait(0);
  }

  // Emit samples only after the timed loop and cleanup.
  printf("WAKE_LATENCY");
  for (int i = 0; i < ITERATIONS; i++)
    printf(" %d", wake_latency[i]);
  printf("\n");
  printf("INTERACTIVE_DONE response_ticks=%d latency_ticks=%d avg_x10=%d\n", total_resp, total_lat,
         (total_resp * 10) / ITERATIONS);
  exit(0);
}
