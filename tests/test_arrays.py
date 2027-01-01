"""The work on large tables, with and without the part in C, and that it stays fast."""

import datetime
import time

import numpy as np
import polars as pl
import pytest

from taskvine_report import arrays, grouped_rows
from taskvine_report.facts import build, copies, find_runs
from taskvine_report.grammar import log_files, scan, strings
from taskvine_report.insights import derive
from taskvine_report.metrics import compute, core
from tests.simulate import START, Log


@pytest.fixture(params=["c", "python"])
def engine(request, monkeypatch):
    if request.param == "python":
        monkeypatch.setattr(strings, "native", None)
    elif strings.native is None:
        pytest.skip("the part in C is not there")


def slowly(left_key, left_line, right_key, right_line, later):
    out = []
    for key, line in zip(left_key.tolist(), left_line.tolist()):
        good = np.flatnonzero((right_key == key) & (right_line >= line if later else right_line <= line))
        out.append(-1 if key < 0 or not len(good) else good[0 if later else -1])
    return out


@pytest.mark.parametrize("strategy", ["backward", "forward"])
@pytest.mark.parametrize("groups", [3, 50, 2**50])
def test_asof(groups, strategy):
    """Rows in any order, with several rows in one line, and without a key or a line."""
    chance = np.random.default_rng(groups % 1000)
    right_key, right_line = chance.integers(-1, groups, 300), chance.integers(0, 200, 300)
    left_key = np.where(chance.random(400) < 0.5, chance.choice(right_key, 400), chance.integers(-1, groups, 400))
    left_line = chance.integers(-1, 200, 400)
    order = np.argsort(right_line, kind="stable")
    usual = slowly(left_key, left_line, right_key[order], right_line[order], strategy == "forward")
    usual = [None if place < 0 or line < 0 else int(order[place]) for place, line in zip(usual, left_line.tolist())]

    def table(key, line):
        known = lambda name: pl.when(pl.col(name) >= 0).then(name)
        return (
            pl.DataFrame({"key": key, "line": line}).with_columns(known("key"), known("line")).with_row_index("place")
        )

    left, right = table(left_key, left_line), table(right_key, right_line)
    for one in (left, left.sort("line")):
        found = arrays.asof(one, right, "key", strategy=strategy)
        assert found["place"].equals(one["place"]) and found.columns == ["place", "key", "line", "place_right"]
        assert found.sort("place")["place_right"].to_list() == usual
    assert arrays.asof(left, right.clear(), "key")["place_right"].null_count() == 400
    assert not len(arrays.asof(left.clear(), right, "key"))


@pytest.mark.parametrize("exact_zero", [False, True])
def test_lines_over_time(exact_zero):
    """How much is open from each time on, held against a look at all rows for each time."""
    chance = np.random.default_rng(5)
    names = ["one"] if exact_zero else ["one", "none", "two"]
    group = np.zeros(400, np.int64) if exact_zero else chance.choice([0, 2], 400)
    starts, weights = chance.integers(0, 300, 400) / 8, chance.choice([1.0, 0.25, 3.0], 400)
    ends = starts + chance.integers(0, 90, 400) / 8
    time, lines = core.lines_by(names, group, starts, ends, weights, exact_zero=exact_zero)
    assert time.tolist() == sorted({*starts, *ends}) and (lines.get("none") is None)
    for n, name in enumerate(names):
        if name != "none":
            is_open = lambda t: (group == n) & (starts <= t) & (ends > t)
            assert lines[name].tolist() == [weights[is_open(t)].sum() for t in time]


def test_texts(engine):
    words = [
        b"plain",
        b"",
        "\u00e9t\u00e9".encode(),
        b"\xff\xfe odd",
        b"a word that is longer than twelve bytes",
        b"\xe2\x82",
    ]
    found = strings.text_column(b"".join(words), np.cumsum([len(w) for w in words]))
    assert found.dtype == pl.String and found.to_list() == [w.decode("utf-8", "replace") for w in words]
    assert len(strings.text_column(b"", np.zeros(0, np.int64))) == 0


