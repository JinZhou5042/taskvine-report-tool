"""Writes small debug logs with the lines that TaskVine writes, for cases that the example programs cannot make in short
time.
"""

import collections
import datetime
import re

START = 1790000000.0
PEER_ERROR = (
    "error transferring file: Could not establish connection with worker at: {} after 0 ms : Connection refused"
)


NAMES = (  # of some columns of a performance log
    "timestamp workers_connected tasks_done tasks_recovery time_send time_receive time_status_msgs time_internal "
    "time_polling time_application time_scheduling capacity_tasks capacity_instantaneous capacity_weighted"
).split()


def performance_line(row, start=START):
    """A row of a performance log, from its second, the seconds of each part until then, and the three capacities."""
    at, *spent = row[:8]
    counters = [round(1e6 * value) for value in spent]
    return " ".join(map(str, [round((start + at) * 1e6), 1, 2, 0, *counters, *row[8:]]))


def performance_log(rows, start=START):
    return "# " + " ".join(NAMES) + "\n" + "".join(performance_line(row, start) + "\n" for row in rows)


def busy_manager(length, step=1.0):
    """The rows of a manager that sends more and more, where nobody counts one part in twenty of the time."""
    rows, spent, n = [], [0.0] * 7, 0
    while n * step <= length:
        rows.append((n * step + 0.004, *spent, 10 + n % 7, 20 + n % 5, 15 + n % 3))
        sending = 0.6 * n * step / length
        share = (sending, 0.05, 0.02, 0.03, 0.8 - sending, 0.05, sending / 2)
        spent, n = [a + b * step for a, b in zip(spent, share)], n + 1
    return rows


class Worker:
    def __init__(self, name, host, address, cores):
        self.name, self.host, self.address, self.cores = name, host, address, cores

    def __str__(self):
        return f"{self.host} ({self.address})"


