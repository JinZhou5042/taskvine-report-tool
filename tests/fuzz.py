"""Damages the small logs in many ways, and looks at what the parser makes of them.

python -m tests.fuzz                    seeds 0 to 2000
python -m tests.fuzz 5000 6000          these seeds
python -m tests.fuzz 5000 6000 --scan   only the two scanners, which is a hundred times faster

A seed says which log is damaged and how, so every failure can be repeated with its number.  What has to hold
    both scanners read the same, and every line is counted as read, unknown or cut
    no exception, no hang, no value that is not a number, and no part of the facts that failed
    one damaged line changes only the tasks that it is about, and the length and the start of the run stay
    a task that looks different is never without a word, a check says no
Some of the silent ones are no faults, since nothing in the log shows them any more.  docs/develop.md lists these.
The tests run a few hundred seeds.  test_robust.py has the smallest input of everything that was found with this file.
"""

import collections
import functools
import json
import pathlib
import random
import re
import resource
import subprocess
import sys
import tempfile
import time
import traceback

import polars as pl

from taskvine_report.facts import read_facts
from taskvine_report.insights import derive
from taskvine_report.metrics import METRICS, compute
from taskvine_report.summary import summary
from tests.logs import INVENTED, PUBLIC
from tests.test_grammar import difference, native

LOGS = [p for p in (*sorted(PUBLIC.iterdir()), *sorted(INVENTED.iterdir())) if p.name != "rotated"]
HEAD = re.compile(rb"\d{4}/\d\d/\d\d \d\d:\d\d:\d\d\.\d\d \S+\[\d+\]\w*: ")
NUMBERS = [
    b"0",
    b"-1",
    b"1",
    b"7",
    b"99",
    b"4294967296",
    b"9223372036854775807",
    b"9223372036854775808",
    b"-9223372036854775808",
    b"999999999999999999",
    b"-999999999999999999",
    b"99999999999999999999999999",
    b"1e308",
    b"nan",
    b"inf",
    b"0x10",
    b"1.5",
    b"",
]
WORDS = [
    b"PAUSED",
    b"task",
    b"end",
    b"\xff\xfe",
    b"\0\0",
    b"(",
    b"):",
    b"{}",
    b"",
    b"READY",
    b"complete",
    b"10.0.0.1:10001",
    b"a" * 5000,
]
STATES = [
    b"INITIAL (0)",
    b"READY (1)",
    b"RUNNING (2)",
    b"WAITING_RETRIEVAL (3)",
    b"RETRIEVED (4)",
    b"DONE (5)",
    b"PAUSED (6)",
    b"PAUSED (2)",
    b"READY (77)",
    b"UNKNOWN (-1)",
]


@functools.cache
def original(name):
    return next(p for p in LOGS if p.name == name)


@functools.cache
def lines_of(name):
    return tuple((original(name) / "vine-logs" / "debug").read_bytes().split(b"\n")[:-1])


# ------------------------------------------------------------------------- damage to one line
# Each one gets all lines and the place of one, and changes the list


def drop(chance, lines, n):
    del lines[n]


def double(chance, lines, n):
    lines.insert(n, lines[n])


def swap(chance, lines, n):
    other = min(n + 1, len(lines) - 1)
    lines[n], lines[other] = lines[other], lines[n]


def shorten(chance, lines, n):
    lines[n] = lines[n][: chance.randrange(len(lines[n]) + 1)]


def behead(chance, lines, n):
    lines[n] = lines[n][chance.randrange(len(lines[n]) + 1) :]


def join_next(chance, lines, n):
    if n + 1 < len(lines):
        lines[n : n + 2] = [lines[n] + lines[n + 1]]


def new_number(chance, lines, n):
    head = HEAD.match(lines[n])
    found = list(re.finditer(rb"-?\d+", lines[n][head.end() :] if head else lines[n]))
    if found:
        at, start = chance.choice(found), head.end() if head else 0
        lines[n] = lines[n][: start + at.start()] + chance.choice(NUMBERS) + lines[n][start + at.end() :]


