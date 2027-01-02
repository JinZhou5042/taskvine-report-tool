"""Holds what the program makes of the small logs against a reference that was saved before.

python -m tests.frozen save FOLDER                 saves the tables and the answers for the pages as the reference
python -m tests.frozen compare FOLDER              makes them again and prints everything that differs
python -m tests.frozen compare FOLDER --any-order  the same, where the rows of a table may stand in another order
python -m tests.frozen runs OLD NEW                compares the tables of two parsed run directories, for large logs

A change that should not change a result has to leave compare without a word.  The logs are those of tests/logs.py, with
every table and with some hundred answers of the server for each run, and 200 logs that tests/fuzz.py has damaged, with
their tables. Some of them are not in the repository, so the reference stays outside of it as well.
"""

import argparse
import concurrent.futures
import gzip
import json
import multiprocessing
import os
import pathlib
import shutil
import sys
import tempfile
import time

PROCESSES = 8
os.environ.setdefault("POLARS_MAX_THREADS", "2")

import polars as pl  # noqa: E402

from taskvine_report.lists import LISTS  # noqa: E402
from taskvine_report.metrics import METRICS  # noqa: E402
from taskvine_report.server import create_app  # noqa: E402
from taskvine_report.store import LogError, open_log  # noqa: E402
from taskvine_report.summary import summary  # noqa: E402

ANSWERS, ERROR = "answers.json.gz", "error.txt"
DAMAGED = range(200)  # seeds of tests/fuzz.py
SEARCHES = ("1", "a")
THINGS = 4  # tasks, workers, files and machines of each run whose details are asked for


# ------------------------------------------------------------------------------------------- what is asked for


def questions(facts):
    """Addresses below a run that touch every metric, every list and every kind of details."""
    length = facts["run"]["duration_s"][0]
    window = f"from={length * 0.3:.3f}&to={length * 0.7:.3f}"
    yield from ("", "/insights", "/timeline", "/lines?first=1&last=20")
    for name, metric in METRICS.items():
        if any(default is None for default, _ in metric.params.values()):
            continue
        yield f"/metrics/{name}"
        yield f"/metrics/{name}?{window}"
        for column in metric.filters:
            for value in some_values(facts, column):
                yield f"/metrics/{name}?where={json.dumps({column: [value]})}"
    for table in LISTS:
        yield f"/tables/{table}?size=1000"
        yield f"/tables/{table}?{window}&ended"
        for search in SEARCHES:
            yield f"/tables/{table}?search={search}"
        for column in facts[table].columns:
            yield f"/tables/{table}?sort=-{column}&size=20"
            yield f"/values/{table}/{column}"
    for kind, table, column in (
        ("task", "tasks", "task"),
        ("worker", "workers", "worker"),
        ("file", "files", "file"),
        ("machine", "workers", "host"),
    ):
        for value in spread(facts[table][column].drop_nulls().unique().sort().to_list()):
            yield f"/details/{kind}/{value}"


def some_values(facts, column):
    """The first two values that a filter can have in this run."""
    table = "workers" if column in ("host", "worker") else "attempts"
    return facts[table][column].drop_nulls().unique().sort().head(2).to_list()


