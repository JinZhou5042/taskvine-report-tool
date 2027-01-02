"""What a line of the log stands for in the code of TaskVine that writes it, where that is easy to take for something
else.

Each log here has the lines that the manager writes for one such case, in their order.
"""

import polars as pl
import pytest

from taskvine_report.figures.charts import progress_rows
from taskvine_report.insights import derive
from taskvine_report.metrics import compute
from taskvine_report.metrics.timeline import timeline
from taskvine_report.summary import summary
from tests.simulate import START, Log
from tests.test_odd_logs import bad, read, rows

US = lambda t: int(round((START + t) * 1e6))


def attempts(facts):
    return rows(facts, "attempts", "task", "result", "reason")


# Workers


@pytest.mark.parametrize(
    "words, side",
    [
        ("source because of repeated {} transfer failures: 5/5", "source"),
        ("destination because of repeated {} transfer failures: 10/10", "destination"),
    ],
)
def test_a_worker_is_closed_as_the_source_or_as_the_destination(words, side, tmp_path):
    log = Log()
    w, other = log.join(1), log.join(1)
    log.run(2, 1, 1, w)
    log.say(5, "Releasing worker " + words.format(w.address), sub="notice")
    log.say(5, f"worker {w} removed")
    log.leave(6, other, "lost")
    facts = read(log, tmp_path)
    assert (
        rows(facts, "sessions", "left_reason", "kicked_as") == [("kicked", side), ("lost", None)]
        and facts["run"]["unknown_lines"][0] == 0
    )


def test_a_worker_is_gone_when_it_is_marked(tmp_path):
    log = Log()
    w = log.join(1)
    log.run(2, 1, 1, w)
    log.say(5, f"worker {w} marked for removal")
    log.say(7, f"worker {w} removed")
    assert read(log, tmp_path)["sessions"]["left"].to_list() == [5.0]


def test_a_silent_worker_counts_as_closed_by_the_manager(tmp_path):
    log = Log()
    log.leave(5, log.join(1, name="worker-a"), "no heartbeat")
    log.leave(9, log.join(6, name="worker-a"), "lost")
    whole = compute(read(log, tmp_path), "reconnects").tables["whole"]
    assert whole.select("sessions", "closed", "again").row(0) == (2, 1, 1)


def test_a_worker_over_the_limit_is_turned_away(tmp_path):
    """The manager writes a line of its own for this, which is not the end of the manager and no lost connection."""
    log = Log()
    w = log.join(1, name="worker-a")
    log.say(2, f"draining worker worker-a ({w.address}) as max-workers (1) has been reached.")
    log.say(2, f"worker {w} removed")
    facts = read(log, tmp_path)
    assert rows(facts, "sessions", "left_reason") == [("turned away",)] and facts["run"]["unknown_lines"][0] == 0
    assert compute(facts, "reconnects").tables["whole"].select("sessions", "closed").row(0) == (1, 0)


# Attempts


def test_a_task_that_the_worker_gave_back(tmp_path):
    """The worker sends the result 40 with an exit code of 1 that no process had.

    The time until then is no time of sending.
    """
    log = Log()
    w = log.join(0)
    log.submit(1, 1)
    log.send(2, 1, w)
    log.say(8, f"rx from {w}: complete 40 1 0 0 0 0 0 1", "Task 1 state change: RUNNING (2) to WAITING_RETRIEVAL (3)")
    log.move(8, 1, "WAITING_RETRIEVAL", "READY")
    log.say(8, f"{w} done in 6.00s total tasks 1 average 6.00s")
    log.send(10, 1, w)
    log.done(11, 12, 1, w)
    facts = read(log, tmp_path)
    assert attempts(facts) == [(1, "failed", "forsaken"), (1, "success", None)]
    assert rows(facts, "attempts", "exit_code", "exec_start", "exec_end")[0] == (None, None, None)
    assert (
        rows(facts, "attempts", "finished")[0] == (None,)
        and facts["core_ledger"].filter(attempt=0).select("state", "start", "end").rows() == [("running", 2.0, 8.0)]
        and bad(facts) == set()
    )


