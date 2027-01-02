"""A task whose fixed location input is on no worker returns as FIXED_LOCATION_MISSING."""
import _common as c
from ndcctools.taskvine import Task

m = c.manager()
w = c.start_worker(cores=2)
path = c.scratch("data.txt")
with open(path, "w") as h:
    h.write("data\n")
data = m.declare_file(path, cache=True)
first = Task("cat in")
first.add_input(data, "in")
m.submit(first)
c.wait_all(m, [first])
c.kill_worker(w)
c.pump(m, 2)
c.start_worker(cores=2)
strict = Task("cat in")
strict.add_input(data, "in", strict_input=True)
m.submit(strict)
c.wait_all(m, [strict])
c.expect(tasks=2, outcomes=c.outcome_counts([first, strict]), workers=2)
