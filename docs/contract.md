# The data contract

The pages, the paper figures, and the terminal are built from this file alone.  It is written by
`scripts/write_contract.py` out of the code.  Do not edit it by hand.

Everything comes from the `debug` log, with `debug.old` in front of it when the log was rotated.  The one exception is the
table `performance`, which comes from the file `performance` beside it.

## Open a log

```python
from taskvine_report.store import LogError, find_logs, open_log

parsed = open_log(path)             # a run directory, its vine-logs, or the debug file
facts = parsed.runs[0]              # one entry for each manager that wrote into this log, in the order of the log
facts["tasks"]                      # a polars frame, read from its Parquet file when it is asked for the first time
parsed.lines(120, 125)              # lines of the log as they stand there, a list of texts
```

| What | Meaning |
|---|---|
| `open_log(path, again=False)` | Returns a `Parsed`. Parses the log when there is no result for its content and this parser, or when `again` is set. Raises `LogError` with a text for the user when there is no log, when it has no line of a manager, when the results cannot be written, or when the parser broke. A failure that comes from the log or the parser is kept and told again without a new parse until one of them changes. |
| `find_logs(path)` | All logs at or below a path, as a list of paths for `open_log`. A file `debug` outside of `vine-logs` counts when it has the lines of a log. Links to folders are not followed. |
| `Parsed.runs` | A list of `Tables`, a dict from the name of a table to its frame. |
| `Parsed.meta` | `parser`, `content` (hash of the log), `files` (name, bytes, and time of change in ns of each file), `parsed_at` (seconds since 1970), `seconds` (time of the parse), and `runs`, which has for each run `start_epoch`, `utc_offset_s`, `duration_s`, `complete`, `version`, `tasks`, `succeeded`, `attempts`, `failed_attempts`, `workers`, `checks_ok`, `headline`. The numbers of tasks and attempts are without recovery. |
| `Parsed.files` | The files of the log, empty when the log is gone. The tables can still be read then. |
| `Parsed.folder` | The folder of the result. Its name changes when the log or the parser changes. |
| `Parsed.version` | Changes when the folder or the performance log changes, which is read each time and not kept in the results. |
| `Parsed.lines(first, last)` | Raises `LogError` when the log is gone or has changed since it was parsed. |

The results are in `RUN/.vine-report/KEY/`, beside `vine-logs` and never in it. `meta.json` and `lines.json` stand in
`KEY`, and `KEY/0/` has one Parquet file for each table of the first run. A result gets its name when it is complete.
Only the newest one is kept, so a reader that finds its folder gone calls `open_log` again. `failed.json` beside the
folders has the `error` of the last parse that did not work.

## Time, units, and missing values

* Time 0 is the start of the manager, `run.start_epoch`. A moment is a number of seconds since then. The local time of
  the log is `start_epoch + utc_offset_s + t`.
* Bytes are bytes. Memory and disk of workers and tasks are in MB, as TaskVine writes them.
* A null means that the log does not say it. It never stands for 0.
* A line is a number that `Parsed.lines` takes.
* Core seconds are the length of a row times its cores.


## Tables

