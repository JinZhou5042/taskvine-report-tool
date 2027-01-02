"""Logs that are cut, damaged, mixed or strange.

What can be read is read, what cannot be read is counted and named, and nothing that is wrong looks right.
The small logs have the lines that TaskVine and vine-graph write.  Damaged copies of real logs have to go through all
tables, the terminal and the pages without an error.
"""

import random

import polars as pl
import pytest

from taskvine_report import grammar
from taskvine_report.facts import read_facts
from taskvine_report.insights import derive, results_of_tasks
from taskvine_report.metrics import METRICS, compute
from taskvine_report.summary import summary
from tests.logs import ENDS, INVENTED, PUBLIC, SMALL, there
from tests.simulate import START, Log
from tests.test_grammar import difference

UNKNOWN, HOMELESS, IMPORTANT = (
    "every line is known",
    "every attempt has a worker",
    "the tables have every important line",
)


def bad(facts):
    """The checks that say no."""
    return set(facts["checks"].filter(~pl.col("ok"))["name"])


def read(log, folder, end=20, complete=True):
    (facts,) = read_facts(log.write(folder, end, complete))
    return facts


def lines_of(folder):
    return (folder / "vine-logs" / "debug").read_text().splitlines()


def rows(facts, table, *columns):
    return facts[table].select(columns).rows()


# Cut and damaged lines


def test_a_cut_last_line(tmp_path):
    log = Log()
    w = log.join(1)
    log.submit(2, 1)
    log.send(3, 1, w)
    log.write(tmp_path, 0, complete=False)
    with open(tmp_path / "vine-logs" / "debug", "a") as out:
        out.write(f"2026/09/21 14:13:29.00 vine_manager[77]vine: rx from {w}: complete 40")
    (facts,) = read_facts(tmp_path)
    run = facts["run"].row(0, named=True)
    assert (run["cut_lines"], run["unknown_lines"], run["complete"]) == (1, 0, False)
    assert rows(facts, "attempts", "task", "result", "end") == [(1, "unfinished", None)] and bad(facts) == set()


@pytest.mark.parametrize(
    "text",
    [
        "rx from {w}: complete 40",
        "Task 1 state change: TOTALLY NEW FORMAT",
        "tx to {w}: put only-a-name",
        "checkpoint exploded: temp-z",
    ],
)
def test_a_broken_message_is_named_and_the_rest_is_read(text, tmp_path):
    log = Log()
    w = log.join(1)
    log.say(1.5, text.format(w=w))
    log.run(2, 3, 1, w)
    facts = read(log, tmp_path)
    assert facts["run"]["unknown_lines"][0] == 1 and {UNKNOWN} <= bad(facts) <= {UNKNOWN, IMPORTANT}
    ((line, told),) = facts["notices"].filter(pl.col("kind") == "unknown").select("line", "text").rows()
    assert told == text.format(w=w) and lines_of(tmp_path)[line - 1].endswith(told)
    assert rows(facts, "tasks", "task", "result") == [(1, "success")]


def test_bytes_that_are_no_text(tmp_path):
    log = Log()
    log.run(2, 3, 1, log.join(1))
    path = log.write(tmp_path, 20) / "vine-logs" / "debug"
    whole = path.read_bytes().splitlines(keepends=True)
    path.write_bytes(b"".join(whole[:20]) + b"\xff\xfe\n" + b"".join(whole[20:]))
    (facts,) = read_facts(tmp_path)
    assert facts["run"]["lines"][0] == len(whole) + 1 and rows(facts, "tasks", "task", "result") == [(1, "success")]


@pytest.mark.parametrize("run", SMALL, ids=lambda p: p.name)
def test_a_log_that_was_copied_through_windows(run, tmp_path):
    """Every line ends with CR LF then.

    Both engines read the same tables as before, and the lines are found in the file as it is.
    """
    logs = [run / "vine-logs" / name for name in ("debug.old", "debug") if (there(run) / "vine-logs" / name).exists()]
    for log in logs:
        (tmp_path / log.name).write_bytes(log.read_bytes().replace(b"\n", b"\r\n"))
    copies = grammar.log_files(tmp_path)
    assert difference(copies) == []
    for before, after in zip(read_facts(run / "vine-logs"), read_facts(tmp_path), strict=True):
        assert [name for name in before if not before[name].equals(after[name])] == []
    events, last = grammar.scan(copies), sum(log.read_bytes().count(b"\n") for log in logs)
    assert events.text(1, last) == grammar.scan(logs).text(1, last)