def new_word(chance, lines, n):
    found = list(re.finditer(rb"[^\s():]+", lines[n]))
    if found:
        at = chance.choice(found)
        lines[n] = lines[n][: at.start()] + chance.choice(WORDS) + lines[n][at.end() :]


def new_byte(chance, lines, n):
    if lines[n]:
        at = chance.randrange(len(lines[n]))
        lines[n] = (
            lines[n][:at]
            + bytes([chance.choice([0, 9, 13, 32, 40, 41, 48, 57, 58, 127, 255, chance.randrange(256)])])
            + lines[n][at + 1 :]
        )


def new_clock(chance, lines, n):
    head = HEAD.match(lines[n])
    if head:
        at = chance.choice(
            [
                b"2001/01/01 00:00:00.00",
                b"2096/12/31 23:59:59.99",
                b"0000/01/00 00:00:00.00",
                b"9999/12/99 99:99:99.99",
                lines[n][:11] + b"23:59:59.99",
                lines[n][:11] + b"00:00:00.00",
            ]
        )
        lines[n] = at + lines[n][22:]


def new_process(chance, lines, n):
    lines[n] = re.sub(
        rb"\[\d+\]",
        b"[%d]" % chance.choice([1, 0, 78, 999999999, 9999999999, chance.randrange(100000)]),
        lines[n],
        count=1,
    )


def add_garbage(chance, lines, n):
    lines[n:n] = [
        chance.choice(
            [
                b"",
                b"some text without a time",
                b"\0" * chance.choice([1, 4096]),
                b"end",
                b"cores 3",
                b"x" * 100000,
                b"\xff\xfe\xfd",
                b"2026/",
                b"\r",
            ]
        )
    ]


def add_message(chance, lines, n):
    head = next((h.group() for h in map(HEAD.match, lines[max(n - 5, 0) :]) if h), b"")
    lines[n:n] = [
        head
        + chance.choice(
            [
                b"something nobody has seen before",
                b"end",
                b"Task 1 went to sleep",
                b"cores 3",
                b"",
                b"Task 99999 state change: READY (1) to RUNNING (2)",
                b"tx to a (9.9.9.9:9): task 1",
                b"tx to a (9.9.9.9:9): cmd 100000",
                b"rx from a (9.9.9.9:9): name",
                b"rx from a (9.9.9.9:9): resources",
                b"worker 9.9.9.9:9 connected",
            ]
        )
    ]


def new_length(chance, lines, n):
    """The length of raw text is wrong."""
    places = [i for i, line in enumerate(lines) if re.search(rb"(^|: )(cmd|env) \d+$", line)]
    if places:
        n = min(places, key=lambda i: abs(i - n))
        lines[n] = re.sub(
            rb"\d+$",
            chance.choice(
                [
                    b"0",
                    b"1",
                    b"-5",
                    b"100",
                    b"3000",
                    b"70000",
                    b"999999999",
                    b"999999999999999999",
                    b"99999999999999999999",
                    b"x",
                ]
            ),
            lines[n],
        )
    return n


def drop_end(chance, lines, n):
    places = [i for i, line in enumerate(lines) if re.search(rb"(^|: )end$", line)]
    if places:
        n = min(places, key=lambda i: abs(i - n))
        del lines[n]
    return n


def new_state(chance, lines, n):
    places = [i for i, line in enumerate(lines) if re.search(rb" state change: .* to ", line)]
    if places:
        n = min(places, key=lambda i: abs(i - n))
        found = re.search(rb"(.* state change: )(.*) to (.*)", lines[n])
        old, new = found[2], found[3]
        if chance.random() < 0.7:
            new = chance.choice(STATES)
        else:
            old = chance.choice(STATES)
        lines[n] = found[1] + old + b" to " + new
    return n


