# How to change the program

[BUILD_DEPLOY_GUIDE.md](../BUILD_DEPLOY_GUIDE.md) says how to install the program for work on the code. This page says
how the code is built, and it has a complete example for a new message, a new column, a new metric and a new finding.

## The way of a line

A line has the time, the process, and then a message like this one.

```
rx from node010 (10.0.0.11:9000): info temperature 93.0
```

1. `grammar` knows the text of every message. It reads the log into one table for each kind of message.
2. `facts` makes the fact tables from these, for example one row for each task or each connection of a worker.
3. `metrics` makes the numbers of the charts from the fact tables, for a part of the run that the user picks.
4. `insights` looks for what is unusual in the fact tables. What a rule finds is called a finding.
5. `parse.py` writes the tables to Parquet files, and `store.py` finds and opens them the next time.
6. `server`, `export.py` and `summary.py` show all this to people.

Two rules hold everywhere. Everything comes from the debug log, and `facts/performance.py` is the one exception.
A value that the log does not say is null and never 0.

That file reads the log `performance` beside the debug log, for the time of the manager. It is strict and raises with the
reason when it cannot use the file. Only `read_performance` in `store.py` catches this, and then the run has no card and
no figure of it and nothing is said. The file is small, so it is read each time and its table is not kept with the results.
`Parsed.version` changes when it grows, and the pages open the run again.

A parsed log is a snapshot. Only the bytes that were there at the start of the parse are read, and `meta.json` has the size
of each file and a hash of its two edges up to there. So a log that has grown still fits its result, and only its first
part is used. The pages take a new snapshot when they are opened again, and a page that is open stays on its own. A result
that a newer one has replaced stays for an hour, and the next parse after that removes it.

## The layers

Each part imports only from itself and from the parts below it. `tests/test_layers.py` fails when one does not. A new
file at the top of the package needs a place in the list there, and in `CODE` of `store.py` when it has a part in making
the tables.

| Part | What it does |
|---|---|
| `cli.py`, `server`, `export.py`, `figures`, `summary.py`, `compare.py` | what people see |
| `store.py` | parses a log once, keeps the tables and opens them again |
| `parse.py` | makes the tables of a log and writes them into a folder |
| `first_answers.py` | makes the answers for the first screens while a large log is parsed |
| `insights` | finds what stands out |
| `metrics` | the numbers of every chart |
| `lists.py` | the rows of a list with a filter, a search and an order, for the pages, the findings and the csv files |
| `facts` | the tables, `docs/contract.md` lists them |
| `grammar` | knows each message of the log |
| `stages.py` | runs functions as soon as everything is there that they need |
| `pool.py`, `memory.py`, `threads.py` | threads, and how much memory and how many cores there are |
| `cache.py`, `failures.py` | keeps results for the next question, and catches the error of one part |
| `arrays.py`, `grouped_rows.py`, `formatting.py`, `colours.py`, `compiled.py` | small tools |

## An example from the log to the page

Think of a new TaskVine in which a worker tells the manager how hot its machine is. The manager writes this line.

```
rx from node010 (10.0.0.11:9000): info temperature 93.0
```

We want the highest temperature of each connection in a table, a metric that shows it for each machine, and a finding
when a machine got hotter than 90 degrees. The four steps build on each other. Each one ends with a command that shows
whether it worked.

### Step 1, a new message

All messages stand in `taskvine_report/grammar/messages.py`. The top of the file explains how a rule is written. Add one
line next to the other messages that begin with `info`.

```python
rule("temperature", "rx", "info temperature {celsius:f}", celsius="sessions.hottest")
```

* `"temperature"` is the kind, which is the name of the table that these messages go to.
* `"rx"` says that the text comes after `rx from HOST (ADDRESS): `. The number of the connection comes with it.
* `{celsius:f}` is a field with a decimal number.
* `celsius="sessions.hottest"` says where the field ends up, which is the column `hottest` of the table `sessions`. We
  make it in step 2.

A field that is of no use still gets a word. `celsius="- nobody needs it"` gives a reason, and `celsius="= hello"` says
that the message `hello` has the same. Such fields are not stored.

The scanner in C and the one in Python both read this list, so there is nothing to change in C and nothing to compile.

```
python -m pytest -q tests/test_grammar.py
```

Now one test fails, `test_every_fact_has_a_column`. It says that there is no column `sessions.hottest` yet. The other
tests in the file make sure that no rule hides another one and that both scanners read the same.