def spread(values):
    """A few values from the whole list."""
    return values[:: max(1, len(values) // THINGS)]


def answers(folder):
    """The answers of the server for all runs of a log, without the place of the log and the version of the parser."""
    app = create_app([str(folder)], "127.0.0.1")
    client, parsed, out = app.test_client(), open_log(folder), {}
    ids = [run["id"] for run in client.get("/api/v2/runs").get_json()["runs"]]
    for number, (name, facts) in enumerate(zip(ids, parsed.runs)):
        for question in questions(facts):
            found = client.get(f"/api/v2/runs/{name}{question}")
            text = found.get_data()
            text = text.hex() if question == "/timeline" else text.decode("utf-8", "replace")
            out[f"{number}{question}"] = f"{found.status_code} " + text.replace(parsed.version, "VERSION").replace(
                parsed.folder.name, "VERSION"
            ).replace(ids[0], "RUN")
        out[f"{number} summary"] = "\n".join(summary(facts, "RUN"))
    out["compare"] = client.get(f"/api/v2/compare?a={ids[0]}&b={ids[-1]}").get_data(as_text=True)
    return out


# ------------------------------------------------------------------------------------------- the reference


def make(log, folder):
    """Parses a log, or the damaged log of a seed, and writes its tables and answers into a folder."""
    folder.mkdir()
    with tempfile.TemporaryDirectory() as place:
        run = pathlib.Path(place) / "run"
        if isinstance(log, int):
            from tests.fuzz import case

            (run / "vine-logs").mkdir(parents=True)
            (run / "vine-logs" / "debug").write_bytes(case(log)[-1])
        else:
            shutil.copytree(log / "vine-logs", run / "vine-logs")
        try:
            parsed = open_log(run)
        except LogError as error:
            (folder / ERROR).write_text(str(error))
            return
        for number in range(len(parsed.runs)):
            shutil.copytree(parsed.folder / str(number), folder / str(number))
        if not isinstance(log, int):
            (folder / ANSWERS).write_bytes(gzip.compress(json.dumps(answers(run)).encode(), 1))


def check(log, reference, any_order):
    """What differs from the reference, as lines of text."""
    with tempfile.TemporaryDirectory() as place:
        new = pathlib.Path(place) / "new"
        make(log, new)
        return different_runs(reference, new, any_order) + different_answers(
            *(answers_in(folder) for folder in (reference, new))
        )


def answers_in(folder):
    """The answers in a folder, or why the log could not be parsed."""
    found = {file.name: file.read_text() for file in folder.glob(ERROR)}
    return found | (json.loads(gzip.decompress((folder / ANSWERS).read_bytes())) if (folder / ANSWERS).exists() else {})


# ------------------------------------------------------------------------------------------- what differs


def different_runs(old, new, any_order):
    """What differs between the tables of two parsed logs, whose runs stand in folders with the names 0, 1 and so on."""
    runs = [sorted(path.name for path in folder.iterdir() if path.name.isdigit()) for folder in (old, new)]
    if runs[0] != runs[1]:
        return [f"runs {runs[0]} became {runs[1]}"]
    return [f"run {run}, {text}" for run in runs[0] for text in different_tables(old / run, new / run, any_order)]


def different_tables(old, new, any_order):
    names = [{path.stem for path in folder.glob("*.parquet")} for folder in (old, new)]
    out = [f"table {name} is gone" for name in sorted(names[0] - names[1])] + [
        f"table {name} is new" for name in sorted(names[1] - names[0])
    ]
    for name in sorted(names[0] & names[1]):
        before, after = (pl.read_parquet(folder / f"{name}.parquet") for folder in (old, new))
        out += [f"table {name}, {text}" for text in different_rows(before, after, any_order)]
    return out


def different_rows(before, after, any_order=False):
    """What differs between two tables.  Columns that only one of them has are named, and the others are compared."""
    out = [f"column {name} is gone" for name in before.columns if name not in after.columns]
    out += [f"column {name} is new" for name in after.columns if name not in before.columns]
    shared = [name for name in before.columns if name in after.columns]
    if len(before) != len(after):
        return [*out, f"{len(before)} rows became {len(after)}"]
    before, after = before.select(shared), after.select(shared)
    if any_order:
        by = [name for name in shared if before[name].dtype != pl.List]
        before, after = before.sort(by, nulls_last=True), after.sort(by, nulls_last=True)
    for name in shared:
        if before[name].dtype != after[name].dtype:
            out.append(f"column {name} was {before[name].dtype} and is {after[name].dtype}")
        elif not before[name].equals(after[name]):
            row = next(
                n
                for n in range(0, len(before), 10_000)
                if not before[name][n : n + 10_000].equals(after[name][n : n + 10_000])
            )
            row += next(
                n
                for n in range(10_000)
                if not before[name][row + n : row + n + 1].equals(after[name][row + n : row + n + 1])
            )
            out.append(
                f"column {name} differs, first in row {row}, where {before[name][row]!r} became {after[name][row]!r}"
            )
    return out


def different_answers(old, new):
    out = [f"answer {name} is gone" for name in old if name not in new] + [
        f"answer {name} is new" for name in new if name not in old
    ]
    for name in old.keys() & new.keys():
        if old[name] != new[name]:
            at = len(os.path.commonprefix([old[name], new[name]]))
            out.append(
                f"answer {name} differs, {old[name][max(0, at - 60) : at + 60]!r} became "
                f"{new[name][max(0, at - 60) : at + 60]!r}"
            )
    return out


# ------------------------------------------------------------------------------------------- started by hand


def every_log():
    """The logs by the name of their folder in the reference, those that take longest first."""
    from tests.logs import LARGE, SMALL

    logs = {log.name: log for log in (*SMALL, *LARGE) if log.exists()}
    size = lambda name: -(logs[name] / "vine-logs" / "debug").stat().st_size
    return {name: logs[name] for name in sorted(logs, key=size)} | {f"damaged-{seed}": seed for seed in DAMAGED}


def of_all_logs(work, folder, *more):
    """The result of work(log, its folder, *more) for each log, made in a few processes."""
    with concurrent.futures.ProcessPoolExecutor(PROCESSES, multiprocessing.get_context("spawn")) as pool:
        started = {name: pool.submit(work, log, folder / name, *more) for name, log in every_log().items()}
        return {name: result.result() for name, result in started.items()}


def newest(run):
    """The folder with the tables of a parsed run directory."""
    return max((pathlib.Path(run) / ".vine-report").glob("*/meta.json"), key=os.path.getmtime).parent


def main():
    about = argparse.ArgumentParser(
        prog="python -m tests.frozen", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    about.add_argument("what", choices=("save", "compare", "runs"))
    about.add_argument("folders", nargs="+", type=pathlib.Path)
    about.add_argument("--any-order", action="store_true", help="the rows of a table may stand in another order")
    args, began = about.parse_args(), time.time()
    folder = args.folders[0].resolve()
    if args.what == "save":
        folder.mkdir(parents=True)
        found = of_all_logs(make, folder)
        print(f"{len(found)} logs are saved in {folder}, {time.time() - began:.0f} s")
        return 0
    if args.what == "runs":
        found = {args.folders[1].name: different_runs(newest(folder), newest(args.folders[1]), args.any_order)}
    else:
        found = of_all_logs(check, folder, args.any_order)
        if gone := {path.name for path in folder.iterdir()} - set(found):
            print(f"These logs of the reference are not here, {', '.join(sorted(gone))}")
    for name, texts in found.items():
        for text in texts:
            print(f"{name}, {text}")
    wrong = sum(map(len, found.values()))
    print(f"{len(found)} logs, {wrong} differences, {time.time() - began:.0f} s")
    return bool(wrong)


if __name__ == "__main__":
    sys.exit(main())