def new_code(chance, lines, n):
    places = [i for i, line in enumerate(lines) if b": complete " in line]
    if places:
        n = min(places, key=lambda i: abs(i - n))
        lines[n] = re.sub(
            rb"complete -?\d+",
            b"complete " + chance.choice([b"3", b"-1", b"120", b"99999", b"999999999999999999"]),
            lines[n],
        )
    return n


ONE = [
    drop,
    double,
    swap,
    shorten,
    behead,
    join_next,
    new_number,
    new_number,
    new_word,
    new_byte,
    new_clock,
    new_process,
    add_garbage,
    add_message,
    new_length,
    drop_end,
    new_state,
    new_code,
]


# ------------------------------------------------------------------------- damage to the whole log


def many(chance, lines):
    for _ in range(chance.choice([3, 10, 50])):
        chance.choice(ONE)(chance, lines, chance.randrange(len(lines))) if lines else None


def cut_anywhere(chance, lines):
    data = b"\n".join(lines) + b"\n"
    return data[: chance.randrange(1, len(data))]


def start_anywhere(chance, lines):
    data = b"\n".join(lines) + b"\n"
    return data[chance.randrange(len(data)) :]


def other_ends(chance, lines):
    if chance.random() < 0.5:
        return b"\r\n".join(lines)
    return b"".join(line + chance.choice([b"\n", b"\r\n", b"\n\n", b"\r"]) for line in lines)


def two_mixed(chance, lines):
    """Another manager writes into the same file."""
    other = [re.sub(rb"\[\d+\]", b"[4242]", line, count=1) for line in lines_of(chance.choice(LOGS).name)]
    out, a, b = [], 0, 0
    while a < len(lines) or b < len(other):
        some = chance.randrange(1, 20)
        if chance.random() < 0.5:
            out += lines[a : a + some]
            a += some
        else:
            out += other[b : b + some]
            b += some
    lines[:] = out


def shuffled(chance, lines):
    chance.shuffle(lines)


def clock_steps(chance, lines):
    """The clock of the machine is set to another time from some line on."""
    for n in range(chance.randrange(len(lines)), len(lines)):
        if HEAD.match(lines[n]):
            lines[n] = b"%02d" % min(99, max(0, int(lines[n][:2]) + 1)) + lines[n][2:]


def bytes_anywhere(chance, lines):
    data = bytearray(b"\n".join(lines) + b"\n")
    for _ in range(chance.choice([1, 10, 300])):
        data[chance.randrange(len(data))] = chance.randrange(256)
    return bytes(data)


WHOLE = [
    many,
    many,
    many,
    cut_anywhere,
    cut_anywhere,
    start_anywhere,
    other_ends,
    two_mixed,
    shuffled,
    clock_steps,
    bytes_anywhere,
]


def case(seed):
    """The name of the damage, the log, the place of the damaged line or None, and the damaged text."""
    chance = random.Random(seed)
    name = chance.choice(LOGS).name
    lines = list(lines_of(name))
    if chance.random() < 0.7:
        damage, n = chance.choice(ONE), chance.randrange(len(lines))
        n = damage(chance, lines, n) or n
        return damage.__name__, name, n, b"\n".join(lines) + b"\n"
    damage = chance.choice(WHOLE)
    return damage.__name__, name, None, damage(chance, lines) or b"\n".join(lines) + b"\n"


# ------------------------------------------------------------------------- what has to hold

TASK = ("task", "kind", "category", "library", "result", "reason", "created", "done", "attempts", "exit_code")
ATTEMPT = (
    "task",
    "try",
    "session",
    "result",
    "reason",
    "dispatched",
    "finished",
    "end",
    "exec_start",
    "exec_end",
    "cores",
    "result_code",
    "exit_code",
)