@pytest.mark.parametrize("seed", range(20))
def test_copies_over_time(seed):
    """What there is of each file, held against a walk through the lines, of which some have an end and a new start."""
    chance, length = np.random.default_rng(seed), 10_000
    every, there, usual, since = [], {}, {}, {}
    for line in range(1, 300):
        file, now = int(chance.integers(0, 12)), line * 10
        mine, seen = there.setdefault(file, []), usual.setdefault(file, [0, 0, 0, 0, None, None])
        if mine and chance.random() < 0.5:
            copy, lost = mine.pop(0), bool(chance.integers(2))
            every[copy].update(end=now, end_line=line, lost=lost)
            if not mine:
                usual[file] = seen = [*seen[:2], seen[2] + lost, seen[3] + now - since[file], seen[4], now]
        if len(mine) < 3 and chance.random() < 0.5:
            if not mine:
                since[file] = now
            mine.append(len(every))
            every.append({"file": file, "start": now, "start_line": line, "end": None, "end_line": None, "lost": None})
            seen[:2] = seen[0] + 1, max(seen[1], len(mine))
            seen[4] = now if seen[4] is None else seen[4]
    for file, mine in there.items():
        if mine:
            usual[file][3] += length - since[file]
            usual[file][5] = None
    found = copies.copies_over_time(pl.DataFrame(every, infer_schema_length=None), length)
    assert {file: list(row) for file, *row in found.iter_rows()} == {f: u for f, u in usual.items() if u[0]}


@pytest.mark.parametrize("room", [100, 2**40, 2**62])
def test_order_and_ranks(room):
    """Equal numbers keep their order, also when the numbers are so large that a place does not fit beside them."""
    chance = np.random.default_rng(4)
    for keys in (
        chance.integers(-room, room, 500).repeat(2),
        chance.integers(0, 60, 2000),
        np.zeros(0, np.int64),
        chance.random(300).repeat(2),
    ):
        assert arrays.order_of(keys).tolist() == np.argsort(keys, kind="stable").tolist()
        assert [x.tolist() for x in arrays.ranks(keys)] == [x.tolist() for x in np.unique(keys, return_inverse=True)]
        assert arrays.distinct(keys).tolist() == np.unique(keys).tolist()


def test_rows_of_a_group_that_stand_together():
    chance = np.random.default_rng(2)
    frame = pl.DataFrame({"key": np.sort(chance.integers(0, 40, 300)), "value": chance.integers(-9, 9, 300)})
    found = frame.with_columns(
        before=grouped_rows.value_near("key", "value"),
        after=grouped_rows.value_near("key", "value", -1),
        total=grouped_rows.running_sum("key", "value"),
        first=grouped_rows.is_first_row("key"),
        last=grouped_rows.is_last_row("key"),
    )
    usual = frame.with_columns(
        before=pl.col("value").shift(1).over("key"),
        after=pl.col("value").shift(-1).over("key"),
        total=pl.col("value").cum_sum().over("key"),
        first=pl.int_range(pl.len()).over("key") == 0,
        last=pl.int_range(pl.len()).over("key") == pl.len().over("key") - 1,
    )
    assert found.equals(usual)


@pytest.mark.parametrize("room", [100, 2**40, 2**62])
def test_numbers_that_do_not_fit_into_one(room):
    """Numbers of any size give the same, also those that a damaged log can have."""
    chance = np.random.default_rng(3)
    some = np.append(chance.integers(0, room, 20), room)
    a, b, c, d = (chance.choice(some, 200) for _ in range(4))
    a[:9], d[5:12] = -1, -1
    left, right = arrays.one_key((a, b), (c, d))
    assert (left[:9] == -1).all() and (right[5:12] == -1).all()
    pairs = list(zip(a.tolist(), b.tolist())), list(zip(c.tolist(), d.tolist()))
    for i in range(9, 200):
        assert [int(left[i]) == int(x) for x in right] == [pairs[0][i] == p for p in pairs[1]]
    groups, times, sums = arrays.together_by(
        {"x": [(np.abs(a) % 50, b, 1), (np.abs(a) % 50, d, chance.integers(-5, 5, 200))]}
    )
    assert list(zip(groups.tolist(), times.tolist())) == sorted(
        {*zip((np.abs(a) % 50).tolist(), b.tolist()), *zip((np.abs(a) % 50).tolist(), d.tolist())}
    )