To see the messages, write a small log with `tests/simulate.py` and print the table.

```python
import pathlib
import tempfile

from taskvine_report.grammar import log_files, scan
from tests.simulate import Log

log = Log()                           # begins with the first lines of a manager
worker = log.join(1)                  # a worker connects after 1 second
log.say(2, f"rx from {worker}: info temperature 93.0")
run = log.write(pathlib.Path(tempfile.mkdtemp()), 20)    # the manager ends after 20 seconds
print(scan(log_files(run / "vine-logs" / "debug")).table("temperature"))
```

### Step 2, a new column

First describe the column in `taskvine_report/facts/schema.py`, in the table `sessions`. The top of the file lists the
types.

```python
        "hottest": ("float", "highest temperature that the worker said, in degrees Celsius"),
```

The table is made in `taskvine_report/facts/sessions.py`. Write a function that makes the values, with one row for each
connection.

```python
def temperatures(log):
    """The highest temperature that each worker said with "info temperature"."""
    return log.rows("temperature").group_by("session").agg(hottest=pl.col("celsius").max())
```

Such a function is called a stage. Its name is the name of what it makes, and its parameters are the names of what it
needs. `log.rows("temperature")` has the fields of the message with `session`, the number of the connection, `line`, and
`t`, the microseconds since the start of the manager.

* A column of the type `time` or `s` holds whole microseconds here, as Int64. Only the finished table has seconds. A stage
  that gives seconds makes numbers that are a million times too small, and a test in `tests/test_facts.py` finds it.
* A value that the log does not say is null. The sum of nulls is 0 in Polars, so call `drop_nulls` before a sum.
* A column that a stage makes and the schema does not name is left out without a word, since stages have many columns only
  for each other. When yours is missing in the table, look for it in the schema first.

The stage `sessions` in the same file makes the whole table. Give it the new parameter `temperatures`, before those with
a default, and join it like the others.

```python
def sessions(
    log,
    connections,
    temperatures,
    clock_errors=NO_ERRORS,
    ...
    for other in (
        temperatures,
        clock_errors.rename({"clock_error": "clock_error_s"}),
        ...
```

At last add `sessions.temperatures` to the list `STAGES` in `taskvine_report/facts/tables.py`. The place in the list does
not matter, since the parameters say what has to run first.

Every new number needs a test. Put this into the new file `tests/test_temperatures.py`.

```python
"""How hot the machines got."""

from taskvine_report.facts import read_facts
from tests.simulate import Log


def two_machines(folder):
    """The fact tables of a run with a cold and a hot machine."""
    log = Log()
    cold, hot = log.join(1, 0), log.join(1, 1)
    for t, worker, celsius in ((2, cold, 55.5), (3, hot, 93.0), (4, hot, 71.0)):
        log.say(t, f"rx from {worker}: info temperature {celsius}")
    log.run(5, 10, 1, cold)           # task 1 runs for 10 seconds
    (facts,) = read_facts(log.write(folder, 20))
    return facts


def test_the_highest_one_counts(tmp_path):
    facts = two_machines(tmp_path)
    assert facts["sessions"]["hottest"].to_list() == [55.5, 93.0]
    assert facts["checks"]["ok"].all()
```

`docs/contract.md` is written from the code, so make it again.

```
python scripts/write_contract.py
python -m pytest -q tests/test_temperatures.py tests/test_grammar.py tests/test_contract.py tests/test_facts.py
```

All of these pass now. A list in Log Records shows only the columns that it names, and `docs/pages.md` says how to add
one there.

### Step 3, a new metric

A metric is a function in one of the files of `taskvine_report/metrics` with the decorator `metric` before it. Add this
at the end of `workers.py`, which has all that it needs.

```python
@metric(
    "How hot did the machines get?",
    "Connections open in the window, each with the highest temperature that its worker said in all of its time.",
    ("sessions",),
    {
        "main": {
            "host": ("", "machine"),
            "sessions": ("sessions", "connections that said a temperature"),
            "hottest": ("°C", "highest temperature"),
        }
    },
    filters=("host",),
)
def temperatures(result, facts, a, b):
    rows = overlapping(facts["sessions"], a, b, "connected", "end").drop_nulls("hottest")
    result.tables["main"] = (
        rows.group_by("host")
        .agg(sessions=pl.len().cast(pl.Int64), hottest=pl.col("hottest").max())
        .sort("hottest", "host", descending=[True, False])
    )
    result.counted = result.total = len(rows)
```