def test_an_input_that_the_manager_could_not_send(tmp_path):
    log = Log()
    w = log.join(0)
    log.submit(1, 1)
    log.say(
        2,
        "input file /x/y couldn't be accessed: No such file or directory",
        "Task 1 state change: READY (1) to RUNNING (2)",
        f"Failed to send task 1 to worker {w}.",
        f"tx to {w}: kill 1",
        "Task 1 state change: RUNNING (2) to RETRIEVED (4)",
    )
    facts = read(log, tmp_path)
    assert attempts(facts) == [(1, "failed", "input missing")] and rows(facts, "tasks", "result", "reason") == [
        ("failed", "input missing")
    ]


def test_a_temporary_input_that_is_lost(tmp_path):
    log = Log()
    log.join(0)
    log.submit(1, 1)
    log.say(3, "task 1 needs temp file temp-abc, which was lost")
    log.move(3, 1, "READY", "RETRIEVED")
    assert rows(read(log, tmp_path), "tasks", "result", "reason", "attempts") == [("failed", "input lost", 0)]


def test_a_task_that_is_taken_back(tmp_path):
    """While it runs there is a kill.

    While its result waits there is no line but the missing one that the worker is done.
    """
    log = Log()
    w = log.join(0)
    log.run(1, 1, 1, w)
    for task in (2, 3):
        log.submit(3, task)
        log.send(4, task, w)
    log.say(5, f"tx to {w}: kill 2")
    log.move(5, 2, "RUNNING", "RETRIEVED")
    log.say(6, f"rx from {w}: complete 0 0 0 0 {US(4)} {US(6)} 0 3")
    log.move(6, 3, "RUNNING", "WAITING_RETRIEVAL", "RETRIEVED")
    log.run(8, 1, 4, w, submitted=7)
    assert attempts(read(log, tmp_path)) == [
        (1, "success", None),
        (2, "cancelled", None),
        (3, "cancelled", None),
        (4, "success", None),
    ]


def test_attempts_with_no_result_taken_are_one_group_everywhere(tmp_path):
    log = Log()
    w = log.join(0, cores=2)
    log.run(1, 1, 1, w)
    log.submit(3, 2)
    log.send(4, 2, w)
    log.say(44, f"tx to {w}: kill 2")
    log.move(44, 2, "RUNNING", "RETRIEVED")
    facts = derive(read(log, tmp_path, 45))
    table = lambda name, table="main": compute(facts, name).tables[table]
    assert {"core_s": 40.0} == table("core_time").filter(use="cancelled").select("core_s").row(0, named=True)
    assert set(table("core_states").filter(pl.col("mean") > 0)["series"]) >= {"success", "cancelled"}
    assert "failed" not in set(table("core_states").filter(pl.col("mean") > 0)["series"])
    assert table("attempts_ended", "totals").rows() == [("success", 1), ("cancelled", 1)]
    assert table("categories")["cancelled_core_s"].sum() == 40 and table("categories")["lost_core_s"].sum() == 0
    assert "cancelled" in set(table("last_steps")["what"])
    assert table("numbers").filter(name="tasks whose result was not retrieved")["part"].item() == 1


def test_a_category_with_two_kinds_of_tasks_makes_no_machine_slow(tmp_path):
    """Both machines need 1 s for the short tasks and 9 s for the long ones, and got them in another order."""
    log = Log()
    a, b = log.join(0, 1, cores=1), log.join(0, 2, cores=1)
    for n in range(10):
        for w, task, seconds in ((a, 2 * n + 1, 1 if n < 4 else 9), (b, 2 * n + 2, 1 if n < 6 else 9)):
            log.run(1 + 10 * n, seconds, task, w)
    slow = compute(read(log, tmp_path, 120), "hosts").tables["main"]["slowness"].to_list()
    assert len(slow) == 2 and all(0.75 < one < 1.25 for one in slow)


