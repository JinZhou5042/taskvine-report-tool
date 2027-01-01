"""The logs that the tests read.  Every test finds them here.

PUBLIC    small logs of both versions of TaskVine, in the repository
INVENTED  small logs that are written by this file, for what no public log has
EXAMPLES  logs of more small programs, in the folder VINE_EXAMPLE_LOGS
REAL      two large runs with the names trijet and lpc, in the folder VINE_REAL_LOGS

A log has the names of people, folders and machines in it, so the last two are not in the repository.  Without the
variable their tests are skipped and say so.
"""

import atexit
import os
import pathlib
import shutil
import tempfile

from tests.simulate import START, Log


def folder(variable):
    return pathlib.Path(os.environ.get(variable) or f"/{variable}")


PUBLIC = pathlib.Path(__file__).parent / "fixtures" / "producer-logs"
EXAMPLES, REAL = folder("VINE_EXAMPLE_LOGS"), folder("VINE_REAL_LOGS")
INVENTED = pathlib.Path(tempfile.mkdtemp(prefix="vine-invented-logs-"))
atexit.register(shutil.rmtree, INVENTED, ignore_errors=True)


# --------------------------------------------------------------------------- what the invented logs are about
# Each one returns when the manager ended, or None when it did not come to its end


def killed_worker(log):
    """A worker is killed in the middle of a task.  Four files were only there, so recovery tasks make them again.
    The next worker is on the machine of the first one, and one copy between the two fails."""
    files = [f"temp-rnd-part{n}" for n in range(8)]
    a, b = log.join(0.4, 1, 2), log.join(0.5, 2, 2)
    for n, name in enumerate(files):
        log.run(0.6 + 1.2 * (n // 4), 1, n + 1, (a, b)[n // 2 % 2], submitted=0.1, category="make", outputs=[name])
    log.submit(3, 9)
    for n in (0, 1, 4, 5):
        log.peer(3, 0.2, a, b, files[n])
    log.send(3.1, 9, b, category="join", inputs=files, outputs=["file-rnd-all"])
    c = log.join(4, 1, 2)
    log.peer(5.9, 0, b, c, files[2], works=None)
    log.peer(5.9, 0, a, b, files[0], works=None)
    log.leave(6, b, "lost")
    log.back(6, 9)
    for n, w in ((2, a), (3, a), (6, c), (7, c)):
        log.submit(6.1, 8 + n if n < 4 else 6 + n, makes=files[n])
        log.send(6.2, 8 + n if n < 4 else 6 + n, w, category="make", outputs=[files[n]])
        log.done(6.2, 7.2, 8 + n if n < 4 else 6 + n, w, [files[n]])
    log.peer(7.3, 0.1, c, a, files[6], works=False)
    for n in (6, 7):
        log.peer(7.5, 0.2, c, a, files[n])
    log.send(7.6, 9, a, category="join", inputs=files, outputs=["file-rnd-all"])
    log.done(8, 12.5, 9, a, ["file-rnd-all"], fetched=12.7)
    log.get(12.51, 0.1, a, "file-rnd-all")
    log.leave(13.2, a, "released")
    log.leave(13.2, c, "released")
    return 13.5


def killed_manager(log):
    w = log.join(0.3, 1, 1)
    for n in (1, 2):
        log.run(n - 0.6, 0.9, n, w)
    for n in range(3, 7):
        log.submit(0, n)
    log.send(2.35, 3, w)


def idle_workers(log):
    """Two workers have nothing to do and leave, and a new one comes for the last task."""
    for host in (1, 2):
        w = log.join(0.3, host, 1)
        for n in (0, 2):
            log.run(0.4 + n, 1, host + n, w)
        log.leave(6.5 + host / 10, w, "idle exit")
    w = log.join(7.5, 1, 1)
    log.run(7.6, 1, 5, w, submitted=7)
    log.leave(9, w, "released")
    return 9


def killed_library(log):
    """A call kills its library.

    What the library printed breaks the messages of the worker, so the worker has to go too.
    """

    def library(t, w, number):
        log.put(t, 0.05, w, "file-meta-code", 17000)
        log.send(
            t + 0.05, number, w, cores=2, inputs=["file-meta-code"], library="functions", slots=2, first="INITIAL (0)"
        )
        log.say(t + 0.3, f"rx from {w}: info library-update {number} 2")

    call = {"cores": 0, "calls": "functions"}
    a = log.join(0.3, 1, 2)
    library(0.4, a, 5)
    for n in (1, 2, 3, 4):
        log.submit(0, n)
    for n in (1, 2):
        log.send(0.6, n, a, outputs=[f"file-rnd-out{n}"], **call)
    us = lambda t: int((START + t) * 1e6)
    said = "09/21/26 14:13:21.000000 TASK 1 starts in PID 100"
    log.say(4, f"rx from {a}: complete 40 0 185 185 {us(1)} {us(4)} 0 1")
    log.move(4, 1, "RUNNING", "WAITING_RETRIEVAL")
    log.say(4, f"rx from {a}: {said}", f"Invalid message from worker {a}: {said}", f"worker {a} removed")
    log.move(4, 1, "WAITING_RETRIEVAL", "READY")
    log.back(4, 2)
    log.move(4, 5, "RUNNING", "RETRIEVED", "DONE")
    b = log.join(5, 1, 2)
    library(5.1, b, 6)
    for n in (1, 2, 3, 4):
        start = 5.5 + (n - 1) // 2 * 1.5
        log.send(start, n, b, outputs=[f"file-rnd-out{n}"], **call)
        log.get(start + 1 + 0.1 * (n % 2), 0.05, b, f"file-rnd-out{n}", 48)
        log.done(start, start + 1, n, b, [f"file-rnd-out{n}"], fetched=start + 1.2)
    log.leave(9, b, "released")
    log.move(9, 6, "RUNNING", "RETRIEVED", "DONE")
    return 9.5


def missing_input(log):
    """The input of two tasks is an address that has nothing.  The program gives up after two tries."""
    w, name = log.join(0.3, 1, 2), "url-rnd-nothing"
    log.run(0.5, 1, 1, w)
    error = "error transferring file: curl: (37) Couldn't open file /home/user/work/nothing"
    for n in (2, 3):
        log.submit(0, n)
    for t, key in ((2, "00000000-0000-4000-8000-00000000000A"), (8, "00000000-0000-4000-8000-00000000000B")):
        log.say(t, f"tx to {w}: puturl file:///home/user/work/nothing {name} 0 0 0755 {key}")
        for n in (2, 3):
            log.send(t, n, w, inputs=[name])
        log.say(
            t + 0.1,
            f"rx from {w}: cache-invalid {name} {len(error)} {key}",
            f"{w} invalidated {name} with error: {error}",
        )
        log.say(
            t + 0.1,
            (
                f"vine_current_transfers_set_failure: transfer record for file {name} with id {key} is found, "
                f"but source worker is null"
            ),
            sub="error",
        )
        for n in (2, 3):
            at = int((START + t + 0.2) * 1e6)
            log.say(t + 0.2, f"rx from {w}: complete 40 1 0 0 {at} {at} 0 {n}")
            log.move(t + 0.2, n, "RUNNING", "WAITING_RETRIEVAL", "READY")
    log.say(
        2,
        (
            "File file:///home/user/work/nothing is not marked as a cachable file, but it is used by more "
            "than one task. Marking as cachable."
        ),
    )
    for n in (2, 3):
        log.move(14, n, "READY", "RETRIEVED", "DONE")
    log.leave(15, w, "released")
    return 15


# How each task of the next log ends, as result and reason
ENDS = {
    1: ("failed", "exit code"),
    2: ("failed", "sandbox full"),
    3: ("failed", "stdout missing"),
    4: ("failed", "resource limit"),
    5: ("failed", "output missing"),
    6: ("failed", "end time"),
    7: ("failed", "fixed location"),
    8: ("failed", "library missing"),
    9: ("failed", "library missing"),
    10: ("success", None),
}


def failures(log):
    """Every task fails in another way, and one worker does not answer any more."""

    def fails(task, code, exit_code, before, out="0 0", used=0):
        """The attempt ended at the worker, and the manager wrote these lines before it was done with it."""
        start, us = 0.5 + 1.5 * (task - 1), lambda t: int((START + t) * 1e6)
        log.submit(0, task)
        log.send(start, task, w, outputs=[f"file-rnd-out{task}"])
        log.say(start + 1, f"rx from {w}: complete {code} {exit_code} {out} {us(start)} {us(start + 1)} {used} {task}")
        log.move(start + 1, task, "RUNNING", "WAITING_RETRIEVAL")
        log.say(start + 1.1, *before)
        log.move(start + 1.2, task, "WAITING_RETRIEVAL", "RETRIEVED")
        log.say(start + 1.2, f"{w} done in 1.20s total tasks {task} average 1.20s")
        log.move(start + 1.2, task, "RETRIEVED", "DONE")

    w = log.join(0.3, 1, 2)
    log.say(0, "Peer Transfers enabled")
    for text in ("locating resource monitor executable...", "trying executable at PATH.", "monitoring process: 77"):
        log.say(0, text, sub="rmonitor")
    log.say(0.4, f"{w} needs vault file /home/user/work/vault/temp-rnd-kept as kept")
    log.say(1, "shellcode finished in 0.02s", sub="debug")
    fails(1, 0, 5, [])
    fails(
        2,
        104,
        9,
        [f"Task 2 exhausted disk sandbox on {w}.", "Task 2 failed given max disk limit for sandbox."],
        used=61,
    )
    fails(
        3,
        0,
        0,
        [
            f"tx to {w}: send_stdout 3",
            f"rx from {w}: stdout 3 5000000",
            (
                "Dropping the remaining 4999000 bytes of the stdout of task 3 since stdout length is limited "
                "to 1000 bytes."
            ),
            f"{w} using conservative default average transfer rate of 1.00 MB/s",
            f"{w} will try up to 60 seconds to transfer this 5.00 MB file.",
        ],
        out="5000000 0",
    )
    fails(
        4,
        0,
        2,
        [f'Task 4 exhausted resources on {w}: {{"memory":[100,"MB"]}}', "Task 4 failed given max resource exhaustion."],
        used=8,
    )
    fails(
        5,
        0,
        4,
        [
            f"{w} sending back file-rnd-out5 to /home/user/work/out5",
            f"tx to {w}: get file-rnd-out5",
            f"rx from {w}: error file-rnd-out5 2",
            f"{w}: could not access requested file file-rnd-out5 (No such file or directory)",
        ],
    )
    log.say(7.7, "Cannot open resources summary file: /home/user/work/out5 : No such file or directory", sub="rmonitor")
    for n in (6, 7, 8, 9):
        log.submit(0, n)
    log.say(
        8,
        "task 6 has exceeded its end time",
        "Missing fixed_location dependencies for task: 7",
        "task 7 does not have a needed fixed location input file",
        'task 9 does not match any submitted library named "gone"',
    )
    log.say(8, "function call 8 needs 5 slots, but every instance of library small has 2 slots", sub="notice")
    for n in (6, 7, 8, 9):
        log.move(8, n, "READY", "RETRIEVED", "DONE")
    silent = log.join(0.3, 2, 1)
    log.submit(0, 10)
    log.send(1, 10, silent)
    for t in (4, 7):
        log.say(t, f"tx to {silent}: check", f"Sent keepalive check to worker {silent}")
    log.leave(10, silent, "no heartbeat")
    log.back(10, 10)
    log.send(10.5, 10, w)
    log.done(10.5, 12.5, 10, w)
    log.leave(13, w, "released")
    log.say(13, "  mounts       16        0        8 leaked 8", "   files       14       16       22 leaked 8")
    return 13


def two_managers():
    """One program that made two managers, one after the other."""
    text = ""
    for start, tasks in ((0, 5), (5, 3)):
        log = Log(start)
        w = log.join(start + 0.2, 1, 2)
        for n in range(tasks):
            begin, name = start + 0.3 + n // 2, f"file-rnd-{start}{n}"
            log.submit(start, n + 1)
            log.send(begin, n + 1, w, outputs=[name])
            log.get(begin + 0.9 + 0.03 * (n % 2), 0.02, w, name, 100)
            log.done(begin, begin + 0.9, n + 1, w, [name], fetched=begin + 0.96)
        log.leave(start + 4, w, "released")
        log.say(start + 4.5, "manager end")
        text += log.text()
    return text


def write():
    for make in (killed_worker, killed_manager, idle_workers, killed_library, missing_input, failures):
        log = Log()
        end = make(log)
        log.write(INVENTED / make.__name__.replace("_", "-"), end, end is not None)
    for name, files in (("two-managers", {"debug": two_managers()}), ("rotated", {})):
        if name == "rotated":  # the log grew too large in the middle of a message about a task
            old, middle, new = (INVENTED / "killed-worker" / "vine-logs" / "debug").read_text().partition(": task 9\n")
            files = {"debug.old": old + middle, "debug": new}
        (INVENTED / name / "vine-logs").mkdir(parents=True)
        for file, text in files.items():
            (INVENTED / name / "vine-logs" / file).write_text(text)


write()


# ----------------------------------------------------------------------------------------------- the lists of logs

NAMES = (
    "fork-checkpoints",
    "fork-fixed-location",
    "fork-idle-exit",
    "fork-library-too-many-slots",
    "fork-log-rotation",
    "fork-opt-stdout-limits",
    "fork-peer-on",
    "fork-sandbox-exhaustion",
    "upstream-end-time",
    "upstream-heartbeat-timeout",
    "upstream-input-missing",
    "upstream-library-killed",
    "upstream-library-missing",
    "upstream-manager-killed",
    "upstream-memory-exhaustion",
    "upstream-opt-monitoring",
    "upstream-two-managers",
    "upstream-worker-killed-recovery",
)
PROGRAMS = [*sorted(PUBLIC.iterdir()), *(EXAMPLES / name for name in NAMES)]  # with a transactions log beside them
SMALL = [*PROGRAMS, *sorted(INVENTED.iterdir())]
LARGE = [REAL / "trijet", REAL / "lpc"]


def there(log):
    """This log.  When it is one of those that are not in the repository and not here, the test is skipped."""
    for variable, place in (("VINE_EXAMPLE_LOGS", EXAMPLES), ("VINE_REAL_LOGS", REAL)):
        if log.is_relative_to(place) and not log.exists():
            import pytest  # the server of the browser tests works without it

            pytest.skip(
                f"{variable} has no log {log.relative_to(place)}"
                if os.environ.get(variable)
                else f"{variable} is not set, so there is no log {log.relative_to(place)}"
            )
    return log


def copied(log, folder):
    """The folder, with a copy of the log.

    What is read is kept beside a log, and nothing should be written beside these.
    """
    shutil.copytree(there(log) / "vine-logs", folder / "vine-logs")
    return folder