def parts(facts):
    """What is known about each task, as text."""
    out = collections.defaultdict(list)
    workers = facts["sessions"].select(
        "session", at="address"
    )  # a session has another number when one before it is lost
    facts = {**facts, "attempts": facts["attempts"].join(workers, "session", "left").with_columns(session="at")}
    for table, columns in (("tasks", TASK), ("attempts", ATTEMPT)):
        for row in facts[table].select(columns).iter_rows():
            out[row[0]].append(str(row))
    return dict(out)


def read(folder):
    return [derive(facts) for facts in read_facts(folder)]


@functools.cache
def before(name):
    return read(original(name))


def not_numbers(facts):
    """Columns with NaN or with a number without end."""
    return [
        f"{table}.{name}"
        for table, frame in facts.items()
        for name, kind in frame.schema.items()
        if kind == pl.Float64 and frame[name].drop_nulls().len() and not frame[name].drop_nulls().is_finite().all()
    ]


def failed_parts(facts):
    return [
        f"{name}: {found}"
        for name, ok, found in facts["checks"].select("name", "ok", "found").iter_rows()
        if not ok and name == "every part of the tables was made"
    ]


def about(name, place, text):
    """Tasks that the damaged line may touch.

    They are named near it, or they were at a worker that is named near it.
    """
    old, new = lines_of(name), text.split(b"\n")
    near = b"\n".join([*old[max(place - 2, 0) : place + 3], *new[max(place - 2, 0) : place + 3]])
    # The lines of one message to a worker belong together
    start = place
    while start > 0 and place - start < 40 and not re.search(rb": task \d+$", old[min(start, len(old) - 1)]):
        start -= 1
    near += b"\n" + old[min(start, len(old) - 1)]
    tasks = {int(x) for x in re.findall(rb"(?<![\d.])\d{1,9}(?![\d.])", near)}
    where = {x.decode() for x in re.findall(rb"\d+\.\d+\.\d+\.\d+:\d+", near)}
    for facts in before(name):
        sessions = facts["sessions"].filter(pl.col("address").is_in(list(where)))["session"]
        tasks |= set(facts["attempts"].filter(pl.col("session").is_in(sessions.implode()))["task"])
    return tasks


def engine(seed):
    """The scanner in C, which reads the log of each seed with another number of threads and in parts of another
    size.
    """
    chance = random.Random(seed)
    return functools.partial(
        read_with,
        threads=chance.choice([1, 2, 3, 5, 8]),
        size=chance.choice([200, 1000, 5000, 1 << 26]),
    )


def read_with(*known, threads, size):
    return native(*known, threads, size)


def problems(seed, folder, scan_only=False):
    """What is wrong with the result of this seed, as pairs of a kind and a text."""
    damage, name, place, text = case(seed)
    path = pathlib.Path(folder) / "debug"
    path.write_bytes(text)
    out = []
    how = engine(seed)
    try:
        if different := difference([str(path)], how):
            out.append(("engines differ", f"{different[:4]} with {how.keywords}"))
    except Exception as error:
        out.append(("scan broke", f"{type(error).__name__} {error}"))
    if scan_only:
        return out
    try:
        runs = read(path)
        for facts in runs:
            summary(facts, "run")
            for metric in METRICS:
                compute(facts, metric)
    except BaseException as error:
        if isinstance(error, KeyboardInterrupt):
            raise
        where = [f for f in traceback.extract_tb(error.__traceback__) if "taskvine_report" in f.filename][-1]
        return [
            *out,
            (
                "exception",
                f"{pathlib.Path(where.filename).name}:{where.name} {type(error).__name__} {str(error)[:150]!r}",
            ),
        ]
    for facts in runs:
        out += [("not a number", x) for x in not_numbers(facts)] + [("part failed", x) for x in failed_parts(facts)]
    if place is None:
        return out
    old = before(name)
    if len(runs) != len(old):
        return [*out, ("runs", f"{len(old)} became {len(runs)}")]
    allowed = about(name, place, text)
    for was, now in zip(old, runs):
        a, b = parts(was), parts(now)
        changed = {task for task in a.keys() | b.keys() if a.get(task) != b.get(task)}
        if far := changed - allowed:
            out.append(
                ("spreads", f"{len(far)} of {len(a)} tasks, for example {a.get(min(far))} became {b.get(min(far))}")
            )
        # The first and the last line of a run say when it started and ended
        r, s = (f["run"].row(0, named=True) for f in (was, now))
        if min(abs(place + 1 - r["first_line"]), abs(place + 1 - r["last_line"]), place) > 3:
            for column in ("start_epoch", "duration_s", "complete", "start_seen"):
                if r[column] != s[column]:
                    out.append(("run", f"{column} was {r[column]} and is {s[column]}"))
        if changed and now["checks"]["ok"].all():
            task = min(changed)
            out.append(("silent", f"{a.get(task)} became {b.get(task)}"))
    return out