@pytest.mark.parametrize("many, says", [(19, False), (20, True)])
def test_the_last_tenth_of_few_tasks_is_not_said(many, says, tmp_path):
    log = Log()
    w = log.join(0, cores=1)
    for n in range(many):
        log.run(1 + 2 * n, 1, n + 1, w)
    numbers = compute(derive(read(log, tmp_path, 60)), "numbers").tables["main"]
    assert (numbers.filter(name="last tenth")["value"].item() is not None) == says


def test_progress_does_not_rise_before_a_task_ended(tmp_path):
    log = Log()
    w = log.join(0)
    for task, end in enumerate((7, 61, 62, 93), 1):
        log.run(end - 1, 1, task, w)
    main = compute(read(log, tmp_path, 100), "progress").tables["main"]
    done = [7.01, 61.01, 62.01, 93.01]
    assert main["success"].to_list() == [sum(end <= time + 1e-6 for end in done) for time in main["time"]]
    assert {round(time, 2) for time in main["time"]} >= set(done)


def finish(log, w, task, *before):
    log.submit(1, task)
    log.send(2 * task, task, w)
    log.say(2 * task + 1, f"rx from {w}: complete 0 0 0 0 {US(2 * task)} {US(2 * task + 1)} 0 {task}")
    log.move(2 * task + 1, task, "RUNNING", "WAITING_RETRIEVAL")
    log.say(2 * task + 1, *before)
    log.move(2 * task + 1, task, "WAITING_RETRIEVAL", "RETRIEVED")
    log.say(2 * task + 1, f"{w} done in 1.00s total tasks 1 average 1.00s")


def test_outputs_that_did_not_come(tmp_path):
    """The manager could not store the first, no worker reported the second, and the third is not at the worker."""
    log = Log()
    w = log.join(0)
    asks, failed = (
        (f"{w} sending back file-x to /out/x", f"tx to {w}: get file-x"),
        f"Failed to receive output from worker {w}.",
    )
    finish(
        log,
        w,
        1,
        *asks,
        f"rx from {w}: file file-x 100 0644 1",
        "Could not write file /out/x: No space left on device",
        f"{w.address} ({w.host}) failed to return output file-x to /out/x",
        failed,
    )
    finish(log, w, 2, failed)
    finish(
        log,
        w,
        3,
        *asks,
        f"rx from {w}: error file-x 2",
        f"{w}: could not access requested file file-x (No such file or directory)",
    )
    facts = read(log, tmp_path)
    assert attempts(facts) == [
        (1, "failed", "output transfer"),
        (2, "failed", "output missing"),
        (3, "failed", "output missing"),
    ]
    assert facts["transfers"]["result"].to_list() == ["failed", "not there"]


@pytest.mark.parametrize(
    "monitor, reasons", [(False, ["exit code"] * 3), (True, ["resource limit", "end time", "exit code"])]
)
def test_the_status_of_the_resource_monitor(monitor, reasons, tmp_path):
    log = Log()
    if monitor:
        log.say(0, "locating resource monitor executable...")
    w = log.join(0)
    for task, code in ((1, 2), (2, 3), (3, 9)):
        log.submit(1, task)
        log.send(2 * task, task, w)
        log.done(2 * task, 2 * task + 1, task, w, exit_code=code)
    facts = read(log, tmp_path)
    assert facts["attempts"]["reason"].to_list() == reasons and facts["attempts"]["exit_code"].to_list() == [2, 3, 9]


# Libraries


def test_how_libraries_end(tmp_path):
    """The first is given back before its process started, the second is ended by the manager, and the last goes with
    its worker.
    """
    log = Log()
    w = log.join(0)
    for task in (5, 6, 7):
        log.say(1, f"Task {task} state change: INITIAL (0) to READY (1)")
        log.send(2, task, w, library="lib", slots=4)
    log.say(3, f"rx from {w}: complete 40 1 0 0 0 0 0 5")
    log.move(3, 5, "RUNNING", "WAITING_RETRIEVAL", "RETRIEVED")
    log.say(4, f"tx to {w}: kill 6")
    log.move(4, 6, "RUNNING", "RETRIEVED")
    log.leave(6, w, "lost")
    assert rows(read(log, tmp_path), "libraries", "library", "started", "end_reason") == [
        (5, None, "given back"),
        (6, None, "stopped"),
        (7, None, "worker left"),
    ]