class Log:
    def __init__(self, start=0):
        self.lines, self.connections, self.transfers = [], 0, 0
        self.say(start, "listening on port 9123", sub="tcp")
        self.say(start, "manager start")

    def say(self, t, *texts, sub="vine"):
        for text in texts:
            self.lines.append((t, len(self.lines), sub, text))

    def text(self):
        """The log in the order of time.  A manager counts the tasks of each worker, but not those that it gave back."""
        out, counts = "", collections.Counter()
        for t, _, sub, text in sorted(self.lines):
            if end := re.search(r"\((\S+)\) done in .* total tasks (\d+)", text):
                counts[end[1]] += end[2] != "0"
                text = f"{text[: end.start(2)]}{counts[end[1]]}{text[end.end(2) :]}"
            at = datetime.datetime.fromtimestamp(START + t, datetime.timezone.utc)
            out += f"{at:%Y/%m/%d %H:%M:%S}.{at.microsecond // 10000:02d} vine_manager[77]{sub}: {text}\n"
        return out

    def write(self, folder, end, complete=True):
        """The run directory with the log."""
        if complete:
            self.say(end, "manager end")
        path = folder / "vine-logs" / "debug"
        path.parent.mkdir(parents=True)
        path.write_text(self.text())
        return folder

    # Workers

    def join(self, t, host=0, cores=4, name=None, gpus=0):
        self.connections += 1
        n = self.connections
        w = Worker(
            name or f"worker-{n:032x}",
            f"node{host:03d}.example.test",
            f"10.0.{host // 200}.{host % 200 + 1}:{10000 + n}",
            cores,
        )
        self.say(
            t,
            f"worker {w.address} connected",
            f"rx from unknown ({w.address}): taskvine 14 {w.host} Linux x86_64 8.0.0",
            f"rx from {w}: info worker-id {w.name}",
            f"rx from {w}: transfer-port {1000 + n}",
            f"rx from {w}: resources",
            f"cores {cores}",
            "memory 8000",
            "disk 80000",
            f"gpus {gpus}",
            "workers 1",
            "tag 0",
            "end",
        )
        return w

    def leave(self, t, w, why):
        if why == "lost":
            self.say(t, f"Failed to read from worker {w}")
        elif why == "kicked":
            self.say(t, f"Releasing worker source because of repeated {w.address} transfer failures: 5/5", sub="notice")
        elif why == "idle exit":
            self.say(
                t,
                f"rx from {w}: info idle-disconnect-request 3",
                f"Accepting disconnect request from worker {w}.",
                f"tx to {w}: exit",
                f"Failed to read from worker {w}",
            )
        elif why == "released":
            self.say(t, f"tx to {w}: release")
        elif why == "no heartbeat":
            self.say(t, f"Removing worker {w}: hasn't responded to keepalive check for more than 3 s")
        self.say(t, f"worker {w} removed")

    # Tasks

    def submit(self, t, task, makes=None):
        self.say(t, f"Task {task} state change: INITIAL (0) to READY (1)")
        if makes:
            self.say(
                t,
                f"Submitted recovery task {task} (python x.py) to re-create lost temporary file {makes}.",
                sub="notice",
            )

    def send(
        self,
        t,
        task,
        w,
        cores=1,
        category="default",
        inputs=(),
        outputs=(),
        library=None,
        slots=1,
        calls=None,
        first="READY (1)",
    ):
        kind = (
            [f"provides_library {library}", f"function_slots {slots}"]
            if library
            else [f"needs_library {calls}"]
            if calls
            else []
        )
        files = [f"infile {name} in{n} 0" for n, name in enumerate(inputs)] + [
            f"outfile {name} out{n} 0" for n, name in enumerate(outputs)
        ]
        self.say(
            t,
            f"tx to {w}: task {task}",
            f"tx to {w}: cmd 11",
            "python x.py",
            *(
                f"tx to {w}: {line}"
                for line in (
                    *kind,
                    f"category {category}",
                    f"cores {cores}.000",
                    "gpus 0",
                    "memory 500",
                    "disk 500",
                    *files,
                    "end",
                )
            ),
            f"{w} busy on 'python x.py'",
            f"Task {task} state change: {first} to RUNNING (2)",
        )

    def done(self, start, end, task, w, outputs=(), code=0, exit_code=0, fetched=None):
        """The attempt ran from start to end, and the manager fetched its result at the last time."""
        us = lambda t: int(round((START + t) * 1e6))
        fetched = end + 0.01 if fetched is None else fetched
        for name in outputs:
            self.say(
                end, f"rx from {w}: cache-update {name} 0 0 1000000 {int(START)} {us(end) - us(start)} {us(start)} X"
            )
        self.say(
            end,
            f"rx from {w}: complete {code} {exit_code} 0 0 {us(start)} {us(end)} 0 {task}",
            f"Task {task} state change: RUNNING (2) to WAITING_RETRIEVAL (3)",
        )
        self.say(fetched, f"Task {task} state change: WAITING_RETRIEVAL (3) to RETRIEVED (4)")
        if code != 40:
            self.say(
                fetched,
                f"{w} done in {fetched - start:.2f}s total tasks 1 average 1.00s",
                f"Task {task} state change: RETRIEVED (4) to DONE (5)",
            )
        else:
            self.say(
                fetched,
                f"{w} done in {fetched - start:.2f}s total tasks 0 average 1.00s",
                f"Task {task} state change: RETRIEVED (4) to READY (1)",
            )

    def run(self, start, seconds, task, w, submitted=0, **what):
        """A whole task that works at the first try."""
        self.submit(submitted, task)
        self.send(start, task, w, **what)
        self.done(start, start + seconds, task, w, what.get("outputs", ()))

    def back(self, t, task):
        """The task goes back to the queue because its worker left."""
        self.say(t, f"Task {task} state change: RUNNING (2) to READY (1)")

    def move(self, t, task, *states):
        """The task goes through these states without being sent."""
        names = {"INITIAL": 0, "READY": 1, "RUNNING": 2, "WAITING_RETRIEVAL": 3, "RETRIEVED": 4, "DONE": 5}
        self.say(
            t, *(f"Task {task} state change: {a} ({names[a]}) to {b} ({names[b]})" for a, b in zip(states, states[1:]))
        )

    # Files

    def put(self, t, seconds, w, name, size=1_000_000):
        """The manager sends a file to a worker."""
        self.say(
            t,
            f"{w} needs file /home/user/work/{name} as {name}",
            f"tx to {w}: put {name} 1 {size}",
            f"tx to {w}: file {name} {size} 0644 {int(START)}",
        )
        self.say(
            t + seconds,
            f"{w} received {size / 1e6:.2f} MB in {seconds:.2f}s (10.00s MB/s) average 10.00s MB/s",
            f"rx from {w}: cache-update {name} 0 1 {size} {int(START)} {int(seconds * 1e6)} {int((START + t) * 1e6)} X",
        )

    def get(self, t, seconds, w, name, size=1_000_000):
        """The manager brings an output back."""
        self.say(t, f"{w} sending back {name} to /home/user/work/{name}", f"tx to {w}: get {name}")
        self.say(
            t + seconds,
            f"rx from {w}: file {name} {size} 0644 {int(START)}",
            f"Receiving file /home/user/work/{name} (size: {size} bytes) from {w.address} ({w.host}) ...",
            f"{w} sent {size / 1e6:.2f} MB in {seconds:.2f}s (10.00s MB/s) average 10.00s MB/s",
        )

    def peer(self, t, seconds, source, dest, name, size=1_000_000, works=True):
        self.transfers += 1
        key = f"00000000-0000-4000-8000-{self.transfers:012X}"
        port = 1000 + int(source.address.split(":")[1]) - 10000
        at = f"{source.address.split(':')[0]}:{port}"
        self.say(t, f"tx to {dest}: puturl workerip://{at}/{name} {name} 1 {size} 0755 {key}")
        if works:
            self.say(
                t + seconds,
                (
                    f"rx from {dest}: cache-update {name} 1 1 {size} {int(START)} {int(seconds * 1e6)} "
                    f"{int((START + t) * 1e6)} {key}"
                ),
            )
        elif works is not None:  # with None the worker never says how it went
            text = PEER_ERROR.format(at)
            self.say(
                t + seconds,
                f"rx from {dest}: cache-invalid {name} {len(text)} {key}",
                f"{dest} invalidated {name} with error: {text}",
            )

    def checkpoint(self, t, seconds, w, name, size=1_000_000, works=True):
        """The vault of the manager asks a worker for a file, and gets it or not."""
        self.transfers += 1
        key = f"00000000-0000-4000-8000-{self.transfers:012X}"
        self.say(
            t, f"tx to {w}: sendurl {name} http://10.9.9.9:9999/{name} {key}", f"vault asks for {name} of {size} bytes"
        )
        self.say(t + seconds, f"vault {'stored' if works else 'did not get'} {name}")
