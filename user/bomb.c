#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "kernel/param.h"
#include "user/user.h"

// Controlled fork bomb for the administrative unquarantine test.
// Spawns enough children to trigger lineage quarantine, then wakes cleanly
// after the root administrator releases the process tree via `edr-release`.
int main(int argc, char *argv[]) {
  int once = argc == 2 && strcmp(argv[1], "once") == 0;
  int pids[20];
  int count = 0;

  printf("bomb: spawning tree\n");

  for (int i = 0; i < 20; i++) {
    // The release test needs one incident. Continuing after a release can
    // legitimately trigger a second, independent tree-volume quarantine.
    if (once && count == EDR_FORK_SAMPLE * EDR_FORK_RATE_KILL_STRIKES)
      break;
    int pid = fork();
    if (pid == 0) {
      sleep(1000000);
      exit(0);
    }
    if (pid < 0)
      break;
    pids[count++] = pid;
  }

  sleep(30);

  int fd = open("bomb_alive", O_CREATE | O_WRONLY);
  if (fd >= 0) {
    write(fd, "BOMB_ALIVE_AFTER_RELEASE\n", 25);
    close(fd);
  }
  sleep(5);
  printf("BOMB_ALIVE_AFTER_RELEASE\n");

  for (int i = 0; i < count; i++)
    kill(pids[i]);
  for (int i = 0; i < count; i++)
    wait(0);
  exit(0);
}
