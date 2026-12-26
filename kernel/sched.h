// Call with p->lock held. A killed task must run to complete its exit.
static inline int schedulable(struct proc *p) {
  return p->state == RUNNABLE && (p->is_sandboxed != 2 || p->killed);
}

// Return a locked process or zero. Only one process lock is held at a time.
static struct proc *pick_runnable(struct cpu *c, struct proc *table) {
  for (;;) {
    // Service pending interrupts even when another hart keeps winning a race.
    intr_on();
    intr_off();

    struct proc *best = 0;
    int best_prio = MLFQ_LEVELS;
    int best_distance = NPROC;
    for (int i = 0; i < NPROC; i++) {
      int idx = (c->rr_cursor[0] + 1 + i) % NPROC;
      struct proc *p = &table[idx];
      acquire(&p->lock);
      if (schedulable(p)) {
        // RR and the top MLFQ queue are already in cursor order.
        if (SCHED_MODE == 1 || p->priority == 0)
          return p;

        // Rank lower queues by their own cursor, including wraparound.
        int pr = p->priority;
        int distance = (idx + NPROC - 1 - c->rr_cursor[pr]) % NPROC;
        if (pr < best_prio || (pr == best_prio && distance < best_distance)) {
          best = p;
          best_prio = pr;
          best_distance = distance;
        }
      }
      release(&p->lock);
    }
    if (!best)
      return 0;

    // Another hart may have dispatched, promoted or quarantined this slot.
    acquire(&best->lock);
    if (schedulable(best) && best->priority == best_prio)
      return best;
    release(&best->lock);
  }
}
