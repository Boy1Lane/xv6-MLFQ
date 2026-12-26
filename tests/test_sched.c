// Exercise the kernel picker with a simulated hart and instrumented process locks.
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/spinlock.h"
typedef uint64 *pagetable_t;
#include "kernel/proc.h"

static struct proc table[NPROC];
static struct cpu hart;
static struct spinlock *held;
static int locks, interrupts, race;

static void intr_on(void) {
  assert(!held);
  interrupts = 1;
}

static void intr_off(void) {
  interrupts = 0;
}

static void acquire(struct spinlock *lock) {
  assert(!held && !interrupts);
  held = lock;
  locks++;
  // Mutate the saved candidate just before the picker reacquires its lock.
  if (race && locks == NPROC + 1) {
    assert(lock == &table[1].lock);
    if (race == 1)
      table[1].state = RUNNING;
    if (race == 2)
      table[1].is_sandboxed = 2;
    if (race == 3)
      table[1].priority = 2;
    race = 0;
  }
}

static void release(struct spinlock *lock) {
  assert(held == lock);
  held = NULL;
}

#include "kernel/sched.h"

// Independent reference: one circular scan for each priority, as before.
static struct proc *reference(void) {
  for (int pr = 0; pr < (SCHED_MODE == 1 ? 1 : MLFQ_LEVELS); pr++) {
    for (int i = 1; i <= NPROC; i++) {
      struct proc *p = &table[(hart.rr_cursor[pr] + i) % NPROC];
      if (p->state == RUNNABLE && !(p->is_sandboxed == 2 && !p->killed) &&
          (SCHED_MODE == 1 || p->priority == pr))
        return p;
    }
  }
  return NULL;
}

static void check_pick(struct proc *expected) {
  locks = 0;
  struct proc *p = pick_runnable(&hart, table);
  assert(p == expected && !interrupts);
  if (p)
    release(&p->lock);
  assert(!held);
}

int main(void) {
  check_pick(NULL);
  assert(locks == NPROC);
  table[1].state = RUNNABLE;
  check_pick(&table[1]);
  assert(locks == 1);
  table[1].is_sandboxed = 2;
  check_pick(NULL);
  table[1].killed = 1;
  check_pick(&table[1]);

  if (SCHED_MODE != 1) {
    table[2].state = RUNNABLE;
    table[2].priority = 1;
    for (int i = 1; i <= 3; i++) {
      table[1] = (struct proc){.state = RUNNABLE, .priority = 1};
      race = i;
      check_pick(&table[2]);
      assert(!race);
    }
  }

  srand(42);
  for (int trial = 0; trial < 10000; trial++) {
    for (int pr = 0; pr < MLFQ_LEVELS; pr++)
      hart.rr_cursor[pr] = rand() % NPROC;
    for (int i = 0; i < NPROC; i++) {
      table[i].state = rand() % (ZOMBIE + 1);
      table[i].priority = rand() % MLFQ_LEVELS;
      table[i].is_sandboxed = rand() % 3;
      table[i].killed = rand() % 2;
    }
    check_pick(reference());
    assert(locks <= NPROC + 1);
  }
  printf("%s picker passed 10000 reference comparisons\n", SCHED_MODE == 1 ? "RR" : "MLFQ");
  return 0;
}