The decorator takes, one after the other,

1. the question that the metric answers,
2. what is counted, and what the window does to it,
3. the fact tables that it reads. The function gets only these and `run`.
4. its tables with the unit and the meaning of every column. The function has to make exactly these columns.

`filters` has the names of filters that it obeys, which stand in `FILTERS` of `metrics/core.py`. They are applied before
the function runs, so there is nothing to do for them. `params` has more parameters as `{name: (default, meaning)}`.

`a` and `b` are the window in seconds. `metrics/core.py` has `overlapping` for things that last, `inside` for events, and
more tools for lines over time. The order of the rows must not depend on chance, so sort them, and by a second column when
the first one can have equal values.

`result.counted` is how many things the tables show, and `result.total` how many there are.

Some conventions hold for all metrics.

* Recovery tasks are never mixed with those of the workflow. A metric about tasks or attempts calls `workflow_rows` of
  `metrics/tasks.py`, which leaves them out unless the filter names a kind.
* An attempt that has no end yet has null in `end`. Fill it with the length of the run when the window should count it.
* When the numbers of two windows side by side add up to those of both together, add the metric to `SUMS` in
  `tests/test_metrics.py`. That holds for things that are counted once, at their end for example. It does not hold here,
  since a connection can be open in both windows.

Add to the test file, with `from taskvine_report.metrics import compute` at the top.

```python
def test_the_hottest_machine_stands_first(tmp_path):
    rows = compute(two_machines(tmp_path), "temperatures").tables["main"].rows()
    assert rows == [("node001.example.test", 1, 93.0), ("node000.example.test", 1, 55.5)]
```

```
python scripts/write_contract.py
python -m pytest -q tests/test_temperatures.py tests/test_contract.py tests/test_metrics.py
```

`tests/test_metrics.py` asks every metric for every log and several windows, so it also finds what goes wrong when there
is no row at all.

The server gives the answer at once, at `/api/v2/runs/<run>/metrics/temperatures`. `docs/pages.md` says how to draw it.
When a card of a page asks for it as the page opens, add `first=AS_IT_IS` to the decorator. Then the answer is made while
a large log is parsed, and the page need not wait. `first=(({"by": "purpose"}, {}),)` does the same for a question with a
parameter, as a list of pairs of the parameters and the filters. A test in `tests/test_web.py` fails when the pages ask
for something else than `first` says.

### Step 4, a new finding

A finding is a fact that stands out, with the lines that show it. A rule in `taskvine_report/insights/rules.py` looks for
it. The top of the file says what a rule returns.

```python
@rule
def machines_hot(s):
    """Machines that got hotter than 90 degrees."""
    most = 90
    hot = compute_without_checks(s.facts, "temperatures").tables["main"].filter(pl.col("hottest") > most)
    if not len(hot):
        return None
    where = {"host": hot["host"].to_list()}
    there = s.facts["sessions"].filter(pl.col("host").is_in(where["host"]))
    return dict(
        title=f"{some(len(hot), 'machine')} got hotter than {most} degrees",
        text=f"The hottest one was {hot['host'][0]} with {hot['hottest'][0]:.0f} degrees.",
        details=[],
        cost_core_s=0.0,
        start=there["connected"].min(),
        end=there["end"].max(),
        lines=lines(there, "connected_line"),
        page="workers",
        card="hosts",
        table="sessions",
        where=where,
    )
```

* `s` is a `RunNumbers`. `s.facts` has the fact tables, and the other attributes are numbers that several rules need.
* A rule says what the log shows and never why. It gives no advice. A test looks for words that guess or judge.
* `cost_core_s` is the core time that was lost, and 0 when none was. Findings with more of it stand first.
* `page` and `card` say where the reader finds more, and `table` and `where` pick the rows of a list that it is about.
* The first line of the docstring goes into the contract.
* `formatting.py` writes numbers. `some(2, "machine")` gives `2 machines`.

Each rule needs a log for which it speaks and one that looks similar and for which it says nothing. Add both to
`tests/test_insights.py`, the two functions before `SPEAKS` and an entry in `SPEAKS` and in `SILENT`.

```python
def hot_machines(log, highest=93.0):
    end = healthy(log)
    for n in range(2):
        worker = log.join(2, 10 + n)
        log.say(3, f"rx from {worker}: info temperature {highest - n}")
    return end


def warm_machines(log):
    return hot_machines(log, highest=90.0)


SPEAKS = {
    "machines_hot": (
        hot_machines,
        "2 machines got hotter than 90 degrees",
        "The hottest one was node010.example.test with 93 degrees.",
    ),
    ...

SILENT = {
    "machines_hot": warm_machines,
    ...
```

