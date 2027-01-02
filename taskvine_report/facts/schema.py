"""Every fact table with its columns.  docs/contract.md is made from this file.

Types
    time    seconds since the manager started, stored as float
    s       a length of time in seconds, stored as float
    int, float, text, bool    as they are
    line    a line number of the debug log, counted from 1 through debug.old and debug
    lines   a list of line numbers
A column is null when the log does not say it.
"""

import polars as pl

DTYPES = {
    "time": pl.Float64,
    "s": pl.Float64,
    "int": pl.Int64,
    "float": pl.Float64,
    "text": pl.String,
    "bool": pl.Boolean,
    "line": pl.Int64,
    "lines": pl.List(pl.Int64),
}

# Words that other code and the pages compare with
RESULTS = ("success", "failed", "cancelled", "unfinished")
KINDS = ("workflow", "recovery")
ROUTES = ("manager to worker", "worker to worker", "url to worker", "worker to manager")
PURPOSES = ("needed", "extra copy", "result", "stdout", "checkpoint")
STATES = ("sent", "running", "retrieving", "idle")

# fmt: off
TABLES = {
    "run": ("One row that describes the run.", {
        "pid": ("int", "process that wrote the lines of this run"),
        "start_epoch": ("float", "when the manager started, seconds since 1970 in UTC"),
        "utc_offset_s": ("float", "local time of the log minus UTC at the start, null when the log gives no hint, "
                                  "then local time counts as UTC"),
        "timezone": ("text", "name of the time zone, newer TaskVine only"),
        "duration_s": ("s", "from the start of the manager to its last line"),
        "complete": ("bool", "the log has the end of the manager"),
        "start_seen": ("bool", "the log has the start of the manager, otherwise time 0 is the first line"),
        "version": ("text",
                    "TaskVine version of the manager, or of the first worker when an old manager does not say it"),
        "build": ("text", "who built TaskVine and how"),
        "system": ("text", "system of the manager machine"),
        "port": ("int", "port of the manager"),
        "first_line": ("line", "first line of this run"),
        "last_line": ("line", "last line of this run"),
        "clock_jumps": ("int",
                        "times the local clock of the log jumped, for example at a change to daylight saving time"),
        "lines": ("int", "lines of the whole log"),
        "unknown_lines": ("int", "lines that match no known message"),
        "cut_lines": ("int", "lines cut off at the beginning or end of the log"),
        "message_kinds": ("int", "kinds of messages found in the log"),
        "fields_found": ("int", "fields of the messages found in the log"),
        "fields_used": ("int", "of these, fields that feed a table"),
        "fields_repeated": ("int", "of these, fields that only repeat another field"),
    }),
    "workers": ("One row for each worker process.  A worker that connects again keeps its row.", {
        "worker": ("int", "number of the worker"),
        "name": ("text", "id that the worker gave itself, null when it gave none"),
        "host": ("text", "machine, its ip when the log has lost the line with the name"),
        "os": ("text", "operating system"),
        "arch": ("text", "processor type"),
        "version": ("text", "TaskVine version of the worker"),
        "sessions": ("int", "connections"),
        "attempts": ("int", "attempts sent to it"),
        "cores": ("float", "most cores it reported"),
        "first_connected": ("time", "first connection"),
        "last_seen": ("time", "end of the last connection"),
    }),
    "sessions": ("One row for each connection of a worker.", {
        "session": ("int", "number of the connection"),
        "worker": ("int", "workers.worker"),
        "host": ("text", "machine, its ip when the log has lost the line with the name"),
        "address": ("text", "ip and port of the connection"),
        "connected": ("time", "start of the connection"),
        "left": ("time", "when the manager took it out of use, null when it was still open at the end of the log"),
        "end": ("time", "left, or the end of the run"),
        "kicked_as": ("text", "source or destination, the side of the failed transfers after which the manager "
                              "closed the connection, null when this was not the reason"),
        "left_reason": ("text", "lost when the connection ended and the log gives no reason, idle exit when the "
                                "worker asked to leave after a time without tasks and the manager agreed, released "
                                "when the manager told the worker to disconnect, turned away when more workers were "
                                "connected than max-workers allows, kicked when it closed the connection after "
                                "repeated failed transfers, send failed when the manager wrote that it could not "
                                "send a task and then marked the worker for removal, no heartbeat, too slow, keeps "
                                "failing, evicted, vacated, disk error, disk full, memory full, wall time, "
                                "rejected, bad message, unknown when the log does not say it, null when it was "
                                "still open"),
        "cores": ("float", "most cores it reported"),
        "memory_mb": ("float", "most memory it reported"),
        "disk_mb": ("float", "most disk it reported"),
        "gpus": ("float", "most GPUs it reported"),
        "features": ("text", "features of the worker, joined with commas"),
        "attempts": ("int", "attempts sent to it, with recovery"),
        "libraries": ("int", "libraries sent to it"),
        "transfer_port": ("int", "port where other workers fetch files"),
        "transfer_host": ("text", "host name for that port, when the worker gave one"),
        "protocol": ("int", "version of the worker protocol"),
        "lease_end": ("time", "when the worker will stop by its option --wall-time"),
        "idle_timeout_s": ("float", "idle time after which the worker asked to leave"),
        "factory": ("text", "factory that started the worker"),
        "clock_error_s": ("s", "clock of the worker minus clock of the manager, 0 when it is within the noise, "
                               "already taken out of all times"),
        "checks": ("int", "heartbeat checks of the manager"),
        "slowest_answer_s": ("s", "longest time to answer a check"),
        "connected_line": ("line", "line of the connection"),
        "reason_line": ("line", "line that gives the reason of the leave"),
        "left_line": ("line", "line of the leave"),
    }),
    "tasks": ("One row for each task.  Libraries are in their own table.", {
        "task": ("int", "task id"),
        "kind": ("text", "workflow, or recovery for a task that makes a lost file again"),
        "category": ("text", "category, null when it was never sent"),
        "command": ("text", "first 200 bytes of the command, for a function call the name of the function"),
        "library": ("text", "library that a function call needs"),
        "node": ("int", "node of the graph, vine-graph only"),
        "recovers": ("int", "files.file that a recovery task makes again"),
        "created": ("time", "when it was submitted"),
        "first_dispatched": ("time", "first time it was sent to a worker"),
        "done": ("time", "when the manager had its result"),
        "result": ("text", "success, failed, cancelled, unfinished"),
        "reason": ("text", "how it failed, see reasons"),
        "exit_code": ("int", "exit code or signal number of the last attempt that ended by itself"),
        "attempts": ("int", "times it was sent"),
        "failed_attempts": ("int", "failed attempts"),
        "waited_s": ("s", "time in the queue, all attempts together"),
        "lost_s": ("s", "time spent in failed attempts, from the dispatch until the manager had given each "
                        "of them up"),
        "end_time": ("time", "deadline that the program gave"),
        "wall_time_limit_s": ("float", "longest run time that the program allowed"),
        "max_tries": ("int", "tries allowed, vine-graph only and only after a lost worker"),
        "created_line": ("line", "line of the submission"),
        "done_line": ("line", "line of the end"),
        "reason_line": ("line", "line that gives the reason"),
    }),
    "attempts": ("One row for each time a task was sent to a worker.", {
        "attempt": ("int", "number of the attempt in the run"),
        "task": ("int", "tasks.task"),
        "try": ("int", "1 for the first time this task was sent.  TaskVine itself does not count an attempt that a "
                       "worker gave back"),
        "kind": ("text", "workflow or recovery"),
        "category": ("text", "category of the task"),
        "session": ("int", "sessions.session"),
        "cores": ("float", "cores it held.  A function call holds the cores of its library divided by the slots"),
        "memory_mb": ("float", "memory it was given"),
        "disk_mb": ("float", "disk it was given"),
        "gpus": ("float", "GPUs it was given"),
        "slots": ("int", "slots of the library that a function call takes"),
        "ready": ("time", "when it began to wait"),
        "dispatched": ("time",
                       "when the manager had finished sending it, so the wait before it has the time for sending"),
        "seen_at_worker": ("time",
                           "first report of the worker that names this task as the last one it got, often missing"),
        "exec_start": ("time", "when the worker started it, by the clock of the worker, corrected with "
                               "clock_error_s.  For a function call when the library got it.  Null when the log "
                               "does not say it"),
        "exec_end": ("time", "when it ended, by the same clock.  For a function call when the worker noticed the "
                             "end.  Null when exec_start is"),
        "ran_s": ("s", "how long it ran, as its worker measured it.  exec_end minus exec_start can be up to 10 ms "
                       "less, since the manager rounds its times.  Null when exec_start is"),
        "finished": ("time", "when the manager heard that it ended, null when the worker gave it back"),
        "end": ("time", "when the manager had the result or gave it up, null when the run ended first"),
        "result": ("text", "success when the result code and the exit code are 0 and the manager took the result, "
                           "failed when it ended in another way, cancelled when the program took it back, which no "
                           "line of the log says, unfinished"),
        "reason": ("text", "how it failed, see reasons"),
        "detail": ("text", "more about the reason, for example how the worker left or which limit was passed"),
        "result_code": ("int", "TaskVine result code"),
        "exit_code": ("int", "exit code of the command, or the number of the signal that ended it.  A forked "
                             "function call has 256 times its exit code here.  Null for an attempt that the worker "
                             "gave back"),
        "stdout_bytes": ("int", "size of the standard output"),
        "sandbox_mb": ("int", "last size of the sandbox that was measured while it ran"),
        "dispatched_line": ("line", "line of the dispatch"),
        "finished_line": ("line", "line where the task goes from RUNNING to WAITING_RETRIEVAL"),
        "end_line": ("line", "line of the end"),
        "reason_line": ("line", "line that gives the reason"),
    }),
    "waits": ("One row for each time a task waited in the queue.  The parts empty_s, full_s and free_s add up to "
              "seconds.", {
        "task": ("int", "tasks.task"),
        "try": ("int", "attempt that ended the wait, one more than the attempts before"),
        "kind": ("text", "workflow or recovery"),
        "start": ("time", "when it became ready"),
        "end": ("time", "when it was sent, given up, or the run ended"),
        "ended": ("text", "sent, given up, run ended"),
        "seconds": ("s", "length"),
        "empty_s": ("s", "no worker was connected"),
        "full_s": ("s", "all cores of the connected workers were in use"),
        "free_s": ("s", "at least one connected worker had a free core"),
        "state": ("text", "the longest of these three, as no worker, all in use, some free, and no wait for 0 s"),
    }),
    "libraries": ("One row for each library instance sent to a worker.", {
        "library": ("int", "task id of the instance"),
        "name": ("text", "name of the library"),
        "session": ("int", "sessions.session"),
        "cores": ("float", "cores it holds"),
        "slots": ("int", "function calls it runs at the same time"),
        "mode": ("text", "direct, or fork for one process each call"),
        "sent": ("time", "when it was sent"),
        "started": ("time", "when its process started at the worker, null when it never did.  The log does not say "
                            "when a library was ready for calls"),
        "ended": ("time", "when it was gone, null when it was up at the end of the log"),
        "end_reason": ("text", "failed, given back when the worker gave it back before it started, worker left, "
                               "ended when the worker reported its end, stopped when the manager sent kill and no "
                               "report came"),
        "calls": ("int", "function calls sent to this session while it was up.  Instances of the same library on a "
                         "session share them"),
        "sent_line": ("line", "line of the dispatch"),
        "started_line": ("line", "line of the start"),
        "ended_line": ("line", "line of the end"),
    }),
    "files": ("One row for each file by its name in the caches of the workers.", {
        "file": ("int", "number of the file"),
        "name": ("text", "name in the cache"),
        "path": ("text", "path or name at the manager, when the log has it"),
        "kind": ("text", "file, url, temp, buffer, mini task"),
        "cache_level": ("int", "0 kept for a task, 1 for the workflow, 2 for the worker, 3 forever"),
        "bytes": ("int", "size"),
        "producer": ("int", "first task that made it"),
        "readers": ("int", "tasks that read it"),
        "first_copy": ("time", "when its first copy was at a worker"),
        "last_gone": ("time", "when its last copy was gone, null when a copy was left at the end"),
        "kept_s": ("s", "time with at least one copy, null when it never had one"),
        "deleted": ("time", "when the program deleted it at the manager"),
        "copies": ("int", "copies made in the whole run"),
        "most_copies": ("int", "most copies at the same time"),
        "times_lost": ("int", "times all copies were gone after workers left, before the last attempt had ended"),
    }),
    "replicas": ("One row for each copy of a file at a worker.", {
        "file": ("int", "files.file"),
        "session": ("int", "sessions.session"),
        "start": ("time", "when the copy was there"),
        "end": ("time", "when it was gone, null when it was there at the end of the log"),
        "bytes": ("int", "size"),
        "source": ("text", "manager, worker, url, task for an output, mini task, already there when a worker had it "
                           "in its cache as it connected"),
        "transfer": ("int", "transfers.transfer that brought it"),
        "end_reason": ("text", "deleted, worker left, replaced, worker lost its state"),
        "start_line": ("line", "line of the start"),
        "end_line": ("line", "line of the end"),
    }),
    "transfers": ("One row for each transfer that the manager did or asked for.", {
        "transfer": ("int", "number of the transfer"),
        "file": ("int", "files.file, null for standard output"),
        "route": ("text", "manager to worker, worker to worker, url to worker, worker to manager"),
        "purpose": ("text", "needed by a task, extra copy that the manager asked for without a task, result, "
                            "stdout, checkpoint"),
        "source_session": ("int", "sessions.session that sends, null for the manager and a url"),
        "dest_session": ("int", "sessions.session that receives, null for the manager"),
        "same_machine": ("bool", "both ends have the same ip, worker to worker only"),
        "bytes": ("int", "size"),
        "requested": ("time", "when the manager began or asked for it"),
        "started": ("time", "when the worker started the fetch, or the manager the sending, null when not known"),
        "ended": ("time", "when the manager read the answer, or had the last byte in its socket, null when the log "
                          "does not say it"),
        "seconds": ("s", "from started to the end of the transfer, with the time to connect, null when not known"),
        "result": ("text", "ok, failed, not there when the worker did not have the file, worker left, given up when "
                           "the vault of vine-graph wrote that it gives the copy up, end not in the log for an "
                           "empty file or one that no task waited for, unfinished when the log ended first"),
        "error": ("text", "error text of a failed transfer"),
        "task": ("int", "task whose standard output it is"),
        "line": ("line", "line of the request"),
        "end_line": ("line", "line of the end"),
    }),
    "task_files": ("One row for each file of each attempt.", {
        "attempt": ("int", "attempts.attempt"),
        "task": ("int", "tasks.task"),
        "file": ("int", "files.file"),
        "name": ("text", "name in the sandbox"),
        "direction": ("text", "input or output"),
        "source": ("text", "for an input, cached when it was at the worker or on its way for another task, or the "
                           "route of the transfer made for this attempt"),
    }),
    "core_ledger": ("Every core of every session at every moment, each in one state.  Core seconds are (end - "
                    "start) * cores.  The rows are in the order of session, start, state and attempt.", {
        "session": ("int", "sessions.session"),
        "start": ("time", "start of the row"),
        "end": ("time", "end of the row"),
        "cores": ("float", "cores in this state"),
        "state": ("text", "sent and not started, running, retrieving for waiting retrieval, "
                          "idle.  A lost attempt counts as running"),
        "attempt": ("int", "attempts.attempt, null when idle"),
        "kind": ("text", "workflow or recovery, null when idle"),
        "result": ("text", "result of the attempt, null when idle"),
        "queued_core_s": ("float", "idle only, core seconds for which a task was waiting in the queue at that time"),
        "library_cores": ("float", "idle only, how many of the cores sit in a started library"),
    }),
    "cluster": ("State of the whole cluster.  A row holds until the next row.", {
        "time": ("time", "start of the row"),
        "sessions": ("int", "connected workers"),
        "cores": ("float", "connected cores"),
        "busy_cores": ("float", "cores held by attempts"),
        "running": ("int", "attempts sent and not finished"),
        "retrieving": ("int", "attempts finished and not retrieved"),
        "waiting": ("int", "tasks in the queue"),
        "fill_s": ("s", "sum over time up to this row of min(1, cores that the waiting tasks need / free cores), used "
                        "to split idle core time.  A task needs the most cores that one of its attempts was given.  A "
                        "task that was never sent counts with one core, as the log does not state its request"),
    }),
    "heartbeats": ("One row for each heartbeat check of the manager.", {
        "session": ("int", "sessions.session"),
        "asked": ("time", "when the manager asked"),
        "answered": ("time", "next sign of life, null when none came"),
    }),
    "source_skips": ("Times the manager did not use a machine as source, when a transfer from it or to it had "
                     "failed shortly before.", {
        "minute": ("time", "start of the minute"),
        "host": ("text", "machine"),
        "times": ("int", "messages in this minute"),
    }),
    "rounds": ("Reports about the main loop of the manager or a worker, vine-graph only.", {
        "time": ("time", "end of the reported period"),
        "session": ("int", "sessions.session, null for the manager"),
        "seconds": ("float", "length of the period"),
        "rounds": ("int", "rounds of the loop in the period"),
        "longest_s": ("s", "longest round"),
        "step": ("text", "slowest step of the longest round"),
        "step_s": ("s", "time of that step"),
    }),
    "notices": ("Warnings, settings, notes of the program, and lines that no rule knows.", {
        "time": ("time", "time of the line"),
        "line": ("line", "line of the log"),
        "kind": ("text", "kind of the message, or unknown"),
        "session": ("int", "sessions.session, when it names one"),
        "task": ("int", "tasks.task, when it names one"),
        "text": ("text", "the line without its time stamp"),
        "count": ("int", "lines of this kind in the log.  Of the known kinds the table keeps the first ten lines of "
                         "each shape among the first 2,000, and of the unknown ones the first 2,000"),
    }),
    "checks": ("Checks that run on every parse.", {
        "name": ("text", "what is checked"),
        "ok": ("bool", "it holds"),
        "found": ("text", "what was found"),
        "tables": ("text", "tables that cannot be trusted when it does not hold, joined with commas"),
    }),
    "critical_path": ("The critical path of the run, from the last task back to the start.  The "
                      "rows follow each other without a gap from 0 to the end of the run.", {
        "step": ("int", "number of the step"),
        "attempt": ("int", "attempts.attempt, null when no attempt is part of the step"),
        "task": ("int", "tasks.task"),
        "session": ("int", "sessions.session"),
        "what": ("text", "not submitted yet, waiting, sent, running, retrieving, lost for an attempt without "
                         "success, cancelled for a result not retrieved, after the last task, no task ended"),
        "state": ("text", "for a wait, waits.state"),
        "start": ("time", "start of the step"),
        "end": ("time", "end of the step"),
    }),
    "insights": ("Key Findings in the run, failed tasks first and then the largest share.  A share is of the core "
                 "time.  A row that is about no core time has the share of its own kind, and stands behind the others "
                 "when that is less than half.  A row states facts of the log.", {
        "rank": ("int", "1 for what comes first"),
        "rule": ("text", "name of the rule"),
        "title": ("text", "a fact in a few words"),
        "text": ("text", "one sentence with at most three numbers"),
        "details": ("text", "JSON list of sentences with more facts"),
        "moments": ("text", "JSON of {words: seconds} for each moment after at in the sentence"),
        "cost_core_s": ("float", "core seconds that it touches.  Several rules may count the same core time"),
        "cost_share": ("float", "part of all connected core time.  The shares of several rules overlap and must not "
                                "be added up"),
        "share": ("float",
                  "the share that is shown, the part of its own kind or else cost_share, null when there is neither"),
        "share_of": ("text", "what that share is of, such as core time or transfers between machines"),
        "start": ("time", "start of the time it covers"),
        "end": ("time", "end of the time it covers"),
        "lines": ("lines", "lines of the log that show it"),
        "page": ("text", "page to look at, overview, tasks, workers, or data"),
        "card": ("text", "id of the card on this page that shows more"),
        "view": ("text", "JSON of what has to be chosen on this card, {} for nothing"),
        "table": ("text", "name of the table with the rows that this is about, null when no filter picks them"),
        "where": ("text", "JSON that picks the rows, {column: [values]}, where null stands for a missing value and "
                          "{} for all rows"),
        "rows": ("int", "how many rows of the table this picks"),
        "hosts": ("text", "JSON list of the machines that the text names"),
    }),
    "outlook": ("One row with the run in short.", {
        "headline": ("text", "how all tasks ended, and the title of the finding that comes first"),
        "below": ("text", "JSON of {rule: sentence} for each rule that counted something and stayed below its limit, "
                          "with the number and the limit"),
    }),
}
# fmt: on