def garbage(data, chance):
    noise = [b"\x00\xff\xfe not a log line\n", b"1234 TASK\n", b"\n", b"%%%% \t\t ???\n"]
    return b"".join(
        line + (chance.choice(noise) if number % 7 == 0 else b"")
        for number, line in enumerate(data.splitlines(keepends=True))
    )


def holes(data, chance):
    return b"".join(line for line in data.splitlines(keepends=True) if chance.random() > 0.1)


def mixed(data, chance):
    whole = data.splitlines(keepends=True)
    for _ in range(20):
        a, b = chance.randrange(len(whole)), chance.randrange(len(whole))
        whole[a], whole[b] = whole[b], whole[a]
    return b"".join(whole)


def cut(data, chance):
    return data[: chance.randrange(len(data) // 4, len(data))]


def no_start(data, chance):
    return data[chance.randrange(len(data) // 2) :]


@pytest.mark.parametrize("damage", [garbage, holes, mixed, cut, no_start], ids=lambda f: f.__name__)
@pytest.mark.parametrize("name", sorted(p.name for p in PUBLIC.iterdir()))
def test_a_damaged_log_goes_through_everything(name, damage, tmp_path):
    """The tables, the conclusions, the terminal and every metric.

    With garbage in it the log has to say that lines are not known.
    """
    for seed in range(3):
        folder = tmp_path / str(seed)
        folder.mkdir()
        data = damage((PUBLIC / name / "vine-logs" / "debug").read_bytes(), random.Random(seed))
        (folder / "debug").write_bytes(data)
        for facts in map(derive, read_facts(folder)):
            assert summary(facts, "run")
            for metric in METRICS:
                compute(facts, metric)
            assert facts["run"]["lines"][0] == data.count(b"\n") + (not data.endswith(b"\n"))
            assert damage is not garbage or UNKNOWN in bad(facts)
            assert damage is not cut or not facts["run"]["complete"][0]


# Text of the user that looks like messages


def test_words_of_a_command_are_no_messages(tmp_path):
    """The command stands in the line that a worker is busy, in the description of the task and in the note about a
    recovery.
    """
    command = "python run.py --mode complete 3 state change: put manager end"
    log = Log()
    w = log.join(1)
    log.submit(2, 1, "temp-rnd-abc")
    log.send(3, 1, w, outputs=["temp-rnd-abc"])
    log.lines = [
        (t, n, sub, text.replace("cmd 11", f"cmd {len(command)}").replace("python x.py", command))
        for t, n, sub, text in log.lines
    ]
    log.done(3, 5, 1, w, ["temp-rnd-abc"])
    facts = read(log, tmp_path)
    assert rows(facts, "tasks", "task", "kind", "result", "command", "recovers") == [
        (1, "recovery", "success", command, 0)
    ]
    assert facts["run"]["duration_s"][0] == 20 and len(facts["attempts"]) == 1 and bad(facts) == set()


def test_a_file_can_have_any_name(tmp_path):
    """The name of the first file ends with the letters of a message, the others have names of fields of a task."""
    log = Log()
    w = log.join(1)
    log.submit(2, 4)
    log.say(
        3,
        f"tx to {w}: task 4",
        f"tx to {w}: cmd 11",
        "python x.py",
        f"tx to {w}: category default",
        f"tx to {w}: infile file-a stdout 0",
        f"tx to {w}: outfile file-b put 0",
        f"tx to {w}: outfile file-rnd-vdrbrrejnkqhqtx kill 0",
        f"tx to {w}: cores 3.000",
        f"tx to {w}: end",
        "Task 4 state change: READY (1) to RUNNING (2)",
    )
    log.done(3, 5, 4, w)
    log.say(5, f"{w} sending back file-rnd-vdrbrrejnkqhqtx to /run/staging/vine-task-10.summary")
    facts = read(log, tmp_path)
    assert rows(facts, "task_files", "name", "direction") == [
        ("stdout", "input"),
        ("put", "output"),
        ("kill", "output"),
    ]
    assert rows(facts, "attempts", "task", "cores", "result") == [(4, 3.0, "success")] and bad(facts) == set()


# Workers


def test_workers_with_long_addresses(tmp_path):
    log = Log()
    w = log.join(1)
    old, w.address = w.address, "[2001:db8::7]:9000"
    log.lines = [(t, n, sub, text.replace(old, w.address)) for t, n, sub, text in log.lines]
    log.run(2, 3, 1, w)
    log.say(6, "worker [fe80::1]:9000 connected", "worker [fe80::1]:9000 presented the wrong password")
    facts = read(log, tmp_path)
    assert rows(facts, "sessions", "address", "attempts") == [("[2001:db8::7]:9000", 1)] and bad(facts) == set()


def test_a_connection_that_was_turned_away_is_no_worker(tmp_path):
    log = Log()
    w = log.join(1)
    log.say(
        2,
        "worker 127.0.0.1:6 connected",
        "worker 127.0.0.1:6 authenticating",
        "worker 127.0.0.1:6 presented the wrong password",
        "worker 127.0.0.1:7 connected",
        f"worker {w} opened its probe link from 127.0.0.1:7",
    )
    other = log.join(3, 2)
    facts = read(log, tmp_path)
    assert (
        rows(facts, "sessions", "session", "address", "left") == [(0, w.address, None), (1, other.address, None)]
        and bad(facts) == set()
    )


def test_a_worker_whose_first_words_are_lost(tmp_path):
    """The log was rotated twice, so its beginning is gone.

    The worker is there from its first message on, and its ip stands for its name.
    """
    log = Log()
    w = log.join(1)
    log.run(2, 3, 1, w)
    log.run(6, 3, 2, w)
    log.write(tmp_path, 20)
    path = tmp_path / "vine-logs" / "debug"
    whole = path.read_text().splitlines(keepends=True)
    path.write_text("".join(whole[next(n for n, line in enumerate(whole) if " task 1\n" in line) :]))
    (facts,) = read_facts(tmp_path)
    assert not facts["run"]["start_seen"][0] and facts["run"]["duration_s"][0] == 18
    assert (
        rows(facts, "sessions", "host", "connected", "attempts")
        == [("10.0.0.1", 0.0, 2)]
        == [(facts["workers"]["host"][0], 0.0, 2)]
    )
    assert rows(facts, "attempts", "task", "session", "result") == [(1, 0, "success"), (2, 0, "success")]
    # Its size stood in the lost part, and the check says which tables that touches
    assert facts["sessions"]["cores"].to_list() == [None] and bad(facts) == {"core time adds up"}


def test_a_task_whose_attempt_is_before_the_beginning_of_the_log(tmp_path):
    """It did end, so it is not among those that had not finished, and how it ended is not known."""
    log = Log()
    w = log.join(1)
    log.run(2, 3, 1, w)
    log.run(6, 3, 2, w)
    log.write(tmp_path, 20)
    path = tmp_path / "vine-logs" / "debug"
    whole = path.read_text().splitlines(keepends=True)
    path.write_text("".join(whole[next(n for n, line in enumerate(whole) if "Task 1 state change: RUNNING" in line) :]))
    (facts,) = read_facts(tmp_path)
    text = "1 of 2 tasks succeeded, and 1 ended with a result that is not in the log"
    assert results_of_tasks(facts["tasks"]) == text


def test_a_worker_that_lost_its_state(tmp_path):
    """vine-graph can make a worker forget everything, to test itself.

    Its files are gone then, and the worker stays.
    """
    log = Log()
    w = log.join(1)
    log.run(2, 1, 1, w, outputs=["temp-rnd-a"])
    log.say(5, f"Losing the state of worker {w} on request", sub="notice")
    log.say(5, f"tx to {w}: lose 1", f"rx from {w}: lost 1", f"worker {w} lost its state")
    facts = read(log, tmp_path)
    assert rows(facts, "replicas", "file", "start", "end", "end_reason") == [(0, 3.0, 5.0, "worker lost its state")]
    assert facts["sessions"]["left"].to_list() == [None] and bad(facts) == set()


def test_an_attempt_at_a_worker_that_lost_its_state(tmp_path):
    """The worker did not disconnect then, and its end much later says nothing about the attempt."""
    log = Log()
    w = log.join(1)
    log.send(2, 1, w)
    log.say(3, f"Losing the state of worker {w} on request", sub="notice")
    told = len(log.lines)
    log.say(3, f"task 1 lost worker {w}: 1 of 5 tries used", "Task 1 state change: RUNNING (2) to READY (1)")
    log.send(4, 1, w)
    log.leave(9, w, "lost")
    log.say(9, "Task 1 state change: RUNNING (2) to READY (1)")
    facts = read(log, tmp_path)
    found = rows(facts, "attempts", "try", "result", "reason", "detail", "reason_line")
    assert found[0] == (1, "failed", "worker lost its state", None, told)
    assert found[1][:4] == (2, "failed", "worker lost", "lost")


# The clock


def test_two_processes_wrote_into_one_log(tmp_path):
    """Each manager is a run of its own.

    Lines of another process, here a child that did a transfer, do not make a run longer.
    """
    text = ""
    for number, pid in enumerate((100, 200)):
        log, start = Log(), 3600 * number
        log.lines = [(start, *line[1:]) for line in log.lines]
        log.run(start + 2, 3, 7 + number, log.join(start + 1), submitted=start)
        text += (
            (log.write(tmp_path / str(pid), start + 20) / "vine-logs" / "debug").read_text().replace("[77]", f"[{pid}]")
        )
    text += "2026/09/21 19:00:00.00 vine_manager[201]tcp: connecting to 192.0.2.17 port 9098\n"
    (tmp_path / "debug").write_text(text)
    first, second = read_facts(tmp_path / "debug")
    assert [f["run"].select("pid", "start_epoch", "duration_s").row(0) for f in (first, second)] == [
        (100, START, 20.0),
        (200, START + 3600, 20.0),
    ]
    assert [f["tasks"]["task"].to_list() for f in (first, second)] == [[7], [8]]


@pytest.mark.parametrize("hours, told", [(-4, True), (5.5, True), (-4, False), (0, None)])
def test_the_time_zone(hours, told, tmp_path):
    """The log is in local time.

    A newer manager says how far that is from UTC, for an older one the times that workers report show it.

    Lines from before the manager set its zone are in another one.  Without any hint local time counts as UTC, and the
    table says so with null.
    """
    log = Log()
    if told is not None:
        log.run(2, 3, 1, log.join(1))
    log.write(tmp_path, 20)
    path, shift = tmp_path / "vine-logs" / "debug", pl.duration(minutes=int(60 * hours))
    lines = pl.DataFrame({"line": path.read_text().splitlines()}).with_columns(
        at=pl.col("line").str.head(19).str.to_datetime("%Y/%m/%d %H:%M:%S") + shift
    )
    text = (
        lines.select(pl.col("at").dt.strftime("%Y/%m/%d %H:%M:%S") + pl.col("line").str.slice(19)).to_series().to_list()
    )
    if told:
        sign, minutes = "-" if hours < 0 else "+", int(abs(60 * hours))
        zone = f"{sign}{minutes // 60:02d}{minutes % 60:02d}"
        text[0:0] = [
            "2026/09/21 14:13:20.00 vine_manager[77]tcp: listening on port 9122",
            (
                f"{text[0][:22]} vine_manager[77]vine: manager timezone at startup: local_time=2026-09-21 "
                f"00:00:00 tz_abbr=XYZ tz_offset={zone}"
            ),
        ]
    path.write_text("\n".join(text) + "\n")
    (facts,) = read_facts(tmp_path)
    run = facts["run"].row(0, named=True)
    assert (run["start_epoch"], run["duration_s"]) == (START, 20.0) and run["utc_offset_s"] == (
        None if told is None else 3600 * hours
    )
    assert run["timezone"] == ("XYZ" if told else None) and bad(facts) == set()


def test_the_times_of_a_worker_are_exact(tmp_path):
    """The log rounds to hundredths of a second, a worker reports microseconds."""
    log = Log()
    w = log.join(1)
    log.submit(2, 1)
    log.send(3, 1, w)
    log.done(3.123456, 4.654321, 1, w)
    log.lines = [(t + (t > 4), *line) for t, *line in log.lines]  # the manager heard of it a second later
    facts = read(log, tmp_path)
    assert facts["attempts"].select(pl.col("exec_start", "exec_end").round(6)).row(0) == (3.123456, 4.654321)


def test_a_run_that_ends_in_the_same_hundredth_keeps_its_length(tmp_path):
    """The time stamps of the log are rounded down, and that cut 4 ms of every short task."""
    log = Log()
    w = log.join(1)
    for task, start, end in ((1, 3.021, 3.1084), (2, 3.0011, 3.0079)):
        log.submit(2, task)
        log.send(3, task, w)
        log.done(start, end, task, w)
    log.lines = [(int(t * 100) / 100 if 3 < t < 4 else t, *line) for t, *line in log.lines]
    attempts = read(log, tmp_path)["attempts"].sort("task")
    assert attempts["ran_s"].round(6).to_list() == [0.0874, 0.0068]
    times = attempts.select(pl.col("exec_start", "exec_end", "finished").round(6)).rows()
    assert times == [(3.0126, 3.1, 3.1), (3.0, 3.0, 3.0)]


@pytest.mark.parametrize("before", [True, False])
def test_standard_output_comes_from_the_worker_of_its_attempt(before, tmp_path):
    """TaskVine 8 writes its line before the task is finished, and it went to the worker of the try before."""
    log = Log()
    a, b = log.join(0.1, 1), log.join(0.2, 2)
    log.submit(0.5, 1)
    log.send(1, 1, a)
    log.done(1, 2, 1, a, code=40, exit_code=1)
    log.send(3, 1, b)
    line = f"Receiving stdout of task 1 (size: 7 bytes) from {b.address} ({b.host}) ..."
    log.say(3.9 if before else 4.001, line)
    log.done(3, 4, 1, b)
    facts = read(log, tmp_path)
    (sent,) = facts["transfers"].filter(pl.col("purpose") == "stdout").iter_rows(named=True)
    assert (sent["task"], sent["bytes"]) == (1, 7)
    assert sent["source_session"] == facts["attempts"].filter(pl.col("try") == 2)["session"][0]


def test_a_task_keeps_its_words_when_it_could_not_be_sent_again(tmp_path):
    log = Log()
    a, b = log.join(0.1, 1), log.join(0.2, 2)
    log.submit(0.5, 1)
    log.send(1, 1, a, category="fit")
    log.leave(2, a, "lost")
    log.back(2, 1)
    log.say(3, "Task 1 state change: READY (1) to RUNNING (2)", f"Failed to send task 1 to worker {b}.")
    facts = read(log, tmp_path)
    assert facts["attempts"]["category"].to_list() == ["fit", "fit"]
    assert facts["tasks"].select("category", "command").row(0) == ("fit", "python x.py")


# Files


def test_messages_about_things_that_the_log_does_not_have(tmp_path):
    """A copy of a file nobody sent, a transfer from a worker that is gone, a task that is not there."""
    log = Log()
    w = log.join(1)
    log.run(2, 1, 1, w)
    log.say(
        4,
        f"tx to {w}: kill 99",
        f"rx from {w}: cache-update file-zzz 1 1 10 0 0 0 t-9",
        f"Unable to transfer a READY replica from a (1.1.1.1:1) to {w} for file f",
        "Skipping worker source after recent failure : 1.1.1.1",
        f"tx to {w}: puturl workerip://10.9.9.9:4000/temp-x temp-x 1 100 0755 t-1",
        f"tx to {w}: unlink temp-y",
    )
    facts = read(log, tmp_path)
    assert (
        facts["run"]["unknown_lines"][0] == 0
        and rows(facts, "tasks", "task", "result") == [(1, "success")]
        and len(facts["source_skips"]) == 1
    )
    assert (
        rows(facts, "transfers", "route", "source_session", "result") == [("worker to worker", None, "unfinished")]
        and bad(facts) == set()
    )


def test_where_a_file_comes_from(tmp_path):
    """The vault of vine-graph is at the manager.  An address of a kind that nobody has seen counts as a url."""
    log = Log()
    w = log.join(1)
    log.say(
        2,
        *(
            f"tx to {w}: puturl {kind}://x/{name} {name} 1 1048576 0755 {name}"
            for kind, name in (("manager", "temp-a"), ("https", "file-b"), ("gopher", "file-c"))
        ),
    )
    log.say(3, "Failed to put file - /tmp/x (Connection reset by peer)")
    facts = read(log, tmp_path)
    assert (
        facts["transfers"]["route"].to_list() == ["manager to worker", "url to worker", "url to worker"]
        and facts["run"]["unknown_lines"][0] == 0
    )


def test_a_checkpoint(tmp_path):
    log = Log()
    w = log.join(1)
    source = f"{w.address.split(':')[0]}:1001"
    vault = "vault_used=5 vault_reserved=0"
    log.say(
        2,
        *(
            (
                f"checkpoint started: temp-{n} from {source} size=5 required=0 urgent=1 connect_back=0 "
                f"inline=1 {vault} vault_limit=10"
            )
            for n in "abc"
        ),
        "checkpoint queued: temp-d node 3 runtime_us=1 priority=1.0",
    )
    log.say(
        3,
        f"checkpoint complete: temp-a {vault} memory=1 memory_used=5",
        "checkpoint temp-b: Connection reset by peer",
        f"checkpoint failed: temp-b {vault} memory=0 memory_used=5",
    )
    log.say(
        4,
        f"checkpoint complete: temp-z {vault} memory=0 memory_used=0",
        "round summary: seconds=60.0 rounds=10 round_max_us=5 step=x step_us=1",
    )
    facts = read(log, tmp_path)
    assert rows(facts, "transfers", "route", "purpose", "source_session", "bytes", "ended", "result") == [
        ("worker to manager", "checkpoint", 0, 5, end, result)
        for end, result in ((3.0, "ok"), (3.0, "failed"), (None, "unfinished"))
    ]
    assert len(facts["rounds"]) == 1 and bad(facts) == set()


def test_an_output_that_goes_on_to_another_worker(tmp_path):
    """The task made the first copy, the manager sent the second one."""
    log = Log()
    a, b = log.join(1, 1), log.join(1, 2)
    log.run(2, 1, 1, a, outputs=["file-a"])
    log.say(4, f"tx to {b}: put file-a 1 1000000", f"{b} received 1.00 MB in 0.01s (100.00s MB/s) average 100.00s MB/s")
    log.say(5, f"rx from {b}: cache-update file-a 1 1 1000000 {int(START)} 9 {int((START + 5) * 1e6)} X")
    facts = read(log, tmp_path)
    assert rows(facts, "replicas", "session", "start", "source") == [(0, 3.0, "task"), (1, 4.0, "manager")]
    assert (
        rows(facts, "transfers", "route", "dest_session", "result") == [("manager to worker", 1, "ok")]
        and bad(facts) == set()
    )


def test_a_mini_task(tmp_path):
    """TaskVine makes the file at the worker with a small command.

    Its input is no input of the task that needs the file.
    """
    command = "seq 1 9 > made"
    log = Log()
    w = log.join(1)
    log.say(
        2,
        f"tx to {w}: mini_task made task-rnd-a 1 0 0755",
        f"tx to {w}: cmd {len(command)}",
        command,
        f"tx to {w}: category default",
        f"tx to {w}: infile file-meta-x input 0",
        f"tx to {w}: end",
    )
    log.submit(2, 1)
    log.send(2, 1, w, inputs=["task-rnd-a"])
    log.say(2.5, f"rx from {w}: cache-update task-rnd-a 5 1 18 {int(START)} 9094 {int((START + 2.4) * 1e6)} X")
    log.done(3, 4, 1, w)
    facts = read(log, tmp_path)
    assert rows(facts, "files", "name", "kind")[0] == ("task-rnd-a", "mini task") and rows(
        facts, "replicas", "start", "source", "bytes"
    ) == [(2.5, "mini task", 18)]
    assert (
        rows(facts, "task_files", "task", "direction") == [(1, "input")]
        and rows(facts, "attempts", "result") == [("success",)]
        and bad(facts) == set()
    )


# What programs do that go wrong, in the invented logs of logs.py


def test_a_killed_worker():
    (facts,) = read_facts(INVENTED / "killed-worker")
    assert rows(facts, "tasks", "kind", "result", "attempts")[8:] == [
        ("workflow", "success", 2),
        *[("recovery", "success", 1)] * 4,
    ]
    assert facts["attempts"].filter(result="failed").select("task", "session", "reason", "end").rows() == [
        (9, 1, "worker lost", 6.0)
    ]
    assert rows(facts, "sessions", "left", "left_reason") == [(13.2, "released"), (6.0, "lost"), (13.2, "released")]
    assert dict(facts["transfers"].filter(route="worker to worker")["result"].value_counts().iter_rows()) == {
        "ok": 6,
        "failed": 1,
        "worker left": 2,
    }


def test_a_log_in_two_files():
    """The log was rotated in the middle of a message about a task, and it is the same as one that was not."""
    whole, halves = (read_facts(INVENTED / name)[0] for name in ("killed-worker", "rotated"))
    assert (
        len(grammar.log_files(INVENTED / "rotated" / "vine-logs")) == 2
        and [name for name in whole if not whole[name].equals(halves[name])] == []
    )


def test_a_killed_manager():
    (facts,) = read_facts(INVENTED / "killed-manager")
    assert not facts["run"]["complete"][0] and facts["sessions"]["left_reason"].to_list() == [None]
    assert rows(facts, "tasks", "result", "attempts") == [
        *[("success", 1)] * 2,
        ("unfinished", 1),
        *[("unfinished", 0)] * 3,
    ]


def test_two_managers_of_one_process():
    assert [
        (f["run"]["duration_s"][0], len(f["tasks"]), f["tasks"]["result"].unique().to_list(), len(f["sessions"]))
        for f in read_facts(INVENTED / "two-managers")
    ] == [(4.5, 5, ["success"], 1), (4.5, 3, ["success"], 1)]


def test_workers_that_have_nothing_to_do():
    (facts,) = read_facts(INVENTED / "idle-workers")
    assert rows(facts, "sessions", "left_reason", "attempts") == [("idle exit", 2), ("idle exit", 2), ("released", 1)]


def test_a_killed_library():
    """The call that killed it and the one beside it run again with the next library."""
    (facts,) = read_facts(INVENTED / "killed-library")
    assert rows(facts, "libraries", "library", "session", "ended", "calls") == [(5, 0, 4.0, 2), (6, 1, 9.0, 4)]
    assert facts["attempts"].filter(result="failed").select("task", "reason").rows() == [
        (1, "forsaken"),
        (2, "worker lost"),
    ]
    assert facts["sessions"]["left_reason"].to_list() == ["bad message", "released"] and set(
        facts["tasks"]["result"]
    ) == {"success"}


def test_an_input_that_is_not_there():
    (facts,) = read_facts(INVENTED / "missing-input")
    assert rows(facts, "transfers", "route", "result") == [("url to worker", "failed")] * 2 and rows(
        facts, "tasks", "result", "attempts"
    ) == [("success", 1), ("cancelled", 2), ("cancelled", 2)]
    assert facts["attempts"]["reason"].to_list() == [None, *["forsaken"] * 4]


def test_every_way_to_fail():
    (facts,) = read_facts(INVENTED / "failures")
    assert {task: (result, reason) for task, result, reason in rows(facts, "tasks", "task", "result", "reason")} == ENDS
    assert facts["sessions"]["left_reason"].to_list() == ["released", "no heartbeat"] and facts["attempts"].filter(
        task=10
    )["reason"].to_list() == ["worker lost", None]
    assert {"stdout_cut", "manager_error", "leave_silent", "reason_too_many_slots"} <= set(facts["notices"]["kind"])


# What the example programs did


@pytest.mark.parametrize("name", ["upstream-library", "fork-library"])
def test_function_calls_of_both_producers(name):
    """A call says that it needs no core.  It has its share of the cores of the library."""
    (facts,) = read_facts(PUBLIC / name / "vine-logs")
    calls = facts["tasks"].filter(pl.col("library").is_not_null())
    assert (
        len(calls) == 3
        and set(calls["result"]) == {"success"}
        and len(facts["libraries"]) == 1
        and set(facts["libraries"]["calls"]) == {3}
    )
    assert facts["attempts"].join(calls.select("task"), "task")["cores"].min() > 0


def test_a_task_that_used_up_its_tries():
    (facts,) = read_facts(PUBLIC / "fork-max-retries" / "vine-logs")
    assert facts["attempts"].filter(pl.col("task") == 2)["reason"].to_list()[0] == "worker lost"
    assert facts["tasks"].filter(pl.col("task") == 2).select("result", "reason").rows() == [
        ("failed", "retries used up")
    ]


def test_exit_codes():
    """kill -9 $$ ends the shell by a signal, which TaskVine reports as a result with exit code 9."""
    (facts,) = read_facts(PUBLIC / "upstream-nonzero-exit" / "vine-logs")
    assert sorted(facts["tasks"]["exit_code"].drop_nulls()) == [0, 1, 3, 9, 42, 255]
    assert set(facts["tasks"].filter(pl.col("exit_code") != 0)["reason"]) == {"exit code"}


def test_what_the_log_says_about_a_file_that_nobody_moves(tmp_path):
    """A cached file that is not valid any more, and a file that has no source yet, belong to no transfer.  The line
    itself is kept among the messages.
    """
    log = Log()
    a, b = log.join(1), log.join(1, 1)
    log.submit(1, 7)
    log.peer(2, 0.5, a, b, "temp-rnd-a", works=False)
    log.say(20, f"rx from {a}: cache-invalid temp-rnd-b 5", f"{a} invalidated temp-rnd-b with error: wrong")
    log.say(21, "task 7 has no ready transfer source for temp temp-rnd-c")
    (facts,) = read_facts(log.write(tmp_path, 30))
    assert facts["run"]["unknown_lines"][0] == 0 and facts["transfers"]["result"].to_list() == ["failed"]
    said = facts["notices"].filter(pl.col("kind").is_in(["cache_broken", "invalidated", "waits_for_file"]))
    assert said.select("time", "session", "task").rows() == [(20.0, 0, None), (20.0, 0, None), (21.0, None, 7)]
    assert "temp-rnd-b" in said["text"][0] and "temp-rnd-c" in said["text"][2]
    # The worker says why.  The reason of a failed transfer is its error already, and is no notice
    assert said["text"][1].endswith("invalidated temp-rnd-b with error: wrong")


@pytest.mark.parametrize("last", ["cores 2.000", ": complete 0 0 "])
def test_a_log_that_ends_between_two_lines_of_one_event_is_sound(tmp_path, last):
    """A running manager has written the first line and not the next one, so nothing is missing."""
    lines = (PUBLIC / "fork-lose-worker" / "vine-logs" / "debug").read_text().splitlines(keepends=True)
    after = max(n for n, line in enumerate(lines) if last in line)
    (tmp_path / "vine-logs").mkdir()
    (tmp_path / "vine-logs" / "debug").write_text("".join(lines[: after + (last[0] == ":")]))
    (facts,) = read_facts(tmp_path)
    assert bad(facts) == set()