# Files and transfers


def test_ends_that_the_log_does_not_have(tmp_path):
    """An empty file gets no line about its end, and neither does a file that was fetched alone.

    Both are not unfinished.
    """
    log = Log()
    w = log.join(0)
    log.say(1, f"{w} needs file /w/empty as empty", f"tx to {w}: put empty 1 0", f"tx to {w}: file empty 0 0644 1")
    log.say(2, f"{w} needs file /w/full as full", f"tx to {w}: put full 1 50", f"tx to {w}: file full 50 0644 1")
    log.say(3, f"tx to {w}: get temp-a", f"rx from {w}: file temp-a 500 0644 1")
    log.say(4, f"tx to {w}: get temp-b")
    assert rows(read(log, tmp_path), "transfers", "bytes", "result") == [
        (0, "end not in the log"),
        (50, "unfinished"),
        (500, "end not in the log"),
        (None, "unfinished"),
    ]


def test_files_that_a_worker_already_has(tmp_path):
    log = Log()
    w = log.join(0)
    update = f"rx from {w}: cache-update {{}} 1 1 1000 {int(START)} 5 {US(0)} X"
    log.say(1, update.format("file-old"))
    log.run(2, 1, 1, w, outputs=["temp-new"])
    assert rows(read(log, tmp_path), "replicas", "source") == [("already there",), ("task",)]


# Messages


def test_the_notice_about_tasks_that_fit_no_worker_names_no_task(tmp_path):
    log = Log()
    log.join(0)
    log.submit(1, 1)
    log.submit(1, 2)
    log.say(5, "There are tasks that cannot fit any currently connected worker:", sub="notice")
    facts = read(log, tmp_path)
    assert facts["notices"].filter(kind="unfit")["task"].to_list() == [None]


@pytest.mark.parametrize(
    "text",
    [
        "vine_task_add_input: invalid null argument.",
        "vine_task_add_input: invalid remote name /a: cannot start with a slash.",
        "vine_task_add_output: unsupported output file type",
        "vine_task_add_execution_context: context_file cannot be null",
        "vine_task_set_snapshot_file: monitor_snapshot_file cannot be null",
        "going on from /a/b, where earlier runs completed 7 tasks",
        "looked for lost outputs in 5 us: 3 nodes will read some",
        "removed node 4",
        "the run is stuck: 3 nodes wait",
        "vine_graph run failed: no worker",
        "checkpoint cut 5 of 7",
        "large outputs complete faster than the vault anchors them (5 of 7)",
        "checkpoint-sync: 5 files",
        "completed node 4 without a task",
        "the port range has no free port for the copies of outputs, so workers must reach port 9000",
        "node 3 needs 5 cores; it waits for a larger Worker",
        "node 3 failed (printed once, for a task that the program does not hold; its progress counts them all)",
        "unexpected file type: 9",
    ],
)
def test_messages_of_the_sources(text, tmp_path):
    log = Log()
    log.run(2, 1, 1, log.join(1))
    log.say(4, text)
    log.say(4, text, sub="notice")
    assert read(log, tmp_path)["run"]["unknown_lines"][0] == 0


# ---------------------------------------------------------------------------------- lines of large runs of TaskVine 8


