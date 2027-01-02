#!/usr/bin/env python3
"""Writes docs/contract.md from the code, so that it is never out of date.  A test compares the two."""

import inspect
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from taskvine_report.facts import read_facts  # noqa: E402
from taskvine_report.facts.schema import BESIDE, KINDS, PURPOSES, REASONS, RESULTS, ROUTES, STATES, TABLES  # noqa: E402
from taskvine_report.grammar.messages import RULES as MESSAGES  # noqa: E402
from taskvine_report.insights import RULES, derive  # noqa: E402
from taskvine_report.metrics import FILTERS, METRICS  # noqa: E402
from taskvine_report.metrics.core import MOST_BUCKETS, WIDTHS  # noqa: E402

SAMPLE = ROOT / "tests" / "fixtures" / "producer-logs" / "fork-lose-worker"

HEAD = """# The data contract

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
| `Parsed.version` | Changes with the folder, the performance log, which is read each time and not kept in the results, and the code of this program. |
| `Parsed.lines(first, last)` | The lines that the log had when it was parsed, also when it has grown since. Raises `LogError` when the log is gone or is another one. |

The results are in `RUN/.vine-report/KEY/`, beside `vine-logs` and never in it. `meta.json` and `lines.json` stand in
`KEY`, and `KEY/0/` has one Parquet file for each table of the first run. A result gets its name when it is complete.
One that a newer one has replaced stays for an hour, so that a reader can finish. `failed.json` beside the
folders has the `error` of the last parse that did not work.

## Time, units, and missing values

* Time 0 is the start of the manager, `run.start_epoch`. A moment is a number of seconds since then. The local time of
  the log is `start_epoch + utc_offset_s + t`.
* Bytes are bytes. Memory and disk of workers and tasks are in MB, as TaskVine writes them.
* A null means that the log does not say it. It never stands for 0.
* A line is a number that `Parsed.lines` takes.
* Core seconds are the length of a row times its cores.

"""


def cell(text):
    return str(text).replace("|", "\\|").replace("  ", " ")


def rows(header, lines):
    return (
        "\n".join(
            [
                "| " + " | ".join(header) + " |",
                "|" + "---|" * len(header),
                *("| " + " | ".join(map(cell, line)) + " |" for line in lines),
            ]
        )
        + "\n"
    )


def words(names):
    return ", ".join(f"`{n}`" for n in names)


def contract():
    units = {"time": "s since the start", "s": "s", "line": "line", "lines": "list of lines"}
    out = [
        HEAD,
        "## Tables\n",
        rows(("Table", "What a row is"), ((f"[`{n}`](#{n})", about) for n, (about, _) in {**TABLES, **BESIDE}.items())),
        "The type `time` is a moment and `s` is a length of time, both stored as float.\n",
    ]
    for name, (about, columns) in {**TABLES, **BESIDE}.items():
        out += [
            f"### {name}\n",
            about.replace("  ", " ") + "\n",
            rows(
                ("Column", "Type", "Unit", "Meaning"),
                ((f"`{c}`", kind, units.get(kind, ""), text) for c, (kind, text) in columns.items()),
            ),
        ]
    out += [
        "## Words in the tables\n",
        rows(
            ("Where", "Values"),
            (
                ("`result` of tasks and attempts", words(RESULTS)),
                ("`kind` of tasks and attempts", words(KINDS)),
                ("`transfers.route`", words(ROUTES)),
                ("`transfers.purpose`", words(PURPOSES)),
                ("`core_ledger.state`", words(STATES)),
            ),
        ),
        "Reasons of failed attempts and tasks, in `reason`.\n",
        rows(("Reason", "Meaning"), ((f"`{r}`", text) for r, text in REASONS.items())),
    ]
    kinds = sorted({m.kind for m in MESSAGES if any("notices." in use for use in m.use.values())})
    out += [
        "Kinds of notices, in `notices.kind`, together with `unknown` for a line that no rule knows.\n",
        words(kinds) + "\n",
    ]
    sample = derive(read_facts(SAMPLE)[0])
    out += [
        "Checks, in `checks.name`. When one does not hold, the tables that it names cannot be trusted.\n",
        rows(
            ("Check", "Tables"),
            (
                (name, tables or "none, it only says that something was not read")
                for name, tables in sample["checks"].select("name", "tables").iter_rows()
            ),
        ),
    ]

    out += [
        f"""## Metrics

```python
from taskvine_report.metrics import METRICS, compute, sources

result = compute(facts, "core_time", window=(0, 3600), where={{"category": ["fit"]}})
result.tables["main"]               # a polars frame
result.to_dict()                    # plain values for JSON
```

`compute(facts, name, window=None, where=None, **params)` runs one metric. It raises `KeyError` for a name that does not
exist and `ValueError` for a window that ends before it starts and for a filter or parameter that the metric does not have.

`sources(name)` lists the messages of the log that the metric is made from, for the note at each chart.

* **window** is a pair of moments, by default the whole run. It is cut to the run. Events count when they are at or after its
  start and before its end, and the end of the run belongs to the last window. So windows side by side add up.
* **where** is `{{filter: [values]}}`. Rows that match one of the values pass, and all filters have to match.
* **bucket_s** is the width of the buckets. It depends on the length of the window alone and is the smallest of
  {", ".join(f"{w:g}" for w in WIDTHS)} s that gives at most {MOST_BUCKETS} buckets. The edges stand on multiples of it, so the first and the last bucket can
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
| `tables` | For each table `columns` with `name`, `unit`, and `about`, the number of `rows`, and `data` as `{{column: [values]}}` |

Filters.
""",
        rows(("Filter", "Value"), ((f"`{k}`", v) for k, v in FILTERS.items())),
    ]
    for m in sorted(METRICS.values(), key=lambda m: m.name):
        out += [
            f"### {m.name}\n",
            f"**{m.about}** {m.counts}\n".replace("  ", " "),
            f"Reads {words(m.uses)}. " + (f"Filters {words(m.filters)}." if m.filters else "No filters.") + "\n",
        ]
        if m.params:
            out.append(
                rows(
                    ("Parameter", "Default", "Meaning"),
                    ((f"`{p}`", f"`{default!r}`", text) for p, (default, text) in m.params.items()),
                )
            )
        for table, columns in m.tables.items():
            out += [
                f"Table `{table}`\n",
                rows(("Column", "Unit", "Meaning"), ((f"`{c}`", unit, text) for c, (unit, text) in columns.items())),
            ]

    out += [
        """## Conclusions

`insights` has one row for each rule that found something, `outlook` has the headline, and
`critical_path` has the critical path. A rule stays silent when its evidence is thin, so an empty table
means that nothing stands out. The costs of two rules can overlap and must not be added. A rule names the page to open, the table with the
rows it is about, and a filter for them. The filter names columns of that table, which are not always filters of a metric.
""",
        rows(("Rule", "What it finds"), ((f"`{name}`", inspect.getdoc(function)) for name, function in RULES.items())),
        """## Commands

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
""",
    ]
    return "\n".join(out)


if __name__ == "__main__":
    (ROOT / "docs" / "contract.md").write_text(contract())
