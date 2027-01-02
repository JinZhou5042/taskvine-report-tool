"""Every rule has a log in which it has to speak and logs in which it must not."""

import json
import pathlib
import re

import polars as pl
import pytest

from taskvine_report import lists as tables
from taskvine_report.facts import read_facts
from taskvine_report.insights import RULES, derive
from taskvine_report.insights.conclusions import checked_rules
from taskvine_report.metrics import compute
from taskvine_report.summary import summary
from tests.logs import PUBLIC, REAL, SMALL, there
from tests.simulate import Log
from tests.test_texts import WORDS


def busy(log, workers, start, end, first=1, seconds=10.0, cores=1, **what):
    """Fills all cores of the workers with short tasks."""
    task = first
    for w in workers:
        for _ in range(w.cores // cores):
            t = start
            while t + seconds <= end:
                log.run(t, seconds - 0.05, task, w, cores=cores, **what)
                task, t = task + 1, t + seconds
    return task


def healthy(log):
    busy(log, [log.join(1, n) for n in range(4)], 1.5, 600)
    return 602


def short(log):
    """Mostly idle, with a long last task, but far too short to say anything."""
    a, b = log.join(1, 0), log.join(1, 1)
    last = busy(log, [a], 1, 12, seconds=1)
    log.run(12, 30, last, b)
    return 45


# Cases that look like a problem and are none


def few_peer_failures(log):
    end = healthy(log)
    a, b = log.join(2, 10, cores=1), log.join(2, 11, cores=1)
    busy(log, [a, b], 3, 600, first=5000)
    for n in range(400):
        log.peer(5 + n, 0.5, a, b, f"temp-rnd-{n}", works=n % 20 != 0)
    return end


def one_lost_worker(log):
    end = healthy(log)
    w = log.join(1, 9)
    log.submit(1, 9000)
    log.send(2, 9000, w)
    log.leave(12, w, "lost")
    log.back(12, 9000)
    busy(log, [log.join(13, 9)], 13, 600, first=9001)
    log.submit(1, 9900)
    return end


def workers_reconnect_once(log):
    for n in range(30):
        name = f"worker-{n:032x}"
        w = log.join(1, n, cores=1, name=name)
        task = busy(log, [w], 2, 300, first=1 + 200 * n)
        log.leave(300, w, "idle exit")
        busy(log, [log.join(301, n, cores=1, name=name)], 302, 600, first=task)
    return 602


def small_recovery(log):
    end = healthy(log)
    w = log.join(1, 9, cores=1)
    for n in range(3):
        log.submit(5, 7000 + n, makes=f"temp-rnd-lost{n}")
        log.send(6 + 5 * n, 7000 + n, w)
        log.done(6 + 5 * n, 10 + 5 * n, 7000 + n, w)
    busy(log, [w], 22, 600, first=7100)
    return end


def libraries_start(log):
    end = healthy(log)
    for n in range(20):
        w = log.join(1, 20 + n, cores=1)
        send_library(log, 1.5, 8000 + n, w, ready=1.6)
        busy(log, [w], 2, 600, first=20000 + 100 * n, cores=1)
    return end


def fits_after_a_while(log):
    end = healthy(log)
    w = log.join(29, 9, cores=8)
    log.submit(1, 9000)
    log.send(30, 9000, w, cores=8)
    log.done(30, 599, 9000, w)
    return end


# Cases with a problem


def send_library(log, t, task, w, ready=None):
    log.send(t, task, w, library="fx", category="library", first="INITIAL (0)")
    if ready is not None:
        log.say(ready, f"rx from {w}: info library-update {task} 2")


def peers_refused(log):
    end = healthy(log)
    a, b = log.join(1, 10), log.join(1, 11)
    for n in range(50):
        log.submit(2, 5000 + n)
        log.send(3 + 2 * n, 5000 + n, b, inputs=[f"temp-rnd-{n}"])
        log.peer(3 + 2 * n, 1, a, b, f"temp-rnd-{n}", works=False)
        log.done(4 + 2 * n, 4 + 2 * n, 5000 + n, b, code=40, exit_code=1)
    return end


def machine_vanishes(log):
    good = [log.join(1, n) for n in range(4)]
    bad = [log.join(1, 50) for _ in range(5)]
    task = busy(log, good, 1.5, 600)
    for w in bad:
        for _ in range(4):
            log.submit(0, task)
            log.send(2, task, w)
            log.back(200, task)
            task += 1
    for w in bad:
        log.leave(200, w, "lost")
    return 602


def workers_come_and_go(log):
    healthy(log)
    for n in range(2):
        for turn in range(29):
            w = log.join(2 + 20 * turn, 30 + n, name=f"worker-again-{n}")
            busy(log, [w], 3 + 20 * turn, 15 + 20 * turn, first=10000 + 1000 * n + 20 * turn)
            log.leave(20 + 20 * turn, w, "kicked")
    return 602


def end_in_the_queue(log, tasks, start=30):
    for task in tasks:
        log.submit(0, task)
        log.move(start + task % 7, task, "READY", "RETRIEVED", "DONE")


def tasks_never_sent(log):
    end = healthy(log)
    end_in_the_queue(log, range(9000, 9100))
    return end


def no_success_after_half(log):
    """No task is sent after half of the run, and the manager ends the tasks that wait."""
    workers = [log.join(1, n) for n in range(4)]
    busy(log, workers, 1.5, 300)
    end_in_the_queue(log, range(9000, 9100), 400)
    return 602


def few_tasks_never_sent(log):
    end = healthy(log)
    end_in_the_queue(log, range(9000, 9003))
    return end


def too_few_tasks(log):
    for n in range(4):
        w = log.join(1, n)
        for turn in range(59):
            log.run(2 + 10 * turn, 9.95, 1 + 100 * n + turn, w, submitted=2 + 10 * turn)
    return 602


def late_start(log):
    """The tasks and the workers are there, but the program lets the manager send nothing for a long time."""
    workers = [log.join(1, n) for n in range(4)]
    busy(log, workers, 400, 600)
    return 602


def long_last_task(log):
    workers = [log.join(1, n) for n in range(4)]
    busy(log, workers, 1.5, 300)
    log.run(290, 310, 9000, log.join(1, 9, cores=1))
    return 602


def recovery_wave(log):
    healthy(log)
    gone = log.join(1, 60)
    log.submit(1, 6000)
    log.send(2, 6000, gone, outputs=[f"temp-rnd-out{n}" for n in range(16)])
    log.done(2, 90, 6000, gone, outputs=[f"temp-rnd-out{n}" for n in range(16)])
    log.leave(100, gone, "lost")
    spare = [log.join(1, 61 + n) for n in range(4)]
    for n in range(16):
        w = spare[n // 4]
        log.submit(101, 6100 + n, makes=f"temp-rnd-out{n}")
        log.send(102, 6100 + n, w, outputs=[f"temp-rnd-out{n}"])
        log.done(102, 400, 6100 + n, w, outputs=[f"temp-rnd-out{n}"])
    return 602


def libraries_die(log):
    end = healthy(log)
    for n in range(12):
        w = log.join(1, 20 + n)
        send_library(log, 5, 8000 + n, w, ready=6 if n < 3 else None)
        log.leave(60, w, "lost")
    return end


def slow_machine(log):
    task = busy(log, [log.join(1, n) for n in range(5)], 1.5, 600)
    busy(log, [log.join(1, 9)], 1.5, 600, first=task, seconds=40)
    return 602


def slow_link(log):
    end = healthy(log)
    workers = [log.join(1, 70 + n, cores=1) for n in range(4)]
    busy(log, workers, 2, 600, first=30000)
    for w in workers:
        for n in range(40):
            log.peer(
                3 + 10 * n,
                9 if w is workers[0] else 0.1,
                w,
                workers[(workers.index(w) + 1) % 4],
                f"temp-rnd-{workers.index(w)}-{n}",
            )
    return end


def workers_for_nothing(log):
    busy(log, [log.join(1, n) for n in range(4)], 1.5, 600)
    for n in range(12):
        log.leave(100, log.join(1, 80 + n), "idle exit")
    return 602


def gpus_for_nothing(log):
    busy(log, [log.join(1, n, gpus=2) for n in range(4)], 1.5, 600)
    return 602


def slow_fetching(log):
    task = 1
    for n in range(4):
        w = log.join(1, n)
        for _ in range(4):
            for turn in range(29):
                log.submit(0, task)
                log.send(2 + 20 * turn, task, w)
                log.done(2 + 20 * turn, 12 + 20 * turn, task, w, fetched=21 + 20 * turn)
                task += 1
    return 602


def never_fits(log):
    end = healthy(log)
    w = log.join(1, 9, cores=16)
    log.submit(1, 9000)
    log.send(2, 9000, w, cores=8)
    log.leave(100, w, "lost")
    log.back(100, 9000)
    log.say(105, "There are tasks that cannot fit any currently connected worker:", sub="notice")
    return end


def gets_all_of_a_worker(log):
    """A task that asks for no cores gets the whole worker, so 16 cores do not show that it needs 16."""
    end = healthy(log)
    w = log.join(1, 9, cores=16)
    log.submit(1, 9000)
    log.send(2, 9000, w, cores=16)
    log.leave(100, w, "lost")
    log.back(100, 9000)
    return end


def tasks_exit(log):
    end = healthy(log)
    w = log.join(1, 9)
    for n in range(20):
        log.submit(2, 9000 + n)
        log.send(3 + n, 9000 + n, w)
        log.done(3 + n, 3.5 + n, 9000 + n, w, exit_code=3)
    return end


def checkpoints_refused(log, tries=30, works=False):
    """The manager asks for the same file again and again.  It gets another one at once."""
    end, w = healthy(log), log.join(2, 9, cores=1)
    busy(log, [w], 3, 600, first=5000)
    for n in range(tries):
        name = "temp-rnd-b" if works and n else "temp-rnd-a"
        log.checkpoint(5 + n, 0.5, w, name, works=works and n > 0)
    return end


def few_checkpoints_refused(log):
    return checkpoints_refused(log, works=True)


def workers_vanish(log):
    """Six of eight workers are lost at once, and others come two minutes later."""
    workers = [log.join(1, n) for n in range(8)]
    task = busy(log, workers, 1.5, 300)
    for n, w in enumerate(workers[:6]):
        log.submit(0, task + n)
        log.send(301, task + n, w)
        log.leave(302 + n / 5, w, "lost")
        log.back(302 + n / 5, task + n)
    busy(log, [*workers[6:], *(log.join(420, 20 + n) for n in range(6))], 421, 600, first=task + 10)
    return 602


def workers_leave_at_the_end(log):
    """All workers go at once when the last task is done."""
    workers = [log.join(1, n) for n in range(8)]
    busy(log, workers, 1.5, 600)
    for w in workers:
        log.leave(601, w, "lost")
    return 700


Facts = type("Facts", (dict,), {})  # the lists keep their answers with the facts, so these need attributes
WEB = pathlib.Path(__file__).parents[1] / "taskvine_report" / "web"
SPEAKS = {
    "checkpoints_fail": (
        checkpoints_refused,
        "All 30 requests for a checkpoint failed",
        "They were for 1 file, and the manager asked for one of these 30 times without getting it.",
    ),
    "workers_gone_at_once": (
        workers_vanish,
        "6 of 8 workers connected at one moment were gone within 1 s",
        "This was at 5 min 2 s, and the next one connected 1 min 58 s later.",
    ),
    "peer_transfers_fail": (
        peers_refused,
        "No transfer between different addresses worked",
        "All 50 transfers failed, all of them with connection refused.",
    ),
    "workers_lost": (
        machine_vanishes,
        "5 worker connections were lost",
        "20 attempts were at these workers when the connection ended.",
    ),
    "workers_reconnect": (
        workers_come_and_go,
        "6 workers connected 62 times",
        "58 of these connections were closed by the manager after repeated failed transfers.",
    ),
    "cores_idle": (
        too_few_tasks,
        "76% of the core time was idle",
        "The tasks that waited at the same time asked for 0% of these cores.",
    ),
    "long_tail": (
        long_last_task,
        "The last 10% of the tasks took 55% of the run",
        "The last 47 tasks ended within 5 min 29 s, and 89% of the cores were idle in that time.",
    ),
    "files_lost": (
        recovery_wave,
        "16 recovery tasks for files that no worker had",
        "They were submitted in 1 wave at 1 min 41 s.",
    ),
    "libraries_do_not_start": (
        libraries_die,
        "9 of 12 libraries ended without a start",
        "9 were on a worker whose connection ended.",
    ),
    "slow_machines": (
        slow_machine,
        "Tasks on 1 machine took 3.5× the mean of their category",
        "56 attempts succeeded on node009.example.test.",
    ),
    "slow_sources": (
        slow_link,
        "Files from 1 machine came with less than a tenth of the median speed",
        "This machine sent at 109 KiB/s, and the median machine at 9.5 MiB/s.",
    ),
    "workers_unused": (
        workers_for_nothing,
        "12 of 16 connections never got a task",
        "Half of them were connected for 1 min 39 s or longer, and the longest for 1 min 39 s.",
    ),
    "gpus_unused": (gpus_for_nothing, "No task requested a GPU", "All 4 worker connections had GPUs."),
    "results_wait": (
        slow_fetching,
        "Finished attempts held 43% of the core time",
        "The manager had their result 9 s later on average, and 9 s later at most.",
    ),
    "tasks_too_big": (
        never_fits,
        "The manager wrote that tasks did not fit any connected worker",
        "It wrote this once, first at 1 min 45 s.",
    ),
    "no_success_at_the_end": (
        no_success_after_half,
        "No task succeeded in the last 5 min 11 s",
        "The last one succeeded at 4 min 51 s and 100 tasks failed after that.",
    ),
    "tasks_end_in_the_queue": (
        tasks_never_sent,
        "100 of 1,044 tasks ended in the queue",
        "No worker had them at that time, and 100 had a result that was not retrieved.",
    ),
    "tasks_fail": (
        tasks_exit,
        "20 of 964 tasks failed",
        (
            "The log says that the command ended with a status other than 0, which is an exit code or a "
            "signal number, most often 3."
        ),
    ),
    "log_incomplete": (
        None,
        "The log has no end of the manager",
        "Its last line is 9 min 51 s after the start of the run.",
    ),
}
SILENT = {
    "checkpoints_fail": few_checkpoints_refused,
    "workers_gone_at_once": workers_leave_at_the_end,
    "peer_transfers_fail": few_peer_failures,
    "workers_lost": one_lost_worker,
    "workers_reconnect": workers_reconnect_once,
    "cores_idle": short,
    "long_tail": short,
    "files_lost": small_recovery,
    "libraries_do_not_start": libraries_start,
    "slow_machines": healthy,
    "slow_sources": few_peer_failures,
    "workers_unused": workers_reconnect_once,
    "gpus_unused": healthy,
    "results_wait": healthy,
    "tasks_too_big": fits_after_a_while,
    "no_success_at_the_end": healthy,
    "tasks_end_in_the_queue": few_tasks_never_sent,
    "tasks_fail": one_lost_worker,
    "log_incomplete": healthy,
}


def insights(case, folder, complete=True):
    log = Log()
    (facts,) = read_facts(log.write(folder, case(log), complete))
    assert facts["run"]["unknown_lines"][0] == 0
    return derive(facts)


def test_every_rule_has_both_cases():
    assert set(SPEAKS) == set(SILENT) == set(RULES)


@pytest.mark.parametrize("name", RULES)
def test_rule_speaks(name, tmp_path):
    case, title, words = SPEAKS[name]
    out = insights(case or healthy, tmp_path, complete=case is not None)
    found = out["insights"].filter(pl.col("rule") == name)
    assert len(found) == 1, out["insights"]["title"].to_list()
    row = found.row(0, named=True)
    assert (row["title"], row["text"]) == (title, words)
    # The evidence has to be there, and the times have to be inside the run
    last = out["run"]["lines"][0]
    assert row["lines"] and all(1 <= line <= last for line in row["lines"])
    assert 0 <= row["start"] <= row["end"] <= out["run"]["duration_s"][0]
    assert row["cost_core_s"] >= 0
    # The link of a finding opens as many rows as it says, and never a whole table.  The card that it leads to is on its
    # page
    where = json.loads(row["where"])
    if row["table"]:
        assert where and 0 < row["rows"] == tables.page(Facts(out), row["table"], where=where)["matched"]
    else:
        assert not where and name in (
            "cores_idle",
            "results_wait",
            "log_incomplete",
            "workers_gone_at_once",
            "no_success_at_the_end",
        )
    assert (
        not row["card"]
        or f'"{row["card"]}"'
        in (WEB / "views" / f"{row['page']}.js").read_text() + (WEB / "views" / "laststeps.js").read_text()
    )


@pytest.mark.parametrize("name", RULES)
def test_rule_is_silent(name, tmp_path):
    assert name not in insights(SILENT[name], tmp_path)["insights"]["rule"].to_list()


@pytest.mark.parametrize(
    "case, rule, words",
    [
        (
            late_start,
            "cores_idle",
            ["The first task was sent 6 min 39 s after the first worker had connected."],
        ),
        (
            slow_link,
            "slow_sources",
            [
                "The machine is node070.example.test.",
                "It sent 40 files to other addresses.  40 of these took 10 ms or longer, 6 min in total.",
                "The speed of a machine is the median of those that took 10 ms or longer.",
            ],
        ),
        (
            machine_vanishes,
            "workers_lost",
            [
                "All 5 lost connections had run a task.",
                "All connections of a machine were lost within 10 s of each other once, 5 connections in total.",
            ],
        ),
        (
            recovery_wave,
            "files_lost",
            [
                "16 attempts of them were sent, and none failed.",
                "Before that, 16 last copies were on a worker whose connection ended.",
            ],
        ),
    ],
)
def test_the_details_of_a_finding(case, rule, words, tmp_path):
    found = insights(case, tmp_path)["insights"].filter(pl.col("rule") == rule)
    assert len(found) == 1 and json.loads(found["details"][0]) == words


def test_the_idle_cores_of_lpc():
    found = (
        derive(read_facts(there(REAL / "lpc"))[0])["insights"].filter(pl.col("rule") == "cores_idle").row(0, named=True)
    )
    assert found["text"] == "The tasks that waited at the same time asked for 94% of these cores."
    assert json.loads(found["details"]) == []


def test_a_finding_without_core_time_has_the_share_of_its_own_kind(tmp_path):
    """No transfer worked in one log and a part of them in the other, and the first of these stands among the largest
    shares.
    """
    found = insights(peers_refused, tmp_path)["insights"]
    of = {rule: (share, of) for rule, share, of in found.select("rule", "share", "share_of").iter_rows()}
    assert (
        of["peer_transfers_fail"] == (1.0, "transfers between addresses") and found["rule"][0] == "peer_transfers_fail"
    )
    ranks = [(of == "core time" or (share or 0) >= 0.5, share or 0) for share, of in of.values()]
    assert ranks == sorted(ranks, reverse=True)


def test_failed_tasks_come_first(tmp_path):
    """Twenty of many tasks failed, and they stand before the larger share of idle cores."""

    def case(log):
        tasks_exit(log)
        for n in range(8):
            log.join(1, 40 + n)
        return 602

    out = insights(case, tmp_path)
    assert out["insights"]["rule"][0] == "tasks_fail" and "cores_idle" in out["insights"]["rule"]
    assert out["insights"]["share_of"][0] == "tasks" and out["insights"]["share"][0] == pytest.approx(20 / 964)
    assert out["outlook"]["headline"][0].startswith(
        "944 of 964 tasks succeeded, and 20 failed. The log says of each failed task that the command ended with a "
        "status other than 0, which is an exit code or a signal number. 2.1% of the attempts failed. "
    )


def test_the_headline_has_every_task(tmp_path):
    """Every result of a task has its number, and together they are all tasks."""

    def case(log):
        w = log.join(1, 1)
        for n in range(4):
            log.run(2 + n, 0.5, 1 + n, w)
        for n in range(3):
            log.submit(2, 10 + n)
            log.send(10 + n, 10 + n, w)
            log.done(10 + n, 10.5 + n, 10 + n, w, exit_code=3)
        log.submit(2, 20)
        log.move(20, 20, "READY", "RETRIEVED", "DONE")
        log.submit(2, 30)
        log.submit(2, 31)
        return 50

    out = insights(case, tmp_path)
    assert out["outlook"]["headline"][0].startswith(
        "4 of 10 tasks succeeded, 3 failed, 1 had a result that was not retrieved, "
        "and 2 had not finished when the log ended. "
    )


def told_below(out):
    return {
        rule: why
        for rule, state, why in conclusions(out)["checked"].select("rule", "state", "why").iter_rows()
        if state == "below the limit"
    }


def conclusions(out):
    return compute(Facts(out), "conclusions").tables


@pytest.mark.parametrize(
    "case, rule, words",
    [
        (
            few_peer_failures,
            "peer_transfers_fail",
            "20 of 400 transfers failed. It stands out from 20 failed transfers and 10% of all on.",
        ),
        (
            one_lost_worker,
            "workers_lost",
            "1 connection was lost with 1 attempt and 0.083% of the core time. It stands out from 10 attempts and 2% "
            "of the core time on.",
        ),
        (
            workers_reconnect_once,
            "workers_reconnect",
            "30 workers connected 60 times. It stands out from 20 connections and 5 for each worker on.",
        ),
        (
            small_recovery,
            "files_lost",
            "3 recovery tasks took 0.1% of the core time. It stands out from 10 tasks and 1% of the core time on.",
        ),
        (
            few_checkpoints_refused,
            "checkpoints_fail",
            "1 of 30 requests for a checkpoint failed. It stands out from 20 requests and 10% of all on.",
        ),
    ],
)
def test_a_rule_below_its_limit_says_what_it_counted(case, rule, words, tmp_path):
    assert told_below(insights(case, tmp_path))[rule] == words


def test_only_a_true_zero_says_none(tmp_path):
    """What a rule did not find was not there at all, for the things that can be counted in the tables."""
    for n, case in enumerate({*SILENT.values(), *(case for case, *_ in SPEAKS.values() if case)}):
        out = insights(case, tmp_path / str(n))
        none = set(conclusions(out)["checked"].filter(pl.col("state") == "nothing found")["rule"])
        sessions, transfers = out["sessions"], out["transfers"]
        there = {
            "workers_lost": "lost" in sessions["left_reason"],
            "workers_reconnect": len(sessions) > len(out["workers"]),
            "tasks_fail": "failed" in out["tasks"].filter(pl.col("kind") == "workflow")["result"],
            "files_lost": "recovery" in out["tasks"]["kind"],
            "workers_unused": len(sessions.filter((pl.col("attempts") == 0) & (pl.col("libraries") == 0))) > 0,
            "cores_idle": "idle" in out["core_ledger"]["state"],
            "peer_transfers_fail": len(
                transfers.filter(
                    (pl.col("route") == "worker to worker") & ~pl.col("same_machine") & (pl.col("result") == "failed")
                )
            )
            > 0,
        }
        assert not none & {rule for rule, some in there.items() if some}, case.__name__


# The texts point at what is unusual.  They state facts and leave the reasons to the reader

GUESSES = re.compile(r"\b(so|may|its? cause|why)\b", re.I)  # and the words of test_texts.py
# A number with its unit, and a duration such as 3 h 19 min is one of them
NUMBER = re.compile(r"\d[\d,.]*(?: ?(?:ms|s|min|h|d)\b(?: \d+ (?:ms|s|min|h)\b)*)?")


def check_words(out):
    """One finding has a fact as its title and one sentence with at most three numbers, and no text says why."""
    for row in out["insights"].iter_rows(named=True):
        numbers = NUMBER.sub("#", row["text"])
        assert numbers.count("#") <= 3 and row["text"].endswith(".") and not re.search(r"[.!?;:] ", numbers), row[
            "text"
        ]
        assert not row["title"].endswith("."), row["title"]
        # The pages write these moments by the clock when this is chosen
        named = re.findall(rf"\bat ({NUMBER.pattern})", row["text"])
        assert [text for text in named if re.search(r"[a-z]", text)] == list(json.loads(row["moments"])), row["text"]
        for text in (row["title"], row["text"], *json.loads(row["details"])):
            assert not WORDS.search(text) and not GUESSES.search(text), text
    for text in told_below(out).values():
        assert not WORDS.search(text) and not GUESSES.search(text) and text.endswith("."), text
    for text in (out["outlook"]["headline"][0], *summary(out, "a run")):
        assert not WORDS.search(text) and not GUESSES.search(text), text


@pytest.mark.parametrize("name", [*RULES, "late start"])
def test_the_words_of_every_rule(name, tmp_path):
    case = late_start if name == "late start" else SPEAKS[name][0]
    check_words(insights(case or healthy, tmp_path, complete=case is not None))


@pytest.mark.parametrize("run", [*SMALL, REAL / "trijet", REAL / "lpc"], ids=lambda p: p.name)
def test_the_words_on_every_log(run):
    for facts in read_facts(there(run)):
        check_words(derive(facts))


def test_a_whole_worker_is_no_request(tmp_path):
    out = insights(gets_all_of_a_worker, tmp_path)
    assert "tasks_too_big" not in out["insights"]["rule"].to_list()


@pytest.mark.parametrize("case", [healthy, short])
def test_a_healthy_run_has_no_insight(case, tmp_path):
    out = insights(case, tmp_path)
    assert out["insights"]["title"].to_list() == []
    assert out["outlook"]["headline"][0].endswith("tasks succeeded.")


@pytest.mark.parametrize("run", SMALL, ids=lambda p: p.name)
def test_example_programs(run):
    """They are tiny, so only a failed task or an incomplete log is worth a word."""
    for facts in read_facts(there(run)):
        out = derive(facts)
        assert set(out["insights"]["rule"]) <= {"tasks_fail", "log_incomplete"}
        check_path(out)


def check_path(out):
    path, length = out["critical_path"], out["run"]["duration_s"][0]
    assert path["start"][0] == 0 and abs(path["end"][-1] - length) < 1e-6
    assert (path["start"][1:] - path["end"][:-1]).abs().max() in (None, 0.0)
    assert out["checks"].filter(~pl.col("ok")).height == 0


def test_path_follows_files_and_failures(tmp_path):
    """One task makes a file, the next one reads it, fails with its worker, and runs again."""
    log = Log()
    a, b = log.join(5, 0), log.join(5, 1)
    log.submit(1, 1)
    log.send(6, 1, a, outputs=["temp-rnd-x"])
    log.done(6, 56, 1, a, outputs=["temp-rnd-x"])
    log.submit(1, 2)
    log.send(57, 2, b, inputs=["temp-rnd-x"])
    log.leave(77, b, "lost")
    log.back(77, 2)
    log.send(87, 2, a, inputs=["temp-rnd-x"])
    log.done(87, 187, 2, a)
    out = derive(read_facts(log.write(tmp_path, 190))[0])
    check_path(out)
    steps = [
        (task, what, round(start), round(end))
        for task, what, start, end in out["critical_path"]
        .filter(pl.col("end") - pl.col("start") > 0.5)
        .select("task", "what", "start", "end")
        .iter_rows()
    ]
    assert steps == [
        (1, "not submitted yet", 0, 1),
        (1, "waiting", 1, 6),
        (1, "running", 6, 56),
        (2, "waiting", 56, 57),
        (2, "lost", 57, 77),
        (2, "waiting", 77, 87),
        (2, "running", 87, 187),
        (None, "after the last task", 187, 190),
    ]


@pytest.mark.parametrize(
    "name, headline, rules",
    [
        (
            "trijet",
            "All 5,534 tasks succeeded. 22% of the attempts failed. 50% of the core time was idle.",
            ["cores_idle", "long_tail", "workers_lost", "workers_unused", "files_lost", "gpus_unused", "slow_sources"],
        ),
        (
            "lpc",
            ("All 377 tasks succeeded. 95% of the attempts failed. No transfer between different addresses worked."),
            [
                "peer_transfers_fail",
                "workers_gone_at_once",
                "cores_idle",
                "workers_reconnect",
                "libraries_do_not_start",
                "log_incomplete",
            ],
        ),
    ],
)
def test_real_runs(name, headline, rules):
    out = derive(read_facts(there(REAL / name))[0])
    check_path(out)
    assert out["outlook"]["headline"][0].startswith(headline)
    assert out["insights"]["rule"].to_list() == rules


@pytest.mark.parametrize("name, task, failed", [("trijet", 3504, 7), ("lpc", 4072, 47)])
def test_one_number_for_one_thing(name, task, failed):
    """The findings, the steps and the lists count the same attempts, also those that failed within one step of the
    clock.
    """
    out = derive(read_facts(there(REAL / name))[0])
    mine = out["attempts"].filter(pl.col("task") == task)
    steps = out["critical_path"].filter((pl.col("task") == task) & (pl.col("what") == "lost"))
    assert len(mine) == failed + 1 and len(steps) == failed
    assert (steps["end"] - steps["start"]).sum() == pytest.approx(
        out["tasks"].filter(pl.col("task") == task)["lost_s"][0], abs=1e-6
    )
    for row in out["insights"].iter_rows(named=True):
        if row["table"] and row["rule"] != "log_incomplete":
            assert (
                row["rows"] == tables.page(Facts(out), row["table"], where=json.loads(row["where"]) or None)["matched"]
            ), row["rule"]
        assert all(host in row["text"] + row["details"] for host in json.loads(row["hosts"]))


def test_a_rule_that_has_counted_says_what_it_counted():
    """12 transfers, all of them failed, were told as too few to look at."""
    facts = read_facts(there(PUBLIC / "fork-lose-worker"))[0]
    told = "12 of 12 transfers failed. It stands out from 20 failed transfers and 10% of all on."
    facts = {
        **derive(facts),
        "outlook": pl.DataFrame({"headline": [""], "below": [json.dumps({"peer_transfers_fail": told})]}),
    }
    row = checked_rules(facts).row(by_predicate=pl.col("rule") == "peer_transfers_fail", named=True)
    assert (row["state"], row["why"]) == ("below the limit", told)