```
python scripts/write_contract.py
python -m pytest -q tests/test_insights.py tests/test_texts.py tests/test_contract.py
```

Then run `ruff format . && ruff check .` and the whole test suite. If the finding should also cover what the tests do not
have, open a real log with `vine_report --debug-logs RUN --parse --again` and look at the result.

## A message about an attempt

The manager also writes messages itself, and many are about one attempt. Think of this one.

```
Task 1 was paused for 2.5 seconds on worker node000.example.test (10.0.0.1:10001)
```

```python
rule("paused", "plain", "Task {task:i} was paused for {seconds:f} seconds on worker {host:_} ({worker:w})",
     task="attempts.paused_s", seconds="attempts.paused_s", host="= hello", worker="= the session of the attempt")
```

* `plain` is for what the manager writes itself. No connection comes with it, so the field `session` is null.
* `w` is the address of a worker. The field `worker` then holds the number of the session, the same as `session`
  elsewhere, and not the number of the worker in the tables.
* `_` is for a field that is matched and not kept.

The line names a task and not an attempt, and a task can have several. The right one is the last that was sent to this
worker before the line. `asof` of `arrays.py` finds it. These are the stages, both in `facts/attempts.py`.

```python
def pauses(log, raw_attempts):
    """Each "was paused" with its attempt, or null when the task was not sent to this worker before."""
    said = log.rows("paused").select(
        "task", "line", session="worker", paused_s=(pl.col("seconds") * 1_000_000).round().cast(pl.Int64)
    )
    sent = raw_attempts.select("task", "session", "attempt", line="dispatched_line")
    return asof(said, sent, ["task", "session"])


def attempts(timed_attempts, pauses):
    """The table of the attempts."""
    paused = pauses.drop_nulls(["attempt", "paused_s"]).group_by("attempt").agg(pl.col("paused_s").sum())
    found = timed_attempts.join(paused, "attempt", "left", maintain_order="left")
    return found.rename({"memory": "memory_mb", "disk": "disk_mb", "sandbox": "sandbox_mb"})
```

The attempts are made in three stages. `raw_attempts` has one row for each time that a task was sent, with its lines and
the times of the manager, so this is the one to find an attempt with. `timed_attempts` adds when it ran, with the clocks of
the workers set right. `attempts` is the table. A new column that no other stage needs goes there.

Then `attempts.pauses` goes into `STAGES`, and the column into the table `attempts` of the schema.

```python
        "paused_s": ("s", "time that it was paused, all pauses together, null when the log has no pause of it"),
```

The test is `tests/test_pauses.py`.

```python
"""How long attempts were paused."""

from taskvine_report.facts import read_facts
from tests.simulate import Log


def test_a_pause_belongs_to_the_attempt_at_its_worker(tmp_path):
    log = Log()
    first, second = log.join(1, 0), log.join(1, 1)
    log.submit(1, 1)
    log.send(2, 1, first)                           # task 1 goes to the first worker, which is lost
    log.say(3, f"Task 1 was paused for 2.5 seconds on worker {first}")
    log.say(6, f"Task 1 was paused for 1 seconds on worker {first}")
    log.leave(8, first, "lost")
    log.back(8, 1)
    log.send(9, 1, second)                          # and then to the second one, without a pause
    log.done(9, 15, 1, second)
    (facts,) = read_facts(log.write(tmp_path, 20))
    assert facts["attempts"]["paused_s"].to_list() == [3.5, None]
```

`finished` and `end` of an attempt are two moments. It is finished when the worker says so, and it ends when the manager
has the result or gives it up.

## Checks

A check compares numbers that have to agree. When it does not hold, the pages say so, and every metric that reads the
tables in question gets a mark. The checks stand in `taskvine_report/facts/checks.py`, each as one function.

```python
@check("temperatures are possible", "sessions")
def possible_temperatures(sessions):
    """No machine is colder than 50 degrees below zero.  Otherwise the line is damaged."""
    wrong = wrong_rows(sessions, pl.col("hottest") < -50)
    return not wrong, f"{wrong} connections with a temperature that cannot be"
```

* The first text is the rule in words, and the second one names the tables whose numbers can be wrong without it.
* The function asks for what it needs by the names of its parameters. These are the names of tables, `log`, `facts` for
  all tables, and the fields of `Evidence`.