def test_a_run_with_many_files():
    """The number of a file and a time stand in one key, and a run of days with a million files must fit into it."""
    n, day = 1_200_000, 86400.0
    file = np.arange(n)
    replicas = pl.DataFrame(
        {
            "file": np.append(file, file[-10:]),
            "start": np.append(np.full(n, 3 * day), np.full(10, 3 * day + 50)),
            "end": np.append(np.full(n, 3 * day + 10), np.full(10, 3 * day + 60)),
            "bytes": np.append(file % 1000, file[-10:] % 1000),
        }
    )
    facts = {
        "run": pl.DataFrame({"duration_s": [30 * day]}),
        "checks": pl.DataFrame(schema={"name": pl.String, "ok": pl.Boolean, "tables": pl.String}),
        "replicas": replicas,
    }
    result = compute(facts, "distinct_bytes")
    assert result.counted == n
    assert result.tables["whole"]["high"][0] == (file % 1000).sum()


def many_tasks(folder, count):
    """A log in which one worker runs one short task after the other, and each reads what an earlier one made.

    The lines of one task are the pattern for all of them.
    """
    log = Log()
    worker = log.join(0, cores=4)
    begin = len(log.lines)
    log.run(60, 0.0, 987654, worker, submitted=60, inputs=["temp-rnd-before"], outputs=["temp-rnd-this"])
    head, pattern = Log.text(log).split("2026/09/21 14:14:20.00", 1)
    pattern = "2026/09/21 14:14:20.00" + pattern.replace("14:14:20.01", "14:14:20.00")
    micro = str(int((START + 60) * 1e6))
    assert len(log.lines) - begin == pattern.count("\n") and micro in pattern
    pattern = (
        pattern.replace("%", "%%")
        .replace("2026/09/21 14:14:20.00", "%(stamp)s")
        .replace(micro, "%(micro)d")
        .replace("987654", "%(task)d")
        .replace("rnd-before", "rnd-%(before)015d")
        .replace("rnd-this", "rnd-%(task)015d")
    )
    path = folder / "vine-logs" / "debug"
    path.parent.mkdir(parents=True)
    first = datetime.datetime.fromtimestamp(START + 60, datetime.timezone.utc)
    with open(path, "w") as out:
        out.write(head)
        for task in range(1, count + 1):
            at = first + datetime.timedelta(seconds=task * 0.02)
            out.write(
                pattern
                % {
                    "stamp": f"{at:%Y/%m/%d %H:%M:%S}.{at.microsecond // 10000:02d}",
                    "micro": int(at.timestamp() * 1e6),
                    "task": task,
                    "before": task // 2,
                }
            )
    return folder


def test_a_run_with_many_tasks_stays_fast(tmp_path):
    """A small group for each task and file made this take six times as long.

    Sorting numbers says how fast the machine is.
    """
    count = 120_000
    events = scan(log_files(many_tasks(tmp_path, count)))
    begin = time.process_time()
    np.argsort(np.random.default_rng(4).random(5_000_000))
    unit = time.process_time() - begin
    begin = time.process_time()
    [facts] = [derive(build(run)) for run in find_runs(events)]
    spent = time.process_time() - begin
    assert len(facts["tasks"]) == count and facts["checks"]["ok"].all()
    assert spent < 12 * unit, f"{spent:.1f} s where sorting takes {unit:.1f} s"