def test_a_task_that_could_not_be_sent_names_its_worker(tmp_path):
    """The line names the worker, which is marked for removal in the next one.

    No other line says how that connection ended.
    """
    log = Log()
    w, other = log.join(1), log.join(1, host=1)
    log.run(3, 1, 1, other, submitted=2)
    log.submit(2, 2)
    log.say(
        5,
        f"{w} failed to send literal data (0 bytes sent).",
        "Task 2 state change: READY (1) to RUNNING (2)",
        f"Failed to send task 2 to worker {w}.",
        f"worker {w} marked for removal",
    )
    log.back(5.2, 2)
    log.say(5.4, f"worker {w} removed")
    log.send(6, 2, other)
    log.done(6, 7, 2, other)
    facts = read(log, tmp_path)
    assert facts["attempts"].select("task", "session", "result", "reason").rows() == [
        (1, 1, "success", None),
        (2, 0, "failed", "send failed"),
        (2, 1, "success", None),
    ]
    assert rows(facts, "sessions", "left", "left_reason")[0] == (5.0, "send failed")
    assert facts["checks"].filter(~pl.col("ok"))["name"].to_list() == []
    text = " ".join("\n".join(summary(derive(facts), "run")).split())
    assert "could not be sent 1" in text and "lost while a task was sent to it 1" in text


def test_the_worker_of_an_input_that_could_not_be_sent_stays(tmp_path):
    log = Log()
    w = log.join(1)
    log.submit(2, 1)
    log.say(3, "Task 1 state change: READY (1) to RUNNING (2)", f"Failed to send task 1 to worker {w}.")
    log.move(3.1, 1, "RUNNING", "RETRIEVED", "DONE")
    log.run(4, 2, 2, w, submitted=2)
    log.leave(9, w, "released")
    facts = read(log, tmp_path)
    assert rows(facts, "attempts", "session", "reason") == [(0, "input missing"), (0, None)] and rows(
        facts, "sessions", "left_reason"
    ) == [("released",)]


def test_a_task_that_left_the_queue_was_never_sent(tmp_path):
    log = Log()
    w = log.join(1)
    log.run(2, 1, 1, w, submitted=1)
    log.submit(2, 2)
    log.move(3, 2, "READY", "RETRIEVED", "DONE")
    facts = read(log, tmp_path)
    assert rows(facts, "tasks", "result", "attempts") == [("success", 1), ("cancelled", 0)]
    assert "1 never sent and result not retrieved, 1 succeeded" in "\n".join(summary(derive(facts), "run"))


def test_a_report_about_a_file_that_was_deleted_makes_no_copy(tmp_path):
    """The report and the message "unlink" passed each other, and the copy stayed to the end of the run."""
    log = Log()
    w = log.join(1)
    key = "0123456789abcdef"
    for n, name in enumerate(("temp-rnd-late", "temp-rnd-early", "temp-rnd-again")):
        ask = f"tx to {w}: puturl_now workerip://10.0.0.9:1024/{name} {name} 1 1000 0755 {key}{n}"
        answer = f"rx from {w}: cache-update {name} 2 1 1000 1796315024 2000 1796315024000000 {key}{n}"
        delete = f"tx to {w}: unlink {name}"
        log.say(2 + n, ask, *([answer, delete] if "early" in name else [delete, answer]))
        if "again" in name:
            log.say(6, ask, answer)
    log.leave(20, w, "lost")
    facts = read(log, tmp_path)
    copies = facts["replicas"].join(facts["files"].select("file", "name"), "file").sort("start")
    assert copies.select("name", "start", "end", "end_reason").rows() == [
        ("temp-rnd-early", 3.0, 3.0, "deleted"),
        ("temp-rnd-again", 6.0, 20.0, "worker left"),
    ]


@pytest.mark.parametrize("order", [("invalid", "unlink"), ("unlink", "invalid")])
def test_a_file_made_after_a_failed_request_is_a_copy(tmp_path, order):
    """A word that the file is not there answers the request, so the report that comes later is about another copy."""
    log = Log()
    w = log.join(1)
    name, key = "temp-rnd-made", "0123456789abcdef0"
    said = {"invalid": f"rx from {w}: cache-invalid {name} 5 {key}", "unlink": f"tx to {w}: unlink {name}"}
    log.say(2, f"tx to {w}: puturl_now workerip://10.0.0.9:1024/{name} {name} 1 1000 0755 {key}")
    log.say(3, *(said[word] for word in order))
    log.say(8, f"rx from {w}: cache-update {name} 2 1 1000 1796315024 2000 1796315024000000 X")
    log.leave(20, w, "lost")
    assert read(log, tmp_path)["replicas"].select("start", "end").rows() == [(8.0, 20.0)]