* It returns whether the rule holds, and what was found.
* The docstring says what it means when the rule does not hold.

Add a good and a bad case to `test_a_rule_about_the_tables` in `tests/test_checks.py`.

Lines that do not fit are collected in two places. `facts/misfits.py` has lines that are wrong in themselves, like a
text of another length than the message says. `facts/unmatched.py` has good lines about an attempt whose partners are
missing, like a result of a task that was not running. A new rule there is one function that gives the lines, an entry
in `unmatched`, and the words for it in `UNMATCHED_WORDS` of `checks.py`. `MOST` in `facts/log.py` has the largest
number that a field can have. A larger one becomes null, and a check names the line.

## Stages

`taskvine_report/facts/tables.py` has the list of stages for the fact tables. The class `Plan` in `stages.py` finds the
order and runs stages at the same time where it can.

* The parameter `log` is the part of the log that one manager wrote. One file can have several.
* A stage reads what it gets and changes nothing, since others read the same tables at the same time. A corrected table
  is a new stage with a new name, as `raw_attempts` and `timed_attempts` are.
* A stage with the name of a table in `facts/schema.py` makes this table. It can have more columns than the schema says.
  Between the stages times are whole microseconds, a session has its number in the log, and a text can be the number of a
  word. `log.word("name")` turns such a number into text. A final stage, which exists for each table, gives it the form
  that the schema describes.
* A parameter with a default is something that the stage can do without. It takes the default when the other stage could
  not be made.
* A name that no stage makes, two stages with one name, and stages that wait for each other end the program when it
  starts, with the names.
* A stage that fails is made again without rows, and the check that every part of the tables was made names it.
* `arrays.py` has tools for arrays that are looked up by number, and `grouped_rows.py` has expressions for rows of a group
  that stand together.

The answers for the first screens are stages of a second plan in `first_answers.py`. They begin as soon as the tables are
there that they need.

## The scanner in C

`grammar/c` has the scanner. `scan.h` lists its files and has all structures, and the files follow the way of a line.
`grammar/reference.py` does the same in Python, with functions of the same names, and it is used where nothing was
compiled. Every change goes into both. `_rows.c` has a few loops over arrays, and each of these has another way in Python
too.

After a change build it with `pip install -e .`, or with `python setup.py build_ext --inplace` when nothing should be
installed. Then compare the two scanners on damaged logs.

```
python -m pytest -q tests/test_grammar.py tests/test_native.py
python -m tests.fuzz 5000 9000 --scan
```

An error in the use of memory shows itself under valgrind, with `PYTHONMALLOC=malloc valgrind python` and a script that
scans a few damaged logs.

## Did a result change

Save what the program makes before a change, and compare after it. Both take about half a minute.

```
python -m tests.frozen save /tmp/before
python -m tests.frozen compare /tmp/before
```

It reads all logs of `tests/logs.py` and 200 damaged ones, and compares every table row by row and some hundred answers of
the server for each run. The last line says how many differences there are. When a change should only move rows, add
`--any-order`. For two parsed run directories of a large log there is `python -m tests.frozen runs OLD NEW`.

A log that was parsed before is parsed again when it is opened after one of the files in `CODE` of `store.py` changed, or after the parts
in C were built from other sources.

## Damaged logs

A log can be cut, and lines can be lost, damaged or mixed. These rules hold.

* A bad line costs only itself. It does not take the lines after it with it.
* Nothing is lost without a word. A check says how many lines did not fit, and where.
* A state or a reason that nobody knows stays as the log has it.
* A part that fails does not hide the others.

`python -m tests.fuzz 5000 6000` damages logs with the seeds 5000 to 5999 and looks whether this holds. It prints each
seed for which it does not, and the same seed always gives the same log.

It also prints some seeds as silent, where a task looks different and no check says so. For these kinds of damage the log
that is left could be the log of another run, so nothing can be said.

* Two lines changed places, and both orders are possible.
* A number became another possible number, for example the cores or the end time that a task asks for, or a time.
* The command or the category of a task became another text, or the line after it was joined to it.
* The name of a state became the one of another state that can come at this place.
* The line is lost that says that an output is missing, or that a task does not match any library.
* One of the last lines about a task is lost near the end of the log, where a manager could have stopped.
* The last "done in" of a worker is lost, since no later one shows the gap.
* A line lost its time stamp and stands behind a message that ends in free text. Then it counts as a part of this text.
