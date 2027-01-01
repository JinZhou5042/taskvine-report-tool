"""The resource monitor stops tasks that use more memory than they asked for."""
import _common as c
from ndcctools.taskvine import Task

m = c.manager()
m.enable_monitoring(watchdog=True)
c.start_worker(cores=2, memory=3000)
hog = "python3 -c \"import time; x = b'1' * (300 << 20); time.sleep(8)\""
tasks = []
for i in range(4):
    t = Task(hog if i < 2 else "sleep 1")
    t.set_cores(1)
    t.set_memory(100)
    m.submit(t)
    tasks.append(t)
c.wait_all(m, tasks, timeout=80)
c.expect(tasks=len(tasks), outcomes=c.outcome_counts(tasks), workers=1)