def smallest(seed):
    """The damaged lines, for the report."""
    damage, name, place, text = case(seed)
    if place is None:
        return f"{damage} of {name}"
    old, new = lines_of(name), text.split(b"\n")
    at = next((n for n, (a, b) in enumerate(zip(old, new)) if a != b), place)
    return (
        f"{damage} in {name}:{at + 1}  {old[min(at, len(old) - 1)][-110:]!r} -> {new[min(at, len(new) - 1)][-110:]!r}"
    )


# ------------------------------------------------------------------------- started by hand


def child(first, last, scan_only):
    with tempfile.TemporaryDirectory() as folder:
        for seed in range(first, last):
            print(json.dumps(["begin", seed]), flush=True)
            began = time.time()
            for kind, text in problems(seed, folder, scan_only):
                print(json.dumps([kind, seed, text, smallest(seed)]), flush=True)
            print(
                json.dumps(["end", seed, time.time() - began, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss]),
                flush=True,
            )


def main(first=0, last=2000, scan_only=False, step=100, limit=60):
    """Runs the seeds in processes of their own, so that a crash of the C part costs one seed."""
    found, slowest, memory, began = collections.defaultdict(list), (0, None), 0, time.time()
    step = 5000 if scan_only else step
    while first < last:
        stop = min(first + step, last)
        try:
            run = subprocess.run(
                [sys.executable, "-m", "tests.fuzz", "--child", str(first), str(stop), str(int(scan_only))],
                capture_output=True,
                timeout=limit * step / 4,
            )
            text, crashed = run.stdout, run.returncode
        except subprocess.TimeoutExpired as error:
            run, text, crashed = None, error.stdout or b"", "no end"
        seed = first
        for line in text.decode().splitlines():
            kind, seed, *more = json.loads(line)
            if kind == "end":
                slowest, memory = max(slowest, (more[0], seed)), max(memory, more[1])
            elif kind != "begin":
                found[kind].append((seed, *more))
        if crashed:
            found["crash"].append((seed, f"exit {crashed} {run.stderr[-300:].decode() if run else ''}", smallest(seed)))
            first = seed + 1
        else:
            first = stop
    for kind, cases in found.items():
        print(f"\n=== {kind}, {len(cases)} times")
        seen = collections.Counter()
        for seed, text, what in cases:
            shape = re.sub(r"\d+", "0", text)[:60]
            seen[shape] += 1
            if seen[shape] <= 20:
                print(f"  seed {seed}: {text[:400]}\n      {what[:400]}")
    print(
        f"\n{sum(map(len, found.values()))} problems, {time.time() - began:.0f} s, slowest seed "
        f"{slowest[1]} with {slowest[0]:.1f} s, most memory {memory / 1024:.0f} MB"
    )
    return len(found)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        child(*map(int, sys.argv[2:5]))
    else:
        bounds = [int(x) for x in sys.argv[1:] if x.isdigit()]
        sys.exit(bool(main(*bounds, scan_only="--scan" in sys.argv)))