def test_copies_for_the_vault_have_a_size_and_an_end(tmp_path):
    """The line after the request has the size.

    What the vault gives up has an end of its own, long before the worker leaves.
    """
    log = Log()
    w = log.join(1)
    log.send(2, 1, w, outputs=("temp-rnd-a", "temp-rnd-b", "temp-rnd-c"))
    for n, name in enumerate(("temp-rnd-a", "temp-rnd-b", "temp-rnd-c")):
        key = f"00000000-0000-4000-8000-00000000000{n}"
        log.say(
            4 + n,
            f"tx to {w}: sendurl {name} http://:9041/{n:032x} {key}",
            f"vault asks for {name} of {1000 + n} bytes",
        )
        if n == 0:
            log.say(5, f"rx from {w}: sent {key} 0", f"vault stored {name}")
    log.say(8, "vault gives up temp-rnd-b", "checkpoint withdrawn: temp-rnd-b")
    log.done(2, 9, 1, w)
    log.leave(20, w, "lost")
    facts = read(log, tmp_path)
    copies = facts["transfers"].filter(pl.col("purpose") == "checkpoint")
    assert copies.select("bytes", "ended", "result").rows() == [
        (1000, 5.0, "ok"),
        (1001, 8.0, "given up"),
        (1002, 20.0, "worker left"),
    ]
    assert compute(facts, "routes").tables["main"].select("transfers", "ok", "failed").rows()[-1] == (3, 1, 2)


def test_lines_about_the_vault_are_known(tmp_path):
    log = Log()
    log.say(
        1,
        "looked for lost outputs in 1907426 us: 0 nodes will read some",
        "checkpoint cut 0 -> 8: large outputs 379.0/s, vault capacity 99.8/s",
    )
    log.say(
        1,
        (
            "large outputs complete faster than the vault anchors them (379.0/s against 99.8/s), so only the "
            "outputs on the boundaries of bands of 8 generations are anchored"
        ),
        sub="notice",
    )
    assert read(log, tmp_path)["run"]["unknown_lines"][0] == 0


def test_every_unknown_line_is_kept(tmp_path):
    log = Log()
    for n in range(40):
        log.say(1 + n / 10, f"a line that nobody knows {n}")
    facts = read(log, tmp_path)
    kept = facts["notices"].filter(pl.col("kind") == "unknown")
    assert len(kept) == 40 and kept["count"].unique().to_list() == [40] == facts["run"]["unknown_lines"].to_list()


@pytest.mark.filterwarnings("error:invalid value:RuntimeWarning")
def test_an_attempt_without_a_worker_in_the_log_is_packed(tmp_path):
    """Nothing names its worker, so it holds no core and the timeline has no bar of it."""
    log = Log()
    w = log.join(1)
    log.run(2, 1, 1, w, submitted=1)
    log.submit(2, 2)
    log.move(3, 2, "READY", "RUNNING", "READY")
    facts = read(log, tmp_path)
    assert rows(facts, "attempts", "task", "session") == [(1, 0), (2, None)]
    assert timeline(facts)[:4] == b"TVT1"


def test_tasks_that_all_ended_at_the_very_end_have_their_line_in_the_progress(tmp_path):
    log = Log()
    w = log.join(0)
    log.run(1, 1, 1, w)
    log.submit(1, 2)
    log.move(9, 2, "READY", "RETRIEVED", "DONE")
    progress = compute(read(log, tmp_path, 20), "progress", (0, 9.0))
    (row,) = progress_rows({"progress": progress})
    assert [(line.series, line.number(None)) for line in row.lines] == [
        ("success", "1"),
        ("cancelled", "1"),
        ("all", "2"),
    ]