# Reasons of failed attempts and tasks, and what they mean
REASONS = {
    "worker lost": "its worker had disconnected before the task ended",
    "worker lost its state": "the program made the manager forget what its worker had, and the worker stayed connected",
    "forsaken": "the worker gave the task back without a result",
    "send failed": "the manager could not send the task to the worker",
    "output not fetched": "it finished, but its worker had disconnected before the manager had the result",
    "exit code": "the command ended with a status other than 0, which is an exit code or a signal number",
    "signal": "the command was killed by a signal",
    "input missing": "an input could not be read, fetched, made or sent",
    "input lost": "a temporary input was lost and cannot be made again",
    "output missing": "the worker could not read an output file, or never reported it",
    "stdout missing": "the standard output was cut at the limit of the manager",
    "resource limit": "it used more than its limit",
    "sandbox full": "its sandbox used more disk than allowed",
    "end time": "it passed its deadline",
    "wall time": "it ran longer than allowed",
    "monitor error": "the resource monitor failed",
    "output transfer": "the manager could not store an output",
    "fixed location": "no connected worker had the input that must already be there",
    "library missing": "no library can take the function call",
    "library exit": "the library ended",
    "retries used up": "the number of its retries was used up",
    "too slow": "the manager ended it for its run time",
    "unknown": "the log does not say it",
}


