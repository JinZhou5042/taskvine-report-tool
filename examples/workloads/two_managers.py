"""Two Managers of one process, one after the other, append to the same debug file."""
import _common as c
from ndcctools.taskvine import Task

for n in (3, 5):
    c.PORT += 200
    m = c.manager()
    w = c.start_worker(cores=2)
    tasks = [Task(f"echo {i}") for i in range(n)]
    for t in tasks:
        m.submit(t)
    c._returned.clear()
    c.wait_all(m, tasks)
    del m, t, tasks             # the first one has to be gone before the next one starts
    c.kill_worker(w)
c.expect(managers=2)
