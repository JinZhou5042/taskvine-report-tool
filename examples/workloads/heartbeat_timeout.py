"""A worker that is stopped, not killed, is removed when it stops answering keepalive checks."""
import os
import signal
import _common as c
from ndcctools.taskvine import Task

m = c.manager()
m.tune("keepalive-interval", 1)
m.tune("keepalive-timeout", 3)
w = c.start_worker(cores=1)
t = Task("sleep 3")
m.submit(t)
c.pump(m, 2)
os.kill(w.pid, signal.SIGSTOP)
c.pump(m, 12)
c.start_worker(cores=1)
c.wait_all(m, [t])
os.kill(w.pid, signal.SIGCONT)
c.expect(tasks=1, outcomes=c.outcome_counts([t]), worker_loss_attempts_min=1)