| Table | What a row is |
|---|---|
| [`run`](#run) | One row that describes the run. |
| [`workers`](#workers) | One row for each worker process. A worker that connects again keeps its row. |
| [`sessions`](#sessions) | One row for each connection of a worker. |
| [`tasks`](#tasks) | One row for each task. Libraries are in their own table. |
| [`attempts`](#attempts) | One row for each time a task was sent to a worker. |
| [`waits`](#waits) | One row for each time a task waited in the queue. The parts empty_s, full_s and free_s add up to seconds. |
| [`libraries`](#libraries) | One row for each library instance sent to a worker. |
| [`files`](#files) | One row for each file by its name in the caches of the workers. |
| [`replicas`](#replicas) | One row for each copy of a file at a worker. |
| [`transfers`](#transfers) | One row for each transfer that the manager did or asked for. |
| [`task_files`](#task_files) | One row for each file of each attempt. |
| [`core_ledger`](#core_ledger) | Every core of every session at every moment, each in one state. Core seconds are (end - start) * cores. The rows are in the order of session, start, state and attempt. |
| [`cluster`](#cluster) | State of the whole cluster. A row holds until the next row. |
| [`heartbeats`](#heartbeats) | One row for each heartbeat check of the manager. |
| [`source_skips`](#source_skips) | Times the manager did not use a machine as source, when a transfer from it or to it had failed shortly before. |
| [`rounds`](#rounds) | Reports about the main loop of the manager or a worker, vine-graph only. |
| [`notices`](#notices) | Warnings, settings, notes of the program, and lines that no rule knows. |
| [`checks`](#checks) | Checks that run on every parse. |
| [`critical_path`](#critical_path) | The chain of steps before the end of the run, from the last task back to the start. The rows follow each other without a gap from 0 to the end of the run. |
| [`insights`](#insights) | What stands out in the run, failed tasks first and then the largest share. A share is of the core time. A row that is about no core time has the share of its own kind, and stands behind the others when that is less than half. A row states facts of the log. |
| [`outlook`](#outlook) | One row with the run in short. |
| [`performance`](#performance) | One row for each row of the performance log that TaskVine writes beside the debug log, empty when there is none of this manager. The lengths are all that there was since the start, and each is raised only when what it counts has ended. |

The type `time` is a moment and `s` is a length of time, both stored as float.

### run

One row that describes the run.

| Column | Type | Unit | Meaning |
|---|---|---|---|
| `pid` | int |  | process that wrote the lines of this run |
| `start_epoch` | float |  | when the manager started, seconds since 1970 in UTC |
| `utc_offset_s` | float |  | local time of the log minus UTC at the start, null when the log gives no hint, then local time counts as UTC |
| `timezone` | text |  | name of the time zone, newer TaskVine only |
| `duration_s` | s | s | from the start of the manager to its last line |
| `complete` | bool |  | the log has the end of the manager |
| `start_seen` | bool |  | the log has the start of the manager, otherwise time 0 is the first line |
| `version` | text |  | TaskVine version of the manager, or of the first worker when an old manager does not say it |
| `build` | text |  | who built TaskVine and how |
| `system` | text |  | system of the manager machine |
| `port` | int |  | port of the manager |
| `first_line` | line | line | first line of this run |
| `last_line` | line | line | last line of this run |
| `clock_jumps` | int |  | times the local clock of the log jumped, for example at a change to daylight saving time |
| `lines` | int |  | lines of the whole log |
| `unknown_lines` | int |  | lines that match no known message |
| `cut_lines` | int |  | lines cut off at the beginning or end of the log |
| `message_kinds` | int |  | kinds of messages found in the log |
| `fields_found` | int |  | fields of the messages found in the log |
| `fields_used` | int |  | of these, fields that feed a table |
| `fields_repeated` | int |  | of these, fields that only repeat another field |

### workers

One row for each worker process. A worker that connects again keeps its row.

| Column | Type | Unit | Meaning |
|---|---|---|---|
| `worker` | int |  | number of the worker |
| `name` | text |  | id that the worker gave itself, null when it gave none |
| `host` | text |  | machine, its ip when the log has lost the line with the name |
| `os` | text |  | operating system |
| `arch` | text |  | processor type |
| `version` | text |  | TaskVine version of the worker |
| `sessions` | int |  | connections |
| `attempts` | int |  | attempts sent to it |
| `cores` | float |  | most cores it reported |
| `first_connected` | time | s since the start | first connection |
| `last_seen` | time | s since the start | end of the last connection |

### sessions

One row for each connection of a worker.

| Column | Type | Unit | Meaning |
|---|---|---|---|
| `session` | int |  | number of the connection |
| `worker` | int |  | workers.worker |
| `host` | text |  | machine, its ip when the log has lost the line with the name |
| `address` | text |  | ip and port of the connection |
| `connected` | time | s since the start | start of the connection |
| `left` | time | s since the start | when the manager took it out of use, null when it was still open at the end of the log |
| `end` | time | s since the start | left, or the end of the run |
| `kicked_as` | text |  | source or destination, the side of the failed transfers after which the manager closed the connection, null when this was not the reason |
| `left_reason` | text |  | lost when the connection ended and the log gives no reason, idle exit when the worker asked to leave after a time without tasks and the manager agreed, released when the manager told the worker to disconnect, turned away when more workers were connected than max-workers allows, kicked when it closed the connection after repeated failed transfers, send failed when the manager wrote that it could not send a task and then marked the worker for removal, no heartbeat, too slow, keeps failing, evicted, vacated, disk error, disk full, memory full, wall time, rejected, bad message, unknown when the log does not say it, null when it was still open |
| `cores` | float |  | most cores it reported |
| `memory_mb` | float |  | most memory it reported |
| `disk_mb` | float |  | most disk it reported |
| `gpus` | float |  | most GPUs it reported |
| `features` | text |  | features of the worker, joined with commas |
| `attempts` | int |  | attempts sent to it, with recovery |
| `libraries` | int |  | libraries sent to it |
| `transfer_port` | int |  | port where other workers fetch files |
| `transfer_host` | text |  | host name for that port, when the worker gave one |
| `protocol` | int |  | version of the worker protocol |
| `lease_end` | time | s since the start | when the worker will stop by its option --wall-time |
| `idle_timeout_s` | float |  | idle time after which the worker asked to leave |
| `factory` | text |  | factory that started the worker |
| `clock_error_s` | s | s | clock of the worker minus clock of the manager, 0 when it is within the noise, already taken out of all times |
| `checks` | int |  | heartbeat checks of the manager |
| `slowest_answer_s` | s | s | longest time to answer a check |
| `connected_line` | line | line | line of the connection |
| `reason_line` | line | line | line that gives the reason of the leave |
| `left_line` | line | line | line of the leave |

### tasks

One row for each task. Libraries are in their own table.

| Column | Type | Unit | Meaning |
|---|---|---|---|
| `task` | int |  | task id |
| `kind` | text |  | workflow, or recovery for a task that makes a lost file again |
| `category` | text |  | category, null when it was never sent |
| `command` | text |  | first 200 bytes of the command, for a function call the name of the function |
| `library` | text |  | library that a function call needs |
| `node` | int |  | node of the graph, vine-graph only |
| `recovers` | int |  | files.file that a recovery task makes again |
| `created` | time | s since the start | when it was submitted |
| `first_dispatched` | time | s since the start | first time it was sent to a worker |
| `done` | time | s since the start | when the manager had its result |
| `result` | text |  | success, failed, cancelled, unfinished |
| `reason` | text |  | how it failed, see reasons |
| `exit_code` | int |  | exit code or signal number of the last attempt that ended by itself |
| `attempts` | int |  | times it was sent |
| `failed_attempts` | int |  | attempts without success |
| `waited_s` | s | s | time in the queue, all attempts together |
| `lost_s` | s | s | time spent in attempts without success, from the dispatch until the manager had given each of them up |
| `end_time` | time | s since the start | deadline that the program gave |
| `wall_time_limit_s` | float |  | longest run time that the program allowed |
| `max_tries` | int |  | tries allowed, vine-graph only and only after a lost worker |
| `created_line` | line | line | line of the submission |
| `done_line` | line | line | line of the end |
| `reason_line` | line | line | line that gives the reason |

### attempts

One row for each time a task was sent to a worker.

| Column | Type | Unit | Meaning |
|---|---|---|---|
| `attempt` | int |  | number of the attempt in the run |
| `task` | int |  | tasks.task |
| `try` | int |  | 1 for the first time this task was sent. TaskVine itself does not count an attempt that a worker gave back |
| `kind` | text |  | workflow or recovery |
| `category` | text |  | category of the task |
| `session` | int |  | sessions.session |
| `cores` | float |  | cores it held. A function call holds the cores of its library divided by the slots |
| `memory_mb` | float |  | memory it was given |
| `disk_mb` | float |  | disk it was given |
| `gpus` | float |  | GPUs it was given |
| `slots` | int |  | slots of the library that a function call takes |
| `ready` | time | s since the start | when it began to wait |
| `dispatched` | time | s since the start | when the manager had finished sending it, so the wait before it has the time for sending |
| `seen_at_worker` | time | s since the start | first report of the worker that names this task as the last one it got, often missing |
| `exec_start` | time | s since the start | when the worker started it, by the clock of the worker, corrected with clock_error_s. For a function call when the library got it. Null when the log does not say it |
| `exec_end` | time | s since the start | when it ended, by the same clock. For a function call when the worker noticed the end. Null when exec_start is |
| `ran_s` | s | s | how long it ran, as its worker measured it. exec_end minus exec_start can be up to 10 ms less, since the manager rounds its times. Null when exec_start is |
| `finished` | time | s since the start | when the manager heard that it ended, null when the worker gave it back |
| `end` | time | s since the start | when the manager had the result or gave it up, null when the run ended first |
| `result` | text |  | success when the result code and the exit code are 0 and the manager took the result, failed when it ended in another way, cancelled when the program took it back, which no line of the log says, unfinished |
| `reason` | text |  | how it failed, see reasons |
| `detail` | text |  | more about the reason, for example how the worker left or which limit was passed |
| `result_code` | int |  | TaskVine result code |
| `exit_code` | int |  | exit code of the command, or the number of the signal that ended it. A forked function call has 256 times its exit code here. Null for an attempt that the worker gave back |
| `stdout_bytes` | int |  | size of the standard output |
| `sandbox_mb` | int |  | last size of the sandbox that was measured while it ran |
| `dispatched_line` | line | line | line of the dispatch |
| `finished_line` | line | line | line where the task goes from RUNNING to WAITING_RETRIEVAL |
| `end_line` | line | line | line of the end |
| `reason_line` | line | line | line that gives the reason |

### waits

One row for each time a task waited in the queue. The parts empty_s, full_s and free_s add up to seconds.

| Column | Type | Unit | Meaning |
|---|---|---|---|
| `task` | int |  | tasks.task |
| `try` | int |  | attempt that ended the wait, one more than the attempts before |
| `kind` | text |  | workflow or recovery |
| `start` | time | s since the start | when it became ready |
| `end` | time | s since the start | when it was sent, given up, or the run ended |
| `ended` | text |  | sent, given up, run ended |
| `seconds` | s | s | length |
| `empty_s` | s | s | no worker was connected |
| `full_s` | s | s | all cores of the connected workers were in use |
| `free_s` | s | s | at least one connected worker had a free core |
| `state` | text |  | the longest of these three, as no worker, all in use, some free, and no wait for 0 s |

### libraries

One row for each library instance sent to a worker.

| Column | Type | Unit | Meaning |
|---|---|---|---|
| `library` | int |  | task id of the instance |
| `name` | text |  | name of the library |
| `session` | int |  | sessions.session |
| `cores` | float |  | cores it holds |
| `slots` | int |  | function calls it runs at the same time |
| `mode` | text |  | direct, or fork for one process each call |
| `sent` | time | s since the start | when it was sent |
| `started` | time | s since the start | when its process started at the worker, null when it never did. The log does not say when a library was ready for calls |
| `ended` | time | s since the start | when it was gone, null when it was up at the end of the log |
| `end_reason` | text |  | failed, given back when the worker gave it back before it started, worker left, ended when the worker reported its end, stopped when the manager sent kill and no report came |
| `calls` | int |  | function calls sent to this session while it was up. Instances of the same library on a session share them |
| `sent_line` | line | line | line of the dispatch |
| `started_line` | line | line | line of the start |
| `ended_line` | line | line | line of the end |

### files

One row for each file by its name in the caches of the workers.

| Column | Type | Unit | Meaning |
|---|---|---|---|
| `file` | int |  | number of the file |
| `name` | text |  | name in the cache |
| `path` | text |  | path or name at the manager, when the log has it |
| `kind` | text |  | file, url, temp, buffer, mini task |
| `cache_level` | int |  | 0 kept for a task, 1 for the workflow, 2 for the worker, 3 forever |
| `bytes` | int |  | size |
| `producer` | int |  | first task that made it |
| `readers` | int |  | tasks that read it |
| `first_copy` | time | s since the start | when its first copy was at a worker |
| `last_gone` | time | s since the start | when its last copy was gone, null when a copy was left at the end |
| `kept_s` | s | s | time with at least one copy, null when it never had one |
| `deleted` | time | s since the start | when the program deleted it at the manager |
| `copies` | int |  | copies made in the whole run |
| `most_copies` | int |  | most copies at the same time |
| `times_lost` | int |  | times all copies were gone after workers left, before the last attempt had ended |

### replicas

One row for each copy of a file at a worker.

| Column | Type | Unit | Meaning |
|---|---|---|---|
| `file` | int |  | files.file |
| `session` | int |  | sessions.session |
| `start` | time | s since the start | when the copy was there |
| `end` | time | s since the start | when it was gone, null when it was there at the end of the log |
| `bytes` | int |  | size |
| `source` | text |  | manager, worker, url, task for an output, mini task, already there when a worker had it in its cache as it connected |
| `transfer` | int |  | transfers.transfer that brought it |
| `end_reason` | text |  | deleted, worker left, replaced, worker lost its state |
| `start_line` | line | line | line of the start |
| `end_line` | line | line | line of the end |

### transfers

One row for each transfer that the manager did or asked for.

| Column | Type | Unit | Meaning |
|---|---|---|---|
| `transfer` | int |  | number of the transfer |
| `file` | int |  | files.file, null for standard output |
| `route` | text |  | manager to worker, worker to worker, url to worker, worker to manager |
| `purpose` | text |  | needed by a task, extra copy that the manager asked for without a task, result, stdout, checkpoint |
| `source_session` | int |  | sessions.session that sends, null for the manager and a url |
| `dest_session` | int |  | sessions.session that receives, null for the manager |
| `same_machine` | bool |  | both ends have the same ip, worker to worker only |
| `bytes` | int |  | size |
| `requested` | time | s since the start | when the manager began or asked for it |
| `started` | time | s since the start | when the worker started the fetch, or the manager the sending, null when not known |
| `ended` | time | s since the start | when the manager read the answer, or had the last byte in its socket, null when the log does not say it |
| `seconds` | s | s | from started to the end of the transfer, with the time to connect, null when not known |
| `result` | text |  | ok, failed, not there when the worker did not have the file, worker left, given up when the vault of vine-graph wrote that it gives the copy up, end not in the log for an empty file or one that no task waited for, unfinished when the log ended first |
| `error` | text |  | error text of a failed transfer |
| `task` | int |  | task whose standard output it is |
| `line` | line | line | line of the request |
| `end_line` | line | line | line of the end |

### task_files

One row for each file of each attempt.

| Column | Type | Unit | Meaning |
|---|---|---|---|
| `attempt` | int |  | attempts.attempt |
| `task` | int |  | tasks.task |
| `file` | int |  | files.file |
| `name` | text |  | name in the sandbox |
| `direction` | text |  | input or output |
| `source` | text |  | for an input, cached when it was at the worker or on its way for another task, or the route of the transfer made for this attempt |

### core_ledger

Every core of every session at every moment, each in one state. Core seconds are (end - start) * cores. The rows are in the order of session, start, state and attempt.

| Column | Type | Unit | Meaning |
|---|---|---|---|
| `session` | int |  | sessions.session |
| `start` | time | s since the start | start of the row |
| `end` | time | s since the start | end of the row |
| `cores` | float |  | cores in this state |
| `state` | text |  | sent and not started, running, retrieving for finished and waiting for the manager, idle. A lost attempt counts as running |
| `attempt` | int |  | attempts.attempt, null when idle |
| `kind` | text |  | workflow or recovery, null when idle |
| `result` | text |  | result of the attempt, null when idle |
| `queued_core_s` | float |  | idle only, core seconds for which a task was waiting in the queue at that time |
| `library_cores` | float |  | idle only, how many of the cores sit in a started library |

### cluster

State of the whole cluster. A row holds until the next row.

| Column | Type | Unit | Meaning |
|---|---|---|---|
| `time` | time | s since the start | start of the row |
| `sessions` | int |  | connected workers |
| `cores` | float |  | connected cores |
| `busy_cores` | float |  | cores held by attempts |
| `running` | int |  | attempts sent and not finished |
| `retrieving` | int |  | attempts finished and not retrieved |
| `waiting` | int |  | tasks in the queue |
| `fill_s` | s | s | sum over time up to this row of min(1, cores that the waiting tasks need / free cores), used to split idle core time. A task needs the most cores that one of its attempts was given. A task that was never sent counts with one core, as the log does not state its request |

### heartbeats

One row for each heartbeat check of the manager.

| Column | Type | Unit | Meaning |
|---|---|---|---|
| `session` | int |  | sessions.session |
| `asked` | time | s since the start | when the manager asked |
| `answered` | time | s since the start | next sign of life, null when none came |

### source_skips

Times the manager did not use a machine as source, when a transfer from it or to it had failed shortly before.

| Column | Type | Unit | Meaning |
|---|---|---|---|
| `minute` | time | s since the start | start of the minute |
| `host` | text |  | machine |
| `times` | int |  | messages in this minute |

### rounds

Reports about the main loop of the manager or a worker, vine-graph only.

| Column | Type | Unit | Meaning |
|---|---|---|---|
| `time` | time | s since the start | end of the reported period |
| `session` | int |  | sessions.session, null for the manager |
| `seconds` | float |  | length of the period |
| `rounds` | int |  | rounds of the loop in the period |
| `longest_s` | s | s | longest round |
| `step` | text |  | slowest step of the longest round |
| `step_s` | s | s | time of that step |

### notices

Warnings, settings, notes of the program, and lines that no rule knows.

| Column | Type | Unit | Meaning |
|---|---|---|---|
| `time` | time | s since the start | time of the line |
| `line` | line | line | line of the log |
| `kind` | text |  | kind of the message, or unknown |
| `session` | int |  | sessions.session, when it names one |
| `task` | int |  | tasks.task, when it names one |
| `text` | text |  | the line without its time stamp |
| `count` | int |  | lines of this kind in the log. Of the known kinds the table keeps the first ten lines of each shape among the first 2,000, and of the unknown ones the first 2,000 |

### checks

Checks that run on every parse.

| Column | Type | Unit | Meaning |
|---|---|---|---|
| `name` | text |  | what is checked |
| `ok` | bool |  | it holds |
| `found` | text |  | what was found |
| `tables` | text |  | tables that cannot be trusted when it does not hold, joined with commas |

### critical_path

The chain of steps before the end of the run, from the last task back to the start. The rows follow each other without a gap from 0 to the end of the run.

| Column | Type | Unit | Meaning |
|---|---|---|---|
| `step` | int |  | number of the step |
| `attempt` | int |  | attempts.attempt, null when no attempt is part of the step |
| `task` | int |  | tasks.task |
| `session` | int |  | sessions.session |
| `what` | text |  | not submitted yet, waiting, sent, running, retrieving, lost for an attempt without success, cancelled for one with no result taken, after the last task, no task ended |
| `state` | text |  | for a wait, waits.state |
| `start` | time | s since the start | start of the step |
| `end` | time | s since the start | end of the step |

### insights

What stands out in the run, failed tasks first and then the largest share. A share is of the core time. A row that is about no core time has the share of its own kind, and stands behind the others when that is less than half. A row states facts of the log.

| Column | Type | Unit | Meaning |
|---|---|---|---|
| `rank` | int |  | 1 for what comes first |
| `rule` | text |  | name of the rule |
| `title` | text |  | a fact in a few words |
| `text` | text |  | one sentence with at most three numbers |
| `details` | text |  | JSON list of sentences with more facts |
| `moments` | text |  | JSON of {words: seconds} for each moment after at in the sentence |
| `cost_core_s` | float |  | core seconds that it touches. Several rules may count the same core time |
| `cost_share` | float |  | part of all connected core time. The shares of several rules overlap and must not be added up |
| `share` | float |  | the share that is shown, the part of its own kind or else cost_share, null when there is neither |
| `share_of` | text |  | what that share is of, such as core time or transfers between machines |
| `start` | time | s since the start | start of the time it covers |
| `end` | time | s since the start | end of the time it covers |
| `lines` | lines | list of lines | lines of the log that show it |
| `page` | text |  | page to look at, overview, tasks, workers, or data |
| `card` | text |  | id of the card on this page that shows more |
| `view` | text |  | JSON of what has to be chosen on this card, {} for nothing |
| `table` | text |  | name of the table with the rows that this is about, null when no filter picks them |
| `where` | text |  | JSON that picks the rows, {column: [values]}, where null stands for a missing value and {} for all rows |
| `rows` | int |  | how many rows of the table this picks |
| `hosts` | text |  | JSON list of the machines that the text names |

### outlook

One row with the run in short.

| Column | Type | Unit | Meaning |
|---|---|---|---|
| `headline` | text |  | how all tasks ended, and the title of the finding that comes first |
| `below` | text |  | JSON of {rule: sentence} for each rule that counted something and stayed below its limit, with the number and the limit |

### performance

One row for each row of the performance log that TaskVine writes beside the debug log, empty when there is none of this manager. The lengths are all that there was since the start, and each is raised only when what it counts has ended.

| Column | Type | Unit | Meaning |
|---|---|---|---|
| `time` | time | s since the start | when the row was written |
| `application` | s | s | outside of vine_wait, where the program of the user runs |
| `choosing` | s | s | looking for a worker for a task, which is a part of sending, null for a TaskVine from before May 2023, which does not count it |
| `sending` | s | s | sending tasks and their files |
| `receiving` | s | s | taking results of tasks and their files |
| `status` | s | s | reading and answering what workers say |
| `internal` | s | s | own work of the manager |
| `polling` | s | s | looking for news of the workers, together with waiting for it |
| `capacity_last` | float |  | how many tasks the manager can keep running, from the last task that ended |
| `capacity_weighted` | float |  | the same, where the last task counts for 5 percent and the value before it for the rest |
| `capacity_recent` | float |  | the same from the recent tasks together, and never less than 10 |

## Words in the tables

| Where | Values |
|---|---|
| `result` of tasks and attempts | `success`, `failed`, `cancelled`, `unfinished` |
| `kind` of tasks and attempts | `workflow`, `recovery` |
| `transfers.route` | `manager to worker`, `worker to worker`, `url to worker`, `worker to manager` |
| `transfers.purpose` | `needed`, `extra copy`, `result`, `stdout`, `checkpoint` |
| `core_ledger.state` | `sent`, `running`, `retrieving`, `idle` |

Reasons of failed attempts and tasks, in `reason`.

| Reason | Meaning |
|---|---|
| `worker lost` | its worker was gone before the task ended |
| `forsaken` | the worker gave the task back without a result |
| `send failed` | the manager could not send the task to the worker |
| `output not fetched` | it finished, but its worker was gone before the manager had the result |
| `exit code` | the command ended with a status other than 0, which is an exit code or a signal number |
| `signal` | the command was killed by a signal |
| `input missing` | an input could not be read, fetched, made or sent |
| `input lost` | a temporary input was lost and cannot be made again |
| `output missing` | the worker could not read an output file, or never reported it |
| `stdout missing` | the standard output was cut at the limit of the manager |
| `resource limit` | it used more than its limit |
| `sandbox full` | its sandbox used more disk than allowed |
| `end time` | it passed its deadline |
| `wall time` | it ran longer than allowed |
| `monitor error` | the resource monitor failed |
| `output transfer` | the manager could not store an output |
| `fixed location` | no connected worker had the input that must already be there |
| `library missing` | no library can take the function call |
| `library exit` | the library ended |
| `retries used up` | the number of its retries was used up |
| `too slow` | the manager ended it for its run time |
| `unknown` | the log does not say it |

Kinds of notices, in `notices.kind`, together with `unknown` for a line that no rule knows.

`already_there`, `application`, `blocked`, `cache_broken`, `exhausted_final`, `exhausted_retry`, `exposed`, `factory_trimmed`, `fetched_unreadable`, `file_cacheable`, `file_changed`, `file_delete_twice`, `file_missing`, `held_alone`, `invalidated`, `leave_bad_message`, `leave_draining`, `leave_evicted`, `leave_no_hello`, `leave_refused`, `leave_silent`, `leave_slow`, `leave_xfer`, `library_corrupt`, `library_given_up`, `library_removed`, `lost_output`, `manager_disk`, `manager_error`, `node_note`, `not_found`, `origin_failing`, `reason_input_lost`, `reason_no_library`, `reason_too_many_slots`, `rejected`, `rejected_password`, `rejected_ssl`, `run_note`, `setting`, `setting_flag`, `short_run`, `state_lost`, `stdout_cut`, `stdout_short`, `submitted_twice`, `task_send_failed`, `timezone_unknown`, `unblocked`, `unfit`, `unfit_detail`, `unknown_completion`, `url_check_failed`, `vault_note`, `version_mismatch`, `wait_for_workers`, `waits_for_file`, `worker_warning`

Checks, in `checks.name`. When one does not hold, the tables that it names cannot be trusted.

| Check | Tables |
|---|---|
| core time adds up | core_ledger, cluster |
| no core is used twice | core_ledger |
| the manager counts the same workers | sessions, core_ledger, cluster |
| every attempt has one end | attempts, tasks |
| times of an attempt are in order | attempts |
| every attempt has a worker | attempts, core_ledger |
| tasks and attempts agree | tasks, attempts |
| nothing is negative | cluster |
| copies end after they start | replicas, files |
| waits add up | waits |
| every line is known | none, it only says that something was not read |
| the tables have every important line | tasks, attempts, sessions, transfers, replicas |
| every message has its end | tasks, attempts, sessions |
| the states of a task follow each other | tasks, attempts, waits, core_ledger, cluster |
| every state and code is known | tasks, attempts |
| messages about one task agree | tasks, attempts |
| every number is possible | none, it only says that something was not read |
| the clock of the log runs on | none, it only says that something was not read |
| every message belongs to a run | tasks, attempts, sessions |
| every part of the tables was made | none, it only says that something was not read |
| the critical path covers the run | critical_path |

## Metrics

```python
from taskvine_report.metrics import METRICS, compute, sources

result = compute(facts, "core_time", window=(0, 3600), where={"category": ["fit"]})
result.tables["main"]               # a polars frame
result.to_dict()                    # plain values for JSON
```

`compute(facts, name, window=None, where=None, **params)` runs one metric. It raises `KeyError` for a name that does not
exist and `ValueError` for a window that ends before it starts and for a filter or parameter that the metric does not have.

`sources(name)` lists the messages of the log that the metric is made from, for the note at each chart.

* **window** is a pair of moments, by default the whole run. It is cut to the run. Events count when they are at or after its
  start and before its end, and the end of the run belongs to the last window. So windows side by side add up.
* **where** is `{filter: [values]}`. Rows that match one of the values pass, and all filters have to match.
* **bucket_s** is the width of the buckets. It depends on the length of the window alone and is the smallest of
  0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 14400, 21600, 43200, 86400, 172800, 604800 s that gives at most 200 buckets. The edges stand on multiples of it, so the first and the last bucket can
  be shorter. Every bucket has its `start` and `end`.
* A line over time has `mean` as the mean over time in the bucket, with the lowest and the highest value in it as `low` and `high`.

`to_dict()` gives this.

| Key | Meaning |
|---|---|
| `metric`, `window`, `params`, `where` | What was asked for, with the defaults filled in |
| `bucket_s` | Width of the buckets, or null |
| `counted` | Things that the tables show, for example attempts or files |
| `total` | These and the ones that could not be shown, both after the filter |
| `left_out` | A list of `[count, why]` |
| `failed_checks` | Names of checks that do not hold and touch this metric. The numbers are doubtful when there is one |
| `no_effect` | Names of filters in the question that the chosen parameters do not follow, such as a machine for the sizes of files |
| `tables` | For each table `columns` with `name`, `unit`, and `about`, the number of `rows`, and `data` as `{column: [values]}` |

Filters.

| Filter | Value |
|---|---|
| `kind` | workflow or recovery |
| `category` | category of the task |
| `host` | machine |
| `worker` | number of the worker |
| `result` | result of the attempt |
| `reason` | reason of the attempt |

### attempt_stages

**How far were the attempts at the workers?** Attempts of workflow and recovery tasks in each stage between the dispatch and the result, as the mean over each step with the lowest and highest value. All stages together are the attempts at the workers of load.

Reads `attempts`, `sessions`. Filters `kind`, `category`, `host`, `worker`, `result`, `reason`.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `start` | s | start of the step |
| `end` | s | end of the step |
| `series` |  | sent when sent by the manager and not begun at the worker, running when running at the worker, ended there when ended at the worker before the manager heard of it, retrieval when finished, and the manager had not taken the result, times not known when at the worker, for an attempt of which the log does not say when it began there |
| `mean` | attempts | mean over time |
| `low` | attempts | lowest value |
| `high` | attempts | highest value |

Table `whole`

| Column | Unit | Meaning |
|---|---|---|
| `series` |  | sent when sent by the manager and not begun at the worker, running when running at the worker, ended there when ended at the worker before the manager heard of it, retrieval when finished, and the manager had not taken the result, times not known when at the worker, for an attempt of which the log does not say when it began there |
| `mean` | attempts | mean over time in the time range |
| `low` | attempts | lowest value in the time range |
| `high` | attempts | highest value in the time range |

### attempts_ended

**When did attempts end, and with which reason did they fail?** Attempts by the moment the manager had their result or gave them up.

Reads `attempts`. Filters `kind`, `category`, `host`, `worker`, `result`, `reason`.

| Parameter | Default | Meaning |
|---|---|---|
| `by` | `'reason'` | reason for one line for each reason of a failure, result for one line for all failures |

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `start` | s | start of the step |
| `end` | s | end of the step |
| `series` |  | success, recovery for a recovery attempt that succeeded, cancelled, and the reason of a failure, or failed when they are by result |
| `count` | attempts | in this step |

Table `totals`

| Column | Unit | Meaning |
|---|---|---|
| `series` |  | as in main |
| `count` | attempts | in the time range |

### attempts_sent

**When were attempts sent, and how many of them were not the first one of their task?** Attempts by the moment the manager had sent them.

Reads `attempts`. Filters `kind`, `category`, `host`, `worker`, `result`, `reason`.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `start` | s | start of the step |
| `end` | s | end of the step |
| `series` |  | first for the first attempt of a workflow task, again for each later one, and recovery for every attempt of a recovery task |
| `count` | attempts | in this step |

Table `totals`

| Column | Unit | Meaning |
|---|---|---|
| `series` |  | as in main |
| `count` | attempts | in the time range |

### cache_hits

**How often was an input already at the worker?** Input files of attempts by their dispatch.

Reads `task_files`, `attempts`, `files`. Filters `kind`, `category`, `host`, `worker`, `result`, `reason`.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `kind` |  | kind of the file |
| `source` |  | cached when it needed no new transfer, also when one was on its way, or the route of the transfer that brought it |
| `inputs` | inputs | pairs of an attempt and a file |
| `bytes` | bytes | their size |
| `share` | fraction | part of the inputs of this kind |

### cached_bytes

**How much data did the workers hold?** Bytes of all copies at all workers, as the mean over each step with the lowest and highest value.

Reads `replicas`, `files`. Filters `host`, `worker`.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `start` | s | start of the step |
| `end` | s | end of the step |
| `series` |  | kind of the file, and all for all of them |
| `mean` | bytes | mean over time |
| `low` | bytes | lowest value |
| `high` | bytes | highest value |

Table `whole`

| Column | Unit | Meaning |
|---|---|---|
| `series` |  | kind of the file, and all for all of them |
| `mean` | bytes | mean over time in the time range |
| `low` | bytes | lowest value in the time range |
| `high` | bytes | highest value in the time range |

### categories

**Which kind of task takes the time, or has attempts without success?** Workflow tasks that ended in the time range, and attempts that ended in it. Core time is the part inside of it. Recovery tasks have their own columns.

Reads `tasks`, `attempts`, `core_ledger`, `cluster`. Filters `host`, `worker`.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `category` |  | category |
| `tasks` | tasks | ended in the time range |
| `succeeded` | tasks | with success |
| `attempts` | attempts | ended |
| `failed_attempts` | attempts | failed |
| `main_reason` |  | most frequent reason in the log of a failure |
| `main_reason_attempts` | attempts | failed for this reason |
| `p50_s` | s | median time at the worker, attempts that succeeded |
| `p99_s` | s | 99th percentile of the same |
| `useful_core_s` | core s | attempts that succeeded |
| `lost_core_s` | core s | attempts without success |
| `cancelled_core_s` | core s | attempts with no result taken |
| `recovery_core_s` | core s | all attempts of recovery tasks, which are in no other column |
| `recovery` | tasks | recovery tasks of this category that ended in the time range |

### choices

**What can a page be limited to?** Every value of each filter, with the attempts that were at a worker at some moment of the time range.

Reads `attempts`, `sessions`. No filters.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `filter` |  | name of the filter |
| `value` |  | value for the filter |
| `attempts` | attempts | with this value |
| `machine` |  | for a worker, its machine |

### conclusions

**What stands out in this run, and how much core time does it touch?** One row for each rule that found something, failed tasks and a run that ends without success first, and then the largest share, where one about no core time has the share of its own kind and stands behind the others when that is less than half. The same core time can count in several of them, and the shares do not add up. The rows are facts of the log, and where the log does not say why, neither does this list. This is about the whole run, and the time range has no effect.

Reads `insights`, `outlook`, `core_ledger`, `sessions`, `workers`, `tasks`, `attempts`, `transfers`, `libraries`, `notices`. No filters.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `rank` |  | 1 for what comes first |
| `rule` |  | name of the rule |
| `title` |  | a fact in a few words |
| `text` |  | one sentence with at most three numbers |
| `details` |  | JSON list of sentences with more facts |
| `moments` |  | JSON of {words: seconds} for each moment after at in the sentence |
| `cost_core_s` | core s | core time that it touches |
| `cost_share` | fraction | part of all connected core time |
| `share` | fraction | the share that is shown, of the core time or else of its own kind |
| `share_of` |  | what that share is of |
| `start` | s | start of the time it covers |
| `end` | s | end of the time it covers |
| `lines` | line | lines of the log that show it |
| `page` |  | page to look at |
| `card` |  | id of the card there that shows more |
| `view` |  | JSON of what has to be chosen there |
| `table` |  | list with the rows that it is about, null when no filter picks them |
| `where` |  | JSON that picks these rows |
| `rows` |  | how many rows that are |
| `hosts` |  | JSON list of the machines that the text names |

Table `checked`

| Column | Unit | Meaning |
|---|---|---|
| `rule` |  | name of the rule |
| `about` |  | what it looks for |
| `state` |  | found, below the limit when it counted something that is no finding, nothing found when it counted nothing, or nothing to look at when the log does not have what it needs |
| `why` |  | what it counted and its limit, or what the log does not have for it, else null |

### copied_bytes

**How much data had been put into the caches, and how much of it was there for the first time?** Bytes of all copies that workers had got since the beginning of the run, as the mean over each step with the lowest and highest value, which are those at its two ends.

Reads `replicas`, `files`. Filters `host`, `worker`.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `start` | s | start of the step |
| `end` | s | end of the step |
| `series` |  | copies for all copies, files for the first copy of each file, made for the first copy of each file that a task made |
| `mean` | bytes | mean over time |
| `low` | bytes | lowest value |
| `high` | bytes | highest value |

Table `whole`

| Column | Unit | Meaning |
|---|---|---|
| `series` |  | copies for all copies, files for the first copy of each file, made for the first copy of each file that a task made |
| `mean` | bytes | mean over time in the time range |
| `low` | bytes | lowest value in the time range |
| `high` | bytes | highest value in the time range |

### copies

**How many copies did temporary files have?** Temporary files from their first copy until the program deletes them or their last copy is deleted on purpose. Files with 0 copies are lost at that moment.

Reads `replicas`, `files`. No filters.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `start` | s | start of the step |
| `end` | s | end of the step |
| `series` |  | 0 copies, 1 copy, 2 copies, 3 or more copies |
| `mean` | files | mean over time |
| `low` | files | lowest value |
| `high` | files | highest value |

Table `whole`

| Column | Unit | Meaning |
|---|---|---|
| `series` |  | 0 copies, 1 copy, 2 copies, 3 or more copies |
| `mean` | files | mean over time in the time range |
| `low` | files | lowest value in the time range |
| `high` | files | highest value in the time range |

### core_states

**What did each core do at each moment?** Cores in each state of the timeline, as the mean over each step with the lowest and highest value, and the core time inside the time range.

Reads `core_ledger`, `attempts`. Filters `kind`, `category`, `host`, `worker`, `result`, `reason`.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `start` | s | start of the step |
| `end` | s | end of the step |
| `series` |  | success when a workflow attempt that succeeds runs, recovery when a recovery attempt that succeeds runs, failed when an attempt that fails, from its dispatch on, cancelled when an attempt whose result nobody takes, from its dispatch on, unfinished when an attempt without an end, waiting when an attempt that succeeds was sent and has not begun, or any attempt is finished and its result is not fetched, idle when no attempt, in use for all but idle, connected for all of them, and with a filter other for attempts that the filter leaves out |
| `mean` | cores | mean over time |
| `low` | cores | lowest value |
| `high` | cores | highest value |

Table `whole`

| Column | Unit | Meaning |
|---|---|---|
| `series` |  | success when a workflow attempt that succeeds runs, recovery when a recovery attempt that succeeds runs, failed when an attempt that fails, from its dispatch on, cancelled when an attempt whose result nobody takes, from its dispatch on, unfinished when an attempt without an end, waiting when an attempt that succeeds was sent and has not begun, or any attempt is finished and its result is not fetched, idle when no attempt, in use for all but idle, connected for all of them, and with a filter other for attempts that the filter leaves out |
| `mean` | cores | mean over time in the time range |
| `low` | cores | lowest value in the time range |
| `high` | cores | highest value in the time range |

Table `time`

| Column | Unit | Meaning |
|---|---|---|
| `state` |  | as series in main |
| `core_s` | core s | core time |
| `share` | fraction | part of all connected core time |

### core_time

**Where did the core time go?** Core seconds of every connected core inside the time range.

Reads `core_ledger`, `cluster`, `sessions`. Filters `kind`, `category`, `host`, `worker`, `result`, `reason`.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `use` |  | useful for attempts that succeed, lost for attempts that fail, cancelled for attempts whose result nobody took, unfinished when the log ended first, waiting for finished attempts whose result is not fetched, idle, and with a filter also other for the attempts that it leaves out |
| `core_s` | core s | core time |
| `share` | fraction | part of all connected core time |
| `recovery_core_s` | core s | of this, recovery tasks |
| `queued_core_s` | core s | idle only, the part for which a task was in the queue. A task counts with the cores that it got when it was sent, and one that was never sent with one core, as the log does not state its request |
| `library_core_s` | core s | idle only, cores of a started library that ran no call |

### core_use

**How were the cores used over time?** Cores in each use, as the mean over each step with the lowest and highest value.

Reads `core_ledger`. Filters `kind`, `category`, `host`, `worker`, `result`, `reason`.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `start` | s | start of the step |
| `end` | s | end of the step |
| `series` |  | useful, lost, cancelled, unfinished, waiting, idle as in core_time, in use for the first five together, connected for all of them, and with a filter other for attempts that the filter leaves out |
| `mean` | cores | mean over time |
| `low` | cores | lowest value |
| `high` | cores | highest value |

Table `whole`

| Column | Unit | Meaning |
|---|---|---|
| `series` |  | useful, lost, cancelled, unfinished, waiting, idle as in core_time, in use for the first five together, connected for all of them, and with a filter other for attempts that the filter leaves out |
| `mean` | cores | mean over time in the time range |
| `low` | cores | lowest value in the time range |
| `high` | cores | highest value in the time range |

### dependencies

**Which kinds of tasks feed which?** Files that a task of one category made and a task of another read, over the whole run. The time range has no effect.

Reads `tasks`, `files`, `task_files`. No filters.

Table `nodes`

| Column | Unit | Meaning |
|---|---|---|
| `category` |  | category |
| `tasks` | tasks | workflow tasks |
| `failed_attempts` | attempts | failed |

Table `edges`

| Column | Unit | Meaning |
|---|---|---|
| `source` |  | category that made the files |
| `target` |  | category that read them |
| `files` | files | different files |
| `bytes` | bytes | their size |
| `reads` | reads | pairs of a file and a task that reads it |

### disk_use

**How full are the disks of the workers?** Bytes of the copies at each worker over the disk it reported. A step shows its highest moment for each worker.

Reads `replicas`, `sessions`. Filters `host`, `worker`.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `start` | s | start of the step |
| `end` | s | end of the step |
| `p50` | fraction | median of the workers with a disk size |
| `p90` | fraction | 90th percentile |
| `max` | fraction | worker with the largest part in use |

Table `fullest`

| Column | Unit | Meaning |
|---|---|---|
| `session` | id | sessions.session |
| `host` |  | machine |
| `time` | s | first step with its highest moment |
| `share` | fraction | of its disk |
| `disk_bytes` | bytes | disk it reported |

### distinct_bytes

**How large is one copy of every file?** Bytes of all files with at least one copy at a worker, each counted once, as the mean over each step with the lowest and highest value.

Reads `replicas`. Filters `host`, `worker`.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `start` | s | start of the step |
| `end` | s | end of the step |
| `series` |  | one copy |
| `mean` | bytes | mean over time |
| `low` | bytes | lowest value |
| `high` | bytes | highest value |

Table `whole`

| Column | Unit | Meaning |
|---|---|---|
| `series` |  | one copy |
| `mean` | bytes | mean over time in the time range |
| `low` | bytes | lowest value in the time range |
| `high` | bytes | highest value in the time range |

### distribution

**How is a quantity spread?** All values in the time range, never a sample. A time counts when it ends, and a file when its first copy is there. Times are those of workflow tasks, unless the filter names a kind.

Reads `attempts`, `tasks`, `waits`, `files`, `transfers`. Filters `kind`, `category`, `host`, `worker`, `result`, `reason`.

| Parameter | Default | Meaning |
|---|---|---|
| `what` | `'execution'` | execution in s is the time an attempt that succeeded ran at the worker, by its end, time until lost in s is the time from the dispatch of an attempt without success to its failure, by its end, waiting in s is the length of a wait in the queue, by its end, retrieval in s is the time a finished attempt waited until the manager had its result, by its end, response in s is the time from the submission of a task to its result, by its end, input size in bytes is the size of files that came from the program or a url, by their first copy, output size in bytes is the size of files that tasks made, by their first copy, retention in s is the time a temporary file had at least one copy, by its first copy, other retention in s is the time a file that is not temporary had at least one copy, by its first copy, most copies in copies is the largest number of copies of a file at the same time, by its first copy, transfer speed in bytes/s is the speed of transfers between workers that took at least 1 ms, by their end |
| `scale` | `'log'` | log for bars of equal ratio, linear for bars of equal width |
| `group` | `None` | only this group |

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `low` | same | lower edge of the bar, null for values of 0 or less |
| `high` | same | upper edge of the bar |
| `count` | count | values from low up to high |

Table `cdf`

| Column | Unit | Meaning |
|---|---|---|
| `value` | same | value |
| `share` | fraction | part of all values that are at most this large |

Table `summary`

| Column | Unit | Meaning |
|---|---|---|
| `group` |  | category, or kind of the file, all for everything together |
| `n` | count | values |
| `sum` | same | all values together |
| `p50` | same | median |
| `p90` | same | 90th percentile |
| `p99` | same | 99th percentile |
| `max` | same | largest |
| `min` | same | smallest |

### file_costs

**Which files were moved the most?** Transfers by their end, for each file.

Reads `transfers`, `files`, `tasks`. No filters.

| Parameter | Default | Meaning |
|---|---|---|
| `by` | `'bytes'` | the order of the table main, bytes for moved_bytes, transfers, or failed |
| `rows` | `20` | rows of the table main |

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `file` | id | files.file |
| `name` |  | name in the cache |
| `path` |  | path or name at the manager, when the log has it |
| `origin` |  | from the program or made by a task |
| `category` |  | category of the task that made it |
| `bytes` | bytes | size of the file |
| `transfers` | transfers | ended |
| `failed` | transfers | that failed or whose worker left |
| `moved_bytes` | bytes | of those that worked |
| `extra_bytes` | bytes | of these, for extra copies |
| `readers` | tasks | that read it |
| `first_line` | line | line of the first of these transfers |

Table `groups`

| Column | Unit | Meaning |
|---|---|---|
| `origin` |  | as in main |
| `category` |  | as in main |
| `files` | files | that moved |
| `bytes` | bytes | one copy of each of them |
| `transfers` | transfers | ended |
| `failed` | transfers | that failed or whose worker left |
| `moved_bytes` | bytes | of those that worked |
| `extra_bytes` | bytes | of these, for extra copies |
| `most` | transfers | of one file |

### files_lost

**Which files were lost, and were they made again?** Temporary files by the moment their last copy went away with its worker, and by the moment they were there again.

Reads `replicas`, `files`, `sessions`, `attempts`, `tasks`. No filters.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `start` | s | start of the step |
| `end` | s | end of the step |
| `series` |  | lost, back when there was a copy again, and at the end when the file was lost after the last attempt, which does no harm |
| `count` | files | in the step |

Table `totals`

| Column | Unit | Meaning |
|---|---|---|
| `series` |  | as in main |
| `count` | files | in the time range |

Table `events`

| Column | Unit | Meaning |
|---|---|---|
| `host` |  | machine that had the last copies |
| `time` | s | first of these ends |
| `files` | files | whose last copy went away with it within 10 s |
| `bytes` | bytes | their size |
| `back` | files | of these, that had a copy again later |
| `back_p50_s` | s | median time until then |
| `category` |  | category of the tasks that made most of them |
| `at_end` |  | after the last attempt |
| `first_line` | line | line of the first of them |

Table `whole`

| Column | Unit | Meaning |
|---|---|---|
| `files` | files | lost before the last attempt had ended, each time counted |
| `bytes` | bytes | their size |
| `back` | files | of these, that had a copy again in the time range |
| `back_later` | files | of these, that had a copy again only after the time range |
| `back_p50_s` | s | median time until they had a copy again |
| `back_max_s` | s | longest |
| `at_end` | files | lost after the last attempt |

### host_matrix

**Which machine sends to which, and how well?** Transfers between workers by their end, for each pair of machines.

Reads `transfers`, `sessions`. No filters.

| Parameter | Default | Meaning |
|---|---|---|
| `most` | `400` | machines, those with the most transfers that failed and then those with the most transfers |

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `source` |  | machine that sends |
| `target` |  | machine that receives |
| `transfers` | transfers | ended |
| `failed` | transfers | that failed or whose worker left |
| `bytes` | bytes | of those that worked |
| `speed` | bytes/s | bytes over time of those with at least 1 MiB, null when there was none |

Table `machines`

| Column | Unit | Meaning |
|---|---|---|
| `host` |  | machine, in the order of the names |
| `transfers` | transfers | from it or to it |

### host_transfers

**How much did each machine send and receive, with which speed, and how many of its transfers failed?** Transfers between workers by their end, for each machine, and files from the manager.

Reads `transfers`, `sessions`, `source_skips`. Filters `host`, `worker`.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `host` |  | machine |
| `sent` | transfers | to other workers, ended |
| `sent_bytes` | bytes | of those that worked |
| `send_failed` | transfers | that failed or whose worker left |
| `send_speed` | bytes/s | median speed of those to another machine that took at least 10 ms |
| `slow` |  | its speed is less than a tenth of the median of all machines, with at least 20 transfers and 60 s |
| `received` | transfers | from other workers, ended |
| `received_bytes` | bytes | of those that worked |
| `receive_failed` | transfers | that failed or whose worker left |
| `receive_speed` | bytes/s | as send_speed |
| `from_manager_bytes` | bytes | from the manager |
| `avoided` | times | that the manager did not take it as a source, when a transfer from it or to it had failed shortly before, by the minute. The log names an address, and machines that share one have the same number |

Table `whole`

| Column | Unit | Meaning |
|---|---|---|
| `usual_speed` | bytes/s | median of send_speed over the machines with at least 20 such transfers |
| `slow` | machines | with less than a tenth of it |

### hosts

**What did each machine do, and how long did its tasks take?** Connections open in the time range, attempts that ended in it, core time inside it, and transfers between workers that ended in it.

Reads `sessions`, `attempts`, `core_ledger`, `cluster`, `transfers`. Filters `category`, `host`, `worker`.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `host` |  | machine |
| `workers` | workers | worker processes |
| `sessions` | sessions | connections |
| `lost` | sessions | that were lost |
| `closed` | sessions | that the manager closed by a rule |
| `stopped` | sessions | whose worker stopped at a limit or a signal |
| `unknown` | sessions | that ended while the log does not say how |
| `attempts` | attempts | ended |
| `failed` | attempts | failed |
| `failed_recovery` | attempts | of these, of recovery tasks |
| `core_s` | core s | connected |
| `lost_core_s` | core s | in attempts without success |
| `used_core_s` | core s | in all other attempts that pass the filter |
| `other_core_s` | core s | in attempts that the filter leaves out |
| `idle_core_s` | core s | idle |
| `slowness` | × | running time of its attempts that succeeded, over their number times the mean of the category on all machines, at least 5 attempts |
| `sent_bytes` | bytes | sent to other workers |
| `send_speed` | bytes/s | bytes over time for these |
| `sends_failed` | transfers | from this machine that failed or whose worker left |
| `received_bytes` | bytes | from other workers |

### idle_states

**What was the state of the run while cores were idle?** Idle cores by the state at that time, as the mean over each step with the lowest and highest value, and their core time. Each idle core has one state, and tasks that waited count first. So the cores of workers that never got a task are in two of the states.

Reads `core_ledger`, `cluster`, `sessions`. Filters `host`, `worker`.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `start` | s | start of the step |
| `end` | s | end of the step |
| `series` |  | no task waited when no waiting task asked for them, and the worker had a task or a library, never used when no waiting task asked for them, and the worker never got a task or a library, tasks waited when the tasks that waited at the same time asked for them, idle for all of them |
| `mean` | cores | mean over time |
| `low` | cores | lowest value |
| `high` | cores | highest value |

Table `whole`

| Column | Unit | Meaning |
|---|---|---|
| `series` |  | no task waited when no waiting task asked for them, and the worker had a task or a library, never used when no waiting task asked for them, and the worker never got a task or a library, tasks waited when the tasks that waited at the same time asked for them, idle for all of them |
| `mean` | cores | mean over time in the time range |
| `low` | cores | lowest value in the time range |
| `high` | cores | highest value in the time range |

Table `time`

| Column | Unit | Meaning |
|---|---|---|
| `state` |  | as series in main |
| `core_s` | core s | idle core time |
| `share` | fraction | part of the idle core time |
| `of_all` | fraction | part of all connected core time |

### joins_leaves

**When did workers join and leave, and with which reason?** Connections by their start and by their end.

Reads `sessions`, `attempts`. Filters `host`, `worker`.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `start` | s | start of the step |
| `end` | s | end of the step |
| `series` |  | joined, or the reason of the leave |
| `count` | sessions | in this step |

Table `totals`

| Column | Unit | Meaning |
|---|---|---|
| `series` |  | as in main |
| `count` | sessions | in the time range |

Table `whole`

| Column | Unit | Meaning |
|---|---|---|
| `workers` | workers | that connected, each counted once |
| `before` | sessions | that were open when the time range began |

Table `together`

| Column | Unit | Meaning |
|---|---|---|
| `host` |  | machine |
| `time` | s | first of the leaves |
| `sessions` | sessions | that ended together |
| `attempts` | attempts | lost with them |
| `first_line` | line | line of the first leave |

### last_steps

**Which steps lead to the last task of the run?** The chain of steps before the end, from the last task back to the start. Each step began when the one before it was over.

Reads `critical_path`, `outlook`, `tasks`, `attempts`, `sessions`, `waits`, `task_files`, `files`, `replicas`. No filters.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `step` |  | number of the step |
| `what` |  | critical_path.what |
| `state` |  | for a wait, waits.state |
| `start` | s | start of the step |
| `end` | s | end of the step |
| `seconds` | s | length |
| `task` | id | tasks.task |
| `attempt` | id | attempts.attempt |
| `try` |  | number of the try |
| `category` |  | category |
| `worker` | id | workers.worker |
| `host` |  | machine |
| `line` | line | line of the log, of the end for an attempt that failed, else of the dispatch |

Table `parts`

| Column | Unit | Meaning |
|---|---|---|
| `what` |  | as in main |
| `steps` |  | how many |
| `seconds` | s | all of them together, the part inside the time range |
| `share` | fraction | part of the time range |

Table `tasks`

| Column | Unit | Meaning |
|---|---|---|
| `task` | id | tasks.task |
| `category` |  | category |
| `seconds` | s | time in its steps, waits too |
| `failed` |  | attempts of it in the chain that failed |
| `lost_s` | s | time in these |
| `how` |  | how these failed with their numbers, as a part of a sentence, null when none did |
| `others` |  | failed attempts of it that are not in the chain |
| `ran_s` | s | time in which it ran and succeeded |
| `waited_s` | s | time in the queue |
| `attempts` |  | times it was sent in the whole run |

Table `whole`

| Column | Unit | Meaning |
|---|---|---|
| `length` | s | how long the run took |
| `unfinished` |  | tasks of the workflow without an end in the log |

### libraries

**Did libraries start, and were they used?** Library instances by the moment they were sent, calls by their dispatch. The use of the slots is the part inside the time range.

Reads `libraries`, `tasks`, `attempts`. Filters `host`, `worker`.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `name` |  | library |
| `sent` | instances | sent |
| `started` | instances | whose process started at the worker. The log does not say when a library was ready for calls |
| `failed` | instances | ended without a start |
| `start_p50_s` | s | median time from sent to started |
| `start_max_s` | s | longest |
| `calls` | calls | function calls sent |
| `slot_use` | fraction | part of the slot time of started instances with a call in it |
| `slots` | slots | calls that one instance runs at the same time |
| `cores` | cores | cores of one instance |

### lifetimes

**How long did workers stay, and were they of use?** One row for each connection that was open in the time range, with its whole life.

Reads `sessions`. Filters `host`, `worker`.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `session` | id | sessions.session |
| `worker` | id | workers.worker |
| `host` |  | machine |
| `connected` | s | start |
| `lifetime` | s | length of the connection |
| `group` |  | stayed to the end when it was still open at the end of the time range, or the reason of the leave |
| `used` |  | it got a task or a library |
| `attempts` | attempts | sent to it |

Table `groups`

| Column | Unit | Meaning |
|---|---|---|
| `group` |  | as in main |
| `sessions` | sessions | open in the time range |
| `joined` | sessions | of these, connected in the time range |
| `unused` | sessions | of all, that never got a task or a library |
| `joined_unused` | sessions | of these, connected in the time range |
| `p50_s` | s | median length of the connections |

### load

**How much ran and waited, against the cores that were there?** Attempts from their dispatch to their end, and tasks in the queue, as the mean over each step with the lowest and highest value.

Reads `attempts`, `waits`, `sessions`, `core_ledger`, `cluster`. Filters `kind`, `category`, `host`, `worker`, `result`, `reason`.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `start` | s | start of the step |
| `end` | s | end of the step |
| `series` |  | runs and succeeds, runs and fails, runs and is not taken, runs and never ends, recovery runs, waits for retrieval, at the workers for all of these together, queued tasks, queued recovery, connected cores |
| `mean` | attempts, tasks or cores | mean over time |
| `low` | attempts, tasks or cores | lowest value |
| `high` | attempts, tasks or cores | highest value |

Table `whole`

| Column | Unit | Meaning |
|---|---|---|
| `series` |  | runs and succeeds, runs and fails, runs and is not taken, runs and never ends, recovery runs, waits for retrieval, at the workers for all of these together, queued tasks, queued recovery, connected cores |
| `mean` | attempts, tasks or cores | mean over time in the time range |
| `low` | attempts, tasks or cores | lowest value in the time range |
| `high` | attempts, tasks or cores | highest value in the time range |

### machine_map

**Which machines were busy, idle, or gone, and where did attempts end without success?** Core time of each machine in each step. A row has no cell for a step in which it had no worker. The order of the rows is that of the whole run, so it does not change with the time range.

Reads `core_ledger`, `sessions`, `attempts`. Filters `host`, `worker`.

| Parameter | Default | Meaning |
|---|---|---|
| `order` | `'first'` | first by the first worker of the run, name by name, lost by the core time in attempts without success, the most first |
| `most` | `300` | rows. With more machines than that, neighbours share a row |

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `row` |  | rows.row |
| `bucket` |  | times.bucket |
| `cores` | cores | connected, mean over the step |
| `busy` | fraction | part of the connected core time held by attempts |
| `lost` | fraction | part held by attempts without success |
| `sessions` | sessions | open in the step |
| `failed` | attempts | failed in the step |

Table `times`

| Column | Unit | Meaning |
|---|---|---|
| `bucket` |  | number |
| `start` | s | start of the step |
| `end` | s | end of the step |

Table `rows`

| Column | Unit | Meaning |
|---|---|---|
| `row` |  | number from the top |
| `machines` | machines | in this row |
| `first` |  | its machine, or the first of them |
| `last` |  | the last of them |
| `sessions` | sessions | connections in the whole run |
| `lost_core_s` | core s | in attempts without success, whole run |

### manager

**How long did workers take to answer, and how long did the manager move files?** Heartbeat checks by the moment of the question. Transfers of the manager that arrived count in the steps in which they ran.

Reads `heartbeats`, `transfers`, `rounds`. No filters.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `start` | s | start of the step |
| `end` | s | end of the step |
| `checks` | checks | sent |
| `answer_p50_s` | s | median time to the next sign of life |
| `answer_max_s` | s | longest |
| `sending` | fraction | part of the step in which the manager sent files to workers |
| `fetching` | fraction | part of the step in which it fetched results |

Table `whole`

| Column | Unit | Meaning |
|---|---|---|
| `answer_p50_s` | s | median of all answers |
| `answer_max_s` | s | longest |
| `sending` | fraction | part of the time range |
| `fetching` | fraction | part of the time range |

Table `rounds`

| Column | Unit | Meaning |
|---|---|---|
| `time` | s | end of the reported period |
| `longest_s` | s | longest round of the main loop |
| `step` |  | its longest step |
| `step_s` | s | time of that step |

### manager_capacity

**How many tasks can the manager keep running?** What TaskVine works out for each row of the performance log, held until the next row. It divides the time that a task ran by the time that the manager spent on it. Until the first task has ended it says 10.

Reads `performance`. No filters.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `start` | s | start of the step |
| `end` | s | end of the step |
| `series` |  | last for the last task that ended, weighted for the same with the last task as 5 percent and the value before it as the rest, recent for the recent tasks together, which is never below 10 |
| `mean` | tasks | mean over time |
| `low` | tasks | lowest value |
| `high` | tasks | highest value |

Table `whole`

| Column | Unit | Meaning |
|---|---|---|
| `series` |  | last for the last task that ended, weighted for the same with the last task as 5 percent and the value before it as the rest, recent for the recent tasks together, which is never below 10 |
| `mean` | tasks | mean over time in the time range |
| `low` | tasks | lowest value in the time range |
| `high` | tasks | highest value in the time range |

### manager_time

**What did the manager spend its time on?** Each part as a share of the real time of a step. A row of the performance log says how long each part was since the row before, so that time is spread evenly between the two rows. A part is counted when it ends, and a row that was written in the middle of one is joined with the next row.

Reads `performance`. No filters.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `start` | s | start of the step |
| `end` | s | end of the step |
| `series` |  | application, choosing for the choice of a worker, sending without this choice, receiving, status for the messages of workers, internal, polling with the wait for news, and not recorded for time in no counter |
| `mean` | share | mean over time |
| `low` | share | lowest value |
| `high` | share | highest value |

Table `whole`

| Column | Unit | Meaning |
|---|---|---|
| `series` |  | application, choosing for the choice of a worker, sending without this choice, receiving, status for the messages of workers, internal, polling with the wait for news, and not recorded for time in no counter |
| `mean` | share | mean over time in the time range |
| `low` | share | lowest value in the time range |
| `high` | share | highest value in the time range |

Table `time`

| Column | Unit | Meaning |
|---|---|---|
| `series` |  | as in main |
| `spent_s` | s | in the time range |
| `share` | share | of the time range |

### moment

**What is the state of the cluster at one moment, and what happened around it?** Everything that is connected, runs, waits, or moves at the moment, and everything that happened at most this many seconds before or after it. The time range has no effect.

Reads `sessions`, `tasks`, `attempts`, `waits`, `core_ledger`, `transfers`, `files`, `libraries`, `notices`. Filters `kind`, `category`, `host`, `worker`.

| Parameter | Default | Meaning |
|---|---|---|
| `at` | `0.0` | the moment in seconds |
| `around` | `10.0` | seconds before and after it whose events are listed |
| `most` | `0` | rows of each list, the ones that last longest or are nearest to the moment, and 0 for all of them |

Table `now`

| Column | Unit | Meaning |
|---|---|---|
| `what` |  | workers, machines, connected cores, workers with all cores in use, some cores in use, no core in use, attempts sent, running, retrieving, tasks waiting, transfers |
| `value` |  | how many at the moment, null when the log does not say it |

Table `cores`

| Column | Unit | Meaning |
|---|---|---|
| `use` |  | success, recovery, failed, cancelled, unfinished, waiting, idle as in core_states, and other for the attempts that a filter leaves out |
| `cores` | cores | at the moment |
| `share` | fraction | part of the connected cores |

Table `states`

| Column | Unit | Meaning |
|---|---|---|
| `state` |  | waits.state, the longest state of the whole wait and not of this moment alone |
| `tasks` | tasks | that wait at the moment |
| `recovery` | tasks | of these, recovery tasks |
| `since` | s | start of the longest of these waits |

Table `moving`

| Column | Unit | Meaning |
|---|---|---|
| `route` |  | manager to worker, worker to worker, url to worker, worker to manager |
| `purpose` |  | needed, extra copy, result, stdout, checkpoint |
| `transfers` | transfers | under way |
| `bytes` | bytes | all together, null when no size is known |

Table `around`

| Column | Unit | Meaning |
|---|---|---|
| `what` |  | attempt failed, task failed in the queue, worker left, transfer failed, library failed, recovery task submitted, message, worker joined, attempt sent, attempt succeeded, attempt cancelled, task ended in the queue for one with no result taken, task submitted, and only as numbers attempt finished, transfer asked for, transfer worked, transfer without an answer, library sent, library started, library ended, file deleted |
| `text` |  | the reason, for a transfer its route, null when there is none to tell |
| `hurts` |  | an end without success, a failed transfer or a connection that ended |
| `count` |  | in the seconds around the moment |

Table `events`

| Column | Unit | Meaning |
|---|---|---|
| `time` | s | when it happened |
| `what` |  | as in around, without the kinds that are only numbers there |
| `text` |  | as in around, for a message the message |
| `hurts` |  | as in around |
| `task` | id | tasks.task |
| `attempt` | id | attempts.attempt |
| `worker` | id | workers.worker |
| `host` |  | machine |
| `file` | id | files.file |
| `line` | line | line of the log |

Table `workers`

| Column | Unit | Meaning |
|---|---|---|
| `session` | id | sessions.session |
| `worker` | id | workers.worker |
| `host` |  | machine |
| `cores` | cores | connected |
| `busy` | cores | held by attempts |
| `waiting` | cores | of these, held by finished attempts that are not fetched |
| `library` | cores | idle inside a started library |
| `connected` | s | start of the connection |

Table `running`

| Column | Unit | Meaning |
|---|---|---|
| `session` | id | sessions.session |
| `worker` | id | workers.worker |
| `host` |  | machine |
| `attempt` | id | attempts.attempt |
| `task` | id | tasks.task |
| `try` |  | number of the try |
| `category` |  | category |
| `kind` |  | workflow or recovery |
| `state` |  | sent, running, retrieving |
| `since` | s | when it was sent |
| `cores` | cores | held |
| `result` |  | how it will end |

Table `queued`

| Column | Unit | Meaning |
|---|---|---|
| `task` | id | tasks.task |
| `kind` |  | workflow or recovery |
| `category` |  | category |
| `since` | s | start of the wait |
| `state` |  | waits.state of this wait |
| `try` |  | number of the coming try |

Table `transfers`

| Column | Unit | Meaning |
|---|---|---|
| `transfer` | id | transfers.transfer |
| `file` | id | files.file |
| `name` |  | name of the file |
| `route` |  | as in moving |
| `source` | id | workers.worker that sends |
| `dest` | id | workers.worker that receives |
| `since` | s | when it was asked for |
| `bytes` | bytes | size |
| `line` | line | line of the request |

### numbers

**What are the main numbers of the run?** Numbers of the size of the run, and shares and typical times that do not depend on its size. This is about the whole run, and the time range has no effect. Attempts are those of the workflow, and recovery has its own numbers.

Reads `sessions`, `workers`, `tasks`, `attempts`, `waits`, `transfers`, `task_files`, `core_ledger`, `cluster`, `critical_path`, `outlook`. No filters.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `name` |  | length for from the start of the manager to its last line, tasks for tasks of the workflow, without recovery, attempts for times a task of the workflow was sent, workers for worker processes, each counted once, connections for connections of workers, machines for machines with a worker, addresses for different addresses of these machines, fewer than the machines when several names belong to one of them, mean cores for connected cores, as the mean over the run, core time for core seconds of all connected cores, data to workers for bytes that were moved to workers by transfers that worked, tasks for each second for tasks that succeeded, divided by the length of the run, data for each task for bytes moved to workers by transfers that worked, divided by all tasks, time without workers for time with no worker connected, of the whole run, useful for core time in attempts that succeeded, recovery included, of all core time, lost for core time in attempts without success, of all core time, cancelled for core time in attempts with no result taken, of all core time, waiting for core time of finished attempts that waited for the manager, of all core time, idle for core time without an attempt, of all core time, unfinished for core time in attempts without an end, of all core time, idle cores asked for for idle core time that the tasks waiting at the same moment asked for, of all idle core time, recovery for core time of recovery tasks, of all core time, succeeded for tasks that succeeded, of all tasks, failed tasks for tasks that failed, of all tasks, tasks with no result taken for tasks whose result the manager never took, of all tasks, tasks without an end for tasks that have no end in the log, of all tasks, failed attempts for attempts without success, of all attempts, attempts for each task for attempts divided by the tasks that were sent, worker lost for attempts whose worker was gone before they ended, of all attempts, forsaken for attempts that the worker gave back without a result, of all attempts, other failures for attempts without success for any other reason, of all attempts, lost connections for connections that were lost, of all that ended, closed connections for connections that the manager closed by a rule, of all that ended, stopped workers for connections whose worker stopped at a limit or a signal, of all that ended, unused connections for connections that never got a task or a library, of all connections, connections for each worker for connections divided by workers, running time for median time that an attempt of the workflow ran, longest running times for time within which 99% of the attempts of the workflow ran, time in the queue for median wait of workflow tasks in the queue, time to begin for median time from the dispatch of an attempt of the workflow to its begin at the worker, time to fetch for median time from the end of an attempt of the workflow to its result at the manager, failed peer transfers for transfers between workers that failed or whose worker left, of all that ended, data from other workers for bytes that came from other workers, of all bytes moved to workers, inputs already there for inputs of attempts that needed no new transfer, of all inputs, last tenth for time from when 90% of the tasks had ended until all had, of the time until all had, for 20 tasks or more, end in lost attempts for time of the attempts without success in the chain of steps before the end, of the whole run |
| `group` |  | size, cores, tasks, workers, times, data, end |
| `unit` |  | count, s, cores, core s, bytes, number, share |
| `value` |  | the number, null when the log does not say it or when there is nothing to divide by |
| `part` |  | for a share, what is counted |
| `whole` |  | for a share, what it is a part of |
| `about` |  | what it means |

### one_by_one

**How long or how large was each one, in the order in which they came?** The same values as in distribution, in the order of the submission, which for an attempt is the moment when it began to wait, and for a file that of its first copy. With more values than rows, neighbours share a row that has the smallest, the median and the largest one of them.

Reads `attempts`, `tasks`, `waits`, `files`, `transfers`. Filters `kind`, `category`, `host`, `worker`, `result`, `reason`.

| Parameter | Default | Meaning |
|---|---|---|
| `what` | `'execution'` | a quantity as in distribution |
| `most` | `8000` | rows at most for each series |

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `series` |  | the quantity, and for execution also time until lost |
| `place` |  | place in the order, from 0, of the first value of the row |
| `count` | values | in the row |
| `low` | same | the smallest of them |
| `p50` | same | their median |
| `high` | same | the largest of them |
| `number` | id | task or file with the largest one |
| `try` |  | its attempt, null where the value belongs to no attempt |

### peer_transfers

**Do transfers between workers work?** Transfers between workers by their end.

Reads `transfers`, `sessions`. Filters `host`, `worker`.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `start` | s | start of the step |
| `end` | s | end of the step |
| `series` |  | needed ok, needed failed, extra copy ok, extra copy failed. Failed includes a worker that left |
| `count` | transfers | in the step |

Table `errors`

| Column | Unit | Meaning |
|---|---|---|
| `cause` |  | short name of the error, or worker left |
| `same_machine` |  | both ends on one machine |
| `transfers` | transfers | that failed |
| `sources` |  | machines they came from |
| `example` |  | one error text |
| `first_line` | line | line of the first one |

Table `sources`

| Column | Unit | Meaning |
|---|---|---|
| `host` |  | machine that sends |
| `failed` | transfers | that failed |
| `transfers` | transfers | ended |

Table `places`

| Column | Unit | Meaning |
|---|---|---|
| `same_machine` |  | both ends on one machine |
| `transfers` | transfers | ended |
| `ok` | transfers | that worked |
| `failed` | transfers | that failed or whose worker left |

Table `totals`

| Column | Unit | Meaning |
|---|---|---|
| `series` |  | as in main |
| `count` | transfers | in the time range |

### phases

**How long did tasks wait, run, and hold on for their result?** Every attempt that ended in the time range counts once in each phase that it reached. Waits count when they end. Recovery tasks are left out, unless the filter names a kind.

Reads `attempts`, `waits`, `tasks`. Filters `kind`, `category`, `host`, `worker`, `result`, `reason`.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `phase` |  | waiting, sent, execution, retrieval |
| `n` | count | values |
| `sum` | s | all values together |
| `p50` | s | median |
| `p90` | s | 90th percentile |
| `p99` | s | 99th percentile |
| `max` | s | largest |
| `min` | s | smallest |

### progress

**How far was the workflow?** Workflow tasks by the moment of their end, added up. The times are those of the ends, and steps of equal length when there are more of them.

Reads `tasks`. Filters `category`.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `time` | s | moment |
| `success` | tasks | had succeeded then |
| `failed` | tasks | had failed then |
| `cancelled` | tasks | had ended with no result taken then |

Table `marks`

| Column | Unit | Meaning |
|---|---|---|
| `share` | fraction | part of all tasks |
| `time` | s | when this part had ended with success, null when it never did |

### queue_ends

**When did tasks end in the queue, while no worker had them?** Tasks that ended in the time range without being sent, or without being sent again.

Reads `waits`, `tasks`. Filters `kind`, `category`.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `start` | s | start of the step |
| `end` | s | end of the step |
| `series` |  | how the task ended, as failed or cancelled |
| `count` | tasks | in this step |

Table `totals`

| Column | Unit | Meaning |
|---|---|---|
| `series` |  | as in main |
| `count` | tasks | in the time range |

### reconnects

**Which workers connect again and again?** Workers with a connection that was open in the time range, with those connections. A worker is one process, which keeps its id when it connects again.

Reads `sessions`, `workers`. Filters `host`, `worker`.

| Parameter | Default | Meaning |
|---|---|---|
| `rows` | `50` | rows of the table main, the workers with the most connections first |

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `worker` | id | workers.worker |
| `host` |  | machine |
| `sessions` | sessions | connections |
| `lost` | sessions | that were lost |
| `closed` | sessions | that the manager closed by a rule |
| `stopped` | sessions | whose worker stopped at a limit or a signal |
| `unknown` | sessions | that ended while the log does not say how |
| `attempts` | attempts | sent to it |
| `stayed_p50_s` | s | median length of its connections |
| `away_p50_s` | s | median time until it was back |
| `connected` | fraction | part of the time from its first to its last moment with a connection |
| `first_line` | line | line of its first connection |

Table `whole`

| Column | Unit | Meaning |
|---|---|---|
| `workers` | workers | worker processes |
| `again` | workers | of these, with more than one connection |
| `sessions` | sessions | connections |
| `lost` | sessions | that were lost |
| `closed` | sessions | that the manager closed by a rule |
| `stopped` | sessions | whose worker stopped at a limit or a signal |
| `unknown` | sessions | that ended while the log does not say how |
| `most` | sessions | most connections of one worker |
| `stayed_p50_s` | s | median length of a connection |
| `away_p50_s` | s | median time until a worker was back |

### recovery

**How much core time went into recovery tasks, which make lost files again?** Recovery tasks by their submission. A wave ends when no recovery task is submitted for 60 s. The time range picks the waves that begin in it.

Reads `tasks`, `attempts`, `sessions`, `core_ledger`. No filters.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `wave` |  | number of the wave |
| `start` | s | first submission |
| `end` | s | end of the last of its tasks, or of the run |
| `tasks` | tasks | submitted |
| `done` | tasks | ended with success |
| `attempts` | attempts | sent |
| `failed` | attempts | of these, failed |
| `core_s` | core s | held by its attempts |
| `workers_lost` | sessions | connections that ended in the 60 s before the first submission |
| `hosts` |  | their machines, at most three |
| `first_line` | line | line of the first submission |

Table `whole`

| Column | Unit | Meaning |
|---|---|---|
| `waves` | waves | that begin in the time range |
| `tasks` | tasks | submitted |
| `done` | tasks | ended with success |
| `attempts` | attempts | sent |
| `failed` | attempts | of these, failed |
| `core_s` | core s | held by its attempts |
| `share` | fraction | part of the core time of the whole run |

### resources

**What did the workers offer, and what did the attempts get of it?** Resources over time, for connections and for attempts inside the time range. An attempt has its share from its dispatch until its end.

Reads `sessions`, `attempts`, `tasks`, `core_ledger`, `cluster`. Filters `host`, `worker`.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `resource` |  | cores, memory, disk, GPUs |
| `unit` |  | cores, bytes or GPUs |
| `offered` | unit | mean over the time |
| `given` | unit | mean over the time, null when the log does not say it |
| `share` | fraction | given over offered |
| `most` | unit | most offered at once |
| `sessions` | sessions | connections that had some |
| `attempts` | attempts | that were given some |

Table `never`

| Column | Unit | Meaning |
|---|---|---|
| `sessions` | sessions | connections that never got a task or a library |
| `of` | sessions | all connections |
| `core_s` | core s | their core time |
| `share` | fraction | part of all connected core time |
| `stayed_p50_s` | s | median length of these connections |
| `first_line` | line | line of the first of them |

### routes

**How much data went which way?** Transfers by their end. Files that a task writes at its worker are no transfer.

Reads `transfers`. Filters `host`, `worker`.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `route` |  | manager to worker, worker to worker, url to worker, worker to manager |
| `purpose` |  | needed, extra copy, result, stdout, checkpoint |
| `transfers` | transfers | ended |
| `ok` | transfers | that worked |
| `failed` | transfers | that failed or whose worker left |
| `bytes` | bytes | of those that worked |
| `seconds` | s | time of those from the start of the fetch to its end, all added |
| `p50_speed` | bytes/s | median speed of those that took at least 1 ms |
| `p10_speed` | bytes/s | a tenth of these had less |
| `waited_p50_s` | s | median time from the request to the start of the fetch, null for a transfer of the manager, which begins at once |
| `waited_max_s` | s | longest of these times |
| `took_p50_s` | s | median time from the start of the fetch to its end, with the time to connect |
| `took_max_s` | s | longest |

### task_graph

**Which tasks give files to which, around one task?** A task and those that are the fewest steps away from it in its group, in the whole run. The time range has no effect.

Reads `tasks`, `files`, `task_files`, `attempts`. No filters.

| Parameter | Default | Meaning |
|---|---|---|
| `task` | `None` | the task in the middle, and the first one of the largest group when none is given |
| `most` | `16` | tasks at most |

Table `nodes`

| Column | Unit | Meaning |
|---|---|---|
| `task` | id | tasks.task |
| `category` |  | category, null for a task that was never sent |
| `result` |  | success, failed, cancelled, or null for a task without an end |
| `failed_attempts` | attempts | without success |
| `recoveries` | tasks | recovery tasks that made its files again |
| `ran_s` | s | how long its attempt with success ran, null when there is none |
| `steps` |  | from the task in the middle |

Table `edges`

| Column | Unit | Meaning |
|---|---|---|
| `source` | id | task that made the files |
| `target` | id | task that reads them |
| `files` | files | different files |
| `bytes` | bytes | their size |
| `name` |  | name of the first of them |
| `waited_s` | s | from the first copy of the last of them to the dispatch of the first attempt that read them, null when one of the two is not known |

Table `whole`

| Column | Unit | Meaning |
|---|---|---|
| `task` | id | the task in the middle, null when the workflow has no such task |
| `group` |  | its group as in task_links |
| `tasks` | tasks | in the group |

### task_links

**How many other tasks does each task depend on, how many depend on it, and which ones hang together?** Workflow tasks of the whole run, where each other task counts once however many files it gives. Two tasks are in one group when files lead from one to the other, over as many tasks as it takes. The time range has no effect.

Reads `tasks`, `files`, `task_files`. No filters.

| Parameter | Default | Meaning |
|---|---|---|
| `most` | `8000` | rows at most in order for each direction |

Table `summary`

| Column | Unit | Meaning |
|---|---|---|
| `direction` |  | before for the other tasks that made a file which the task reads, after for the other tasks that read a file which the task made |
| `n` | count | values |
| `sum` | same | all values together |
| `p50` | same | median |
| `p90` | same | 90th percentile |
| `p99` | same | 99th percentile |
| `max` | same | largest |
| `min` | same | smallest |

Table `bars`

| Column | Unit | Meaning |
|---|---|---|
| `direction` |  | as in summary |
| `low` | same | lower edge of the bar, null for values of 0 or less |
| `high` | same | upper edge of the bar |
| `count` | count | values from low up to high |

Table `order`

| Column | Unit | Meaning |
|---|---|---|
| `direction` |  | as in summary |
| `place` |  | place in the order, from 0, of the first value of the row |
| `count` | values | in the row |
| `low` | same | the smallest of them |
| `p50` | same | their median |
| `high` | same | the largest of them |
| `number` | id | task or file with the largest one |
| `try` |  | its attempt, null where the value belongs to no attempt |

Table `sizes`

| Column | Unit | Meaning |
|---|---|---|
| `tasks` | tasks | in a group |
| `groups` | groups | of this size |

Table `groups`

| Column | Unit | Meaning |
|---|---|---|
| `group` |  | number, 1 for the largest |
| `tasks` | tasks | in it |
| `files` | files | that one of its tasks made and another one reads |
| `succeeded` | tasks | with success |
| `failed_attempts` | attempts | without success |
| `created` | s | first submission |
| `done` | s | last end of a task, null when none ended |
| `task` | id | its task that was submitted first |

Table `whole`

| Column | Unit | Meaning |
|---|---|---|
| `groups` | groups | all of them |
| `alone` | tasks | that share no file with another task |

### throughput

**When did data move, and how fast?** Bytes of transfers that worked, spread evenly from their start to their end.

Reads `transfers`. Filters `host`, `worker`.

| Parameter | Default | Meaning |
|---|---|---|
| `by` | `'route'` | route for one line for each route, purpose for one line for each route and purpose |

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `start` | s | start of the step |
| `end` | s | end of the step |
| `series` |  | route, and its purpose behind a comma when the parameter by says so |
| `rate` | bytes/s | mean over the step |
| `bytes` | bytes | in the step |

Table `whole`

| Column | Unit | Meaning |
|---|---|---|
| `series` |  | as in main |
| `bytes` | bytes | in the time range |
| `most` | bytes/s | highest rate of a step |

### transfers_open

**How many transfers were under way, and did they queue?** Transfers to workers from other workers and from urls, from the request of the manager to its answer, as the mean over each step with the lowest and highest value.

Reads `transfers`. Filters `host`, `worker`.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `start` | s | start of the step |
| `end` | s | end of the step |
| `series` |  | moving from the start of the fetch to its end, waiting when it was asked for and had not begun, fails for the whole time of one that failed or whose worker left, all for these three together |
| `mean` | transfers | mean over time |
| `low` | transfers | lowest value |
| `high` | transfers | highest value |

Table `whole`

| Column | Unit | Meaning |
|---|---|---|
| `series` |  | moving from the start of the fetch to its end, waiting when it was asked for and had not begun, fails for the whole time of one that failed or whose worker left, all for these three together |
| `mean` | transfers | mean over time in the time range |
| `low` | transfers | lowest value in the time range |
| `high` | transfers | highest value in the time range |

### tries

**How often were tasks tried?** Workflow tasks that ended in the time range, or had no end when the log ended, with all of their attempts.

Reads `tasks`, `attempts`. Filters `category`, `host`, `worker`, `reason`.

| Parameter | Default | Meaning |
|---|---|---|
| `most` | `10` | rows of the list of tasks that were tried most |

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `attempts` | attempts | times a task was sent |
| `tasks` | tasks | with this many attempts |

Table `most`

| Column | Unit | Meaning |
|---|---|---|
| `task` | id | tasks.task |
| `category` |  | category |
| `attempts` | attempts | times it was sent |
| `failed` | attempts | of these, failed |
| `result` |  | how it ended |
| `lost_s` | s | time in failed attempts |
| `attempt` | id | attempts.attempt, its last one |

### wait_states

**What was the state of the run while tasks waited, and how long did they wait?** Waits of workflow tasks by the moment they ended, each with all of its length. Recovery tasks are in the table of all waits alone, unless the filter names a kind.

Reads `waits`. Filters `kind`, `category`.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `state` |  | no worker when none was connected, all in use when no connected worker had a free core, some free when one had, no wait for the waits of 0 s |
| `seconds` | task s | queue time with this state |
| `share` | fraction | part of the whole queue time |
| `waits` | waits | where it is the longest state |

Table `whole`

| Column | Unit | Meaning |
|---|---|---|
| `kind` |  | workflow or recovery |
| `waits` | waits | that ended |
| `p50_s` | s | median length |
| `mean_s` | s | mean length |

### worker_map

**What was at each worker?** One quantity for each worker in each step, for attempts of workflow and recovery tasks. The rows are in the order of the first connection, which does not change with the time range. A row has no cell for a step in which it was not connected. A transfer counts from the start of the fetch, or from its request when the log has no start, to its end.

Reads `attempts`, `transfers`, `replicas`, `sessions`. Filters `host`, `worker`.

| Parameter | Default | Meaning |
|---|---|---|
| `what` | `'running'` | running in attempts is the attempts that ran there, retrieval in attempts is the finished attempts whose result the manager had not taken, incoming in transfers is the transfers to the worker, outgoing in transfers is the transfers from the worker, cached in bytes is the size of the copies in its cache |
| `most` | `300` | rows. With more workers than that, neighbours share a row |

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `row` |  | rows.row |
| `bucket` |  | times.bucket |
| `mean` | same | mean over the step, for all workers of the row together |
| `high` | same | highest value in the step |

Table `times`

| Column | Unit | Meaning |
|---|---|---|
| `bucket` |  | number |
| `start` | s | start of the step |
| `end` | s | end of the step |

Table `rows`

| Column | Unit | Meaning |
|---|---|---|
| `row` |  | number from the top |
| `workers` | workers | in this row |
| `first` | id | workers.worker, or the first of them |
| `last` | id | the last of them |
| `host` |  | machine of the first one |
| `sessions` | sessions | connections in the whole run |

Table `whole`

| Column | Unit | Meaning |
|---|---|---|
| `mean` | same | largest mean of a cell |
| `high` | same | highest value of a cell |

### workers_connected

**How many workers were connected?** Connections, as the mean over each step with the lowest and highest value.

Reads `sessions`. Filters `host`, `worker`.

Table `main`

| Column | Unit | Meaning |
|---|---|---|
| `start` | s | start of the step |
| `end` | s | end of the step |
| `series` |  | connected |
| `mean` | sessions | mean over time |
| `low` | sessions | lowest value |
| `high` | sessions | highest value |

Table `whole`

| Column | Unit | Meaning |
|---|---|---|
| `series` |  | connected |
| `mean` | sessions | mean over time in the time range |
| `low` | sessions | lowest value in the time range |
| `high` | sessions | highest value in the time range |

## Conclusions

`insights` has one row for each rule that found something, `outlook` has the headline, and
`critical_path` has the chain of steps before the end. A rule stays silent when its evidence is thin, so an empty table
means that nothing stands out. The costs of two rules can overlap and must not be added. A rule names the page to open, the table with the
rows it is about, and a filter for them. The filter names columns of that table, which are not always filters of a metric.

| Rule | What it finds |
|---|---|
| `peer_transfers_fail` | Transfers between different addresses that failed. |
| `checkpoints_fail` | Requests for a checkpoint that failed. |
| `workers_gone_at_once` | Moments when at least half of the workers were gone at once while tasks were left. |
| `workers_lost` | Worker connections that were lost. |
| `workers_reconnect` | Workers that connected again and again. |
| `cores_idle` | Connected cores that were idle. |
| `long_tail` | The time that the last 10% of the tasks took. |
| `files_lost` | Recovery tasks, which make files that no worker has any more. |
| `libraries_do_not_start` | Libraries that ended without a start in the log. |
| `slow_machines` | Machines where tasks took at least twice the mean of their category. |
| `slow_sources` | Machines that sent files with less than a tenth of the median speed. |
| `workers_unused` | Connections that never got a task. |
| `gpus_unused` | GPUs that no task asked for. |
| `results_wait` | Finished attempts whose result the manager had not taken yet. |
| `tasks_too_big` | What the manager wrote about tasks that fit no connected worker. |
| `tasks_fail` | Tasks that failed. |
| `no_success_at_the_end` | The time after the last task that succeeded, while tasks were left. |
| `tasks_end_in_the_queue` | Tasks that ended in the queue, while no worker had them. |
| `log_incomplete` | Parts of the log that are missing, not known, or do not fit together. |

## Commands

| Command | What it does |
|---|---|
| `vine_report --debug-logs PATH [PATH ...]` | Shows the pages of every log at or below the paths |
| `vine_report --debug-logs PATH [PATH ...] --parse` | Parses every log at or below the paths. `--again` parses also what has a result. Returns 1 when a log did not work and says why |
| `vine_report --debug-logs PATH [PATH ...] --summary` | Prints the conclusions and the main numbers of every log at or below the paths. Returns 1 when a log cannot be opened |
| `vine_report --debug-logs PATH [PATH ...] --export` | Writes figures, or their numbers and whole lists as csv files. Returns 1 when there is no log, when something could not be made, or when a figure that was named has nothing to show, and 2 when the call is wrong. A figure named without its choice needs only one of its choices, and without `-f` a figure with nothing to show leaves the code at 0 |

A log that several paths lead to counts once. A call without `--debug-logs` ends with 2 and shows the right command. A path that does not exist ends each command with 1 before any work. Ctrl C ends it with 130, and nothing that is half done stays.

## The csv files of `--export`

The last columns `of_run`, `of_range` and `of_filter` say in each row what the file is about. A filter that the numbers do not follow is not
in them and not in the name of the file. In the files of the timeline and of the figures
over time the words are those of the legend. The others and the lists have the words of the tables, which `--where` takes, and it takes the words of the pages too.

In the file of the timeline a row is one state of some cores, from `start_s` to `end_s` as the log has them. `reaches_out` is `before`,
`after` or `before and after` when the row goes over the edge of the range that was chosen, and `core_s_in_range` is only the core time inside. The page
counts the attempts that ended in the range, which are those whose row does not reach out after it. A list is never called
as a figure, so the list `waits` is in `list-waits.csv`.