# What does not come from the debug log.  It is read from the file beside it each time and is not among the results
BESIDE = {
    "performance": (
        "One row for each row of the performance log that TaskVine writes beside the debug log, empty when "
        "there is none of this manager.  The lengths are all that there was since "
        "the start, and each is raised only when what it counts has ended.",
        {
            "time": ("time", "when the row was written"),
            "application": ("s", "outside of vine_wait, where the program of the user runs"),
            "choosing": (
                "s",
                "looking for a worker for a task, which is a part of sending, null for a TaskVine from before "
                "May 2023, which does not count it",
            ),
            "sending": ("s", "sending tasks and their files"),
            "receiving": ("s", "taking results of tasks and their files"),
            "status": ("s", "reading and answering what workers say"),
            "internal": ("s", "own work of the manager"),
            "polling": ("s", "looking for news of the workers, together with waiting for it"),
            "capacity_last": ("float", "how many tasks the manager can keep running, from the last task that ended"),
            "capacity_weighted": (
                "float",
                "the same, where the last task counts for 5 percent and the value before it for the rest",
            ),
            "capacity_recent": ("float", "the same from the recent tasks together, and never less than 10"),
        },
    ),
}


def empty(table):
    """The table without a row."""
    return pl.DataFrame(schema={name: DTYPES[kind] for name, (kind, _) in columns_of(table).items()})


def columns_of(table):
    return (TABLES.get(table) or BESIDE[table])[1]


def finish(table, frame, second=1e6):
    """The frame with the columns of the schema, in order.

    Times and lengths come in with this many units in a second.
    """
    columns = columns_of(table)
    extra = set(frame.columns) - set(columns)
    missing = set(columns) - set(frame.columns)
    if extra or missing:
        raise ValueError(
            f"{table} has columns {sorted(extra)} that the schema does not know and lacks {sorted(missing)}"
        )
    return frame.select(
        (pl.col(name) / second if kind in ("time", "s") else pl.col(name)).cast(DTYPES[kind]).alias(name)
        for name, (kind, _) in columns.items()
    )
