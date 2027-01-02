"""The metrics of the pages Workers and Data, against a second count of the raw log, against each other, and against
simple recounts of the tables.
"""

import collections
import datetime
import re
import shutil

import numpy as np
import polars as pl
import pytest
from polars.testing import assert_frame_equal

from taskvine_report import formatting
from taskvine_report.cache import MOST_RESULTS
from taskvine_report.facts import read_facts
from taskvine_report.first_answers import QUESTIONS
from taskvine_report.metrics import METRICS, compute
from taskvine_report.metrics.core import edges
from taskvine_report.metrics.data import numbers_of_copies
from taskvine_report.metrics.workers import natural
from taskvine_report.server.runs import LATER, SOON
from taskvine_report.store import open_log
from tests.logs import EXAMPLES, INVENTED, LARGE, PUBLIC, REAL, there

RUNS = [
    *(INVENTED / name for name in ("killed-worker", "killed-library", "killed-manager")),
    *(PUBLIC / name for name in ("fork-max-retries", "fork-vault-reads")),
    *(
        EXAMPLES / name
        for name in (
            "upstream-worker-killed-recovery",
            "fork-peer-on",
            "upstream-library-killed",
            "upstream-manager-killed",
        )
    ),
    *LARGE,
]


@pytest.fixture(scope="module", params=RUNS, ids=lambda p: p.name)
def facts(request):
    return read_facts(there(REAL / request.param))[0]


def rows(facts, name, table="main", window=None, where=None, **params):
    return compute(facts, name, window, where, **params).tables[table]


def windows(facts):
    length = facts["run"]["duration_s"][0]
    return None, (0.31 * length, 0.64 * length), (0.9 * length, length)


# --------------------------------------------------------------------------------- a second count, straight from the
# raw log


def raw(path):
    """Transfers between Workers and the ends of connections, read with a few patterns.

    This shares no code with the package.
    """
    port, host, open_, done = {}, {}, {}, []
    ends, asked = collections.Counter(), {}
    started = False
    stamp = lambda line: datetime.datetime.strptime(line[:22], "%Y/%m/%d %H:%M:%S.%f").timestamp()
    zero = None
    for line in open(path, errors="replace"):
        if not started:
            started = "vine: manager start" in line
            zero = stamp(line) if started else None
            continue
        if m := re.search(r"vine: rx from (\S+) \((\S+:\d+)\): transfer-port (\d+)", line):
            port[m[2].split(":")[0], m[3]], host[m[2]] = (
                m[1],
                m[1],
            )  # an address can come back with another worker, so the name is taken now
        elif m := re.search(
            r"vine: tx to \S+ \((\S+:\d+)\): puturl(?:_now)? workerip://([\d.]+):(\d+)/.* (\S+)$", line
        ):
            open_[m[4]] = (port[m[2], m[3]], m[1])
        elif m := re.search(r"vine: rx from \S+ \((\S+:\d+)\): (cache-update|cache-invalid) .* (\S+)$", line):
            if m[3] in open_:
                done.append(
                    (
                        open_[m[3]][0],
                        host[open_.pop(m[3])[1]],
                        "ok" if m[2] == "cache-update" else "failed",
                        stamp(line) - zero,
                    )
                )
        elif m := re.search(r"Releasing worker \S+ because of repeated (\S+:\d+) transfer failures", line):
            asked[m[1]] = "kicked"
        elif m := re.search(r"vine: tx to \S+ \((\S+:\d+)\): (release|exit)$", line):
            asked.setdefault(m[1], "released")
        elif m := re.search(r"vine: rx from \S+ \((\S+:\d+)\): info idle-disconnect-request", line):
            asked.setdefault(m[1], "idle exit")
        elif m := re.search(r"vine: worker \S+ \((\S+:\d+)\) removed", line):
            ends[asked.get(m[1], "lost")] += 1
            for uuid in [uuid for uuid, (_, target) in open_.items() if target == m[1]]:
                done.append((open_.pop(uuid)[0], host[m[1]], "worker left", stamp(line) - zero))
    return done, len(open_), ends


@pytest.mark.parametrize("facts", ["trijet", "lpc"], indirect=True)
def test_transfers_and_leaves_of_the_raw_log(facts, request):
    """Peer transfers with their failures, one cell of the matrix, and the reasons of the leaves, counted again."""
    name = request.node.callspec.params["facts"]
    done, still_open, ends = raw(REAL / name / "vine-logs" / "debug")
    results = collections.Counter(result for _, _, result, _ in done)
    totals = dict(rows(facts, "peer_transfers", "totals").rows())
    assert totals["needed ok"] + totals["extra copy ok"] == results["ok"]
    assert totals["needed failed"] + totals["extra copy failed"] == results["failed"] + results["worker left"]
    causes = rows(facts, "peer_transfers", "errors")
    assert causes.filter(pl.col("cause") == "worker left")["transfers"].sum() == results["worker left"]
    assert sum(results.values()) + still_open == {"trijet": 17361, "lpc": 6127}[name]
    # Each cell of the matrix, and by name the one with the most failures
    cells = collections.Counter((s, t) for s, t, _, _ in done)
    bad = collections.Counter((s, t) for s, t, result, _ in done if result != "ok")
    matrix = {
        (s, t): (n, failed)
        for s, t, n, failed in rows(facts, "host_matrix").select("source", "target", "transfers", "failed").iter_rows()
    }
    assert matrix == {pair: (n, bad[pair]) for pair, n in cells.items()}
    pair, failed = bad.most_common(1)[0]
    assert failed > 5 and matrix[pair][1] == failed
    # The same for a part of the run
    a, b = windows(facts)[1]
    part = collections.Counter((s, t) for s, t, _, time in done if a <= time < b)
    assert {
        (s, t): n
        for s, t, n in rows(facts, "host_matrix", window=(a, b)).select("source", "target", "transfers").iter_rows()
    } == part
    left = dict(rows(facts, "joins_leaves", "totals").rows())
    left.pop("joined")
    assert {k: v for k, v in left.items() if v} == dict(ends)


# --------------------------------------------------------------------------------------------- cores and machines


def test_idle_states_are_the_idle_cores(facts):
    for window in windows(facts):
        result = compute(facts, "idle_states", window)
        time = {row["state"]: row for row in result.tables["time"].iter_rows(named=True)}
        cores = {row["use"]: row for row in rows(facts, "core_time", window=window).iter_rows(named=True)}
        idle, every = cores["idle"]["core_s"] if "idle" in cores else 0, sum(row["core_s"] for row in cores.values())
        near = lambda x, y: abs(x - y) <= 1e-6 * max(1, every)
        assert near(sum(row["core_s"] for row in time.values()), idle)
        assert time["never used"]["core_s"] <= rows(facts, "resources", "never", window)["core_s"][0] + 1e-6 * every
        # What the waiting tasks asked for is one number, here and among the findings
        assert near(time["tasks waited"]["core_s"], cores["idle"]["queued_core_s"] if "idle" in cores else 0)
        # The mean of the buckets is the same number again, and in each bucket the parts are the idle cores
        levels = result.tables["main"].with_columns(core_s=pl.col("mean") * (pl.col("end") - pl.col("start")))
        main, whole = (levels.filter((pl.col("series") == "idle") == is_sum) for is_sum in (False, True))
        assert near(main["core_s"].sum(), idle)
        close = lambda x, y: np.allclose(x, y, atol=1e-6 * max(1, facts["sessions"]["cores"].sum() or 1))
        theirs = rows(facts, "core_states", window=window).filter(pl.col("series") == "idle")
        both = main.group_by("start").agg(pl.col("mean").sum()).join(theirs.select("start", idle="mean"), "start")
        assert close(both["mean"], both["idle"])
        # Their sum has its own lowest and highest value, which no sum of those of the parts gives
        assert all(close(whole[column], theirs[column]) for column in ("mean", "low", "high"))


def test_the_map_of_the_machines_is_the_ledger(facts):
    """The cells of the map add up to the core time of each machine, whatever the order and however many machines share
    a row.
    """
    machines = facts["sessions"]["host"].n_unique()
    for window in windows(facts):
        table = rows(facts, "hosts", window=window)
        for order, most in (("first", 300), ("name", 300), ("lost", 7)):
            result = compute(facts, "machine_map", window, order=order, most=most)
            about = result.tables["rows"]
            assert about["machines"].sum() == machines and len(about) <= most
            span = result.tables["times"].with_columns(width=pl.col("end") - pl.col("start"))
            cells = result.tables["main"].join(span, "bucket").with_columns(core_s=pl.col("cores") * pl.col("width"))
            every = table["core_s"].sum()
            close = lambda x, y: abs(x - y) <= 1e-3 * max(1, every)
            assert close(cells["core_s"].sum(), every)
            assert close((cells["core_s"] * cells["lost"].fill_null(0)).sum(), table["lost_core_s"].sum())
            assert close((cells["core_s"] * cells["busy"].fill_null(0)).sum(), every - table["idle_core_s"].sum())
            assert cells["failed"].sum() == table["failed"].sum()
            assert cells.filter(pl.col("busy") > 1).is_empty() and cells.filter(pl.col("cores") < 0).is_empty()
            if order == "name":
                assert about["first"].to_list() == sorted(about["first"].to_list(), key=natural)
            if order == "lost":
                assert about["lost_core_s"].is_sorted(descending=True) or machines > most
        assert np.allclose(
            table["core_s"],
            table["lost_core_s"] + table["used_core_s"] + table["other_core_s"] + table["idle_core_s"],
            atol=1e-5 * max(1, every),
        )


def test_one_machine_has_the_same_numbers_alone(facts):
    """A filter takes rows away and changes none, also how slow a machine is against all others."""
    for window in windows(facts):
        table = rows(facts, "hosts", window=window)
        for name in table["host"][:2]:
            alone = rows(facts, "hosts", window=window, where={"host": [name]})
            assert_frame_equal(alone, table.filter(pl.col("host") == name))  # sums differ by what they round away
    category = facts["attempts"]["category"].drop_nulls().min()
    if category is not None:
        part, table = (rows(facts, "hosts", where=where).sort("host") for where in ({"category": [category]}, {}))
        for column in ("core_s", "idle_core_s"):
            assert np.allclose(part[column], table[column], atol=1e-3)
        assert (part["lost_core_s"] <= table["lost_core_s"] + 1e-3).all()


def test_one_cell_of_the_map(facts):
    """The busiest machine, counted again row by row of the ledger."""
    host = facts["sessions"].group_by("host").len().sort("len", "host", descending=[True, False])["host"][0]
    mine = facts["sessions"].filter(pl.col("host") == host)
    result = compute(facts, "machine_map", order="name")
    row = result.tables["rows"].filter(pl.col("first") == host)["row"][0]
    bucket = result.tables["main"].filter(pl.col("row") == row).sort("cores", descending=True).row(0, named=True)
    a, b = (
        result.tables["times"].row(bucket["bucket"], named=True)["start"],
        result.tables["times"].row(bucket["bucket"], named=True)["end"],
    )
    cores = busy = 0.0
    for start, end, n, state in (
        facts["core_ledger"]
        .filter(pl.col("session").is_in(mine["session"].implode()))
        .select("start", "end", "cores", "state")
        .iter_rows()
    ):
        part = max(0.0, min(end, b) - max(start, a)) * n
        cores += part
        busy += part * (state != "idle")
    assert abs(cores / (b - a) - bucket["cores"]) < 2e-3 and abs(busy / cores - bucket["busy"]) < 1e-3
    assert bucket["sessions"] == sum(1 for x, y in mine.select("connected", "end").iter_rows() if x < b and y > a)


def test_connections(facts):
    """Groups of the connections, workers that come back, and what nobody used, against the table of the connections."""
    sessions = facts["sessions"]
    groups = {row["group"]: row for row in rows(facts, "lifetimes", "groups").iter_rows(named=True)}
    assert sum(row["sessions"] for row in groups.values()) == len(sessions) == rows(facts, "lifetimes").height
    never = rows(facts, "resources", "never").row(0, named=True)
    assert never["sessions"] == sum(row["unused"] for row in groups.values()) and never["of"] == len(sessions)
    whole = rows(facts, "reconnects", "whole").row(0, named=True)
    each = sessions.group_by("worker").len()
    assert (whole["workers"], whole["again"], whole["sessions"], whole["most"]) == (
        len(each),
        int((each["len"] > 1).sum()),
        len(sessions),
        each["len"].max() or 0,
    )
    leaves, main = dict(rows(facts, "joins_leaves", "totals").rows()), rows(facts, "reconnects", rows=10**6)
    for way in ("lost", "closed", "stopped"):
        wanted = sum(leaves.get(reason, 0) for reason in formatting.ENDS[way])
        assert whole[way] == main[way].sum() == rows(facts, "hosts")[way].sum() == wanted
    assert main["sessions"].sum() == len(sessions) and main["attempts"].sum() == sessions["attempts"].sum()


def test_resources_offered(facts):
    length = facts["run"]["duration_s"][0]
    s = facts["sessions"]
    table = {row["resource"]: row for row in rows(facts, "resources").iter_rows(named=True)}
    for name, column, unit in (
        ("cores", "cores", 1),
        ("memory", "memory_mb", 2**20),
        ("disk", "disk_mb", 2**20),
        ("GPUs", "gpus", 1),
    ):
        offered = ((s["end"] - s["connected"]) * s[column].fill_null(0)).sum() * unit / length
        if name == "cores":  # those of the ledger, which begins when the worker says how many it has
            offered = rows(facts, "core_time")["core_s"].sum() / length
        assert table[name]["offered"] == pytest.approx(offered, rel=1e-6, abs=1e-6)
        assert table[name]["sessions"] == s.filter(pl.col(column) > 0).height
    cores = {row["use"]: row["share"] for row in rows(facts, "core_time").iter_rows(named=True)}
    if cores:
        assert table["cores"]["share"] == pytest.approx(1 - cores.get("idle", 0), abs=1e-6)
    asked = facts["attempts"].filter(pl.col("gpus") > 0).height
    assert table["GPUs"]["attempts"] == asked


# ------------------------------------------------------------------------------------------------------------- data


def test_throughput_by_purpose(facts):
    """Both forms of the throughput move the same bytes, which are those of the routes."""
    for window in windows(facts):
        by_route, by_purpose = (
            dict(rows(facts, "throughput", "whole", window, by=by).select("series", "bytes").rows())
            for by in ("route", "purpose")
        )
        for route, value in by_route.items():
            assert sum(v for k, v in by_purpose.items() if k.split(",")[0] == route) == pytest.approx(
                value, rel=1e-9, abs=1e-3
            )
    moved = rows(facts, "routes").group_by("route").agg(pl.col("bytes").sum()).filter(pl.col("bytes") > 0)
    for route, value in moved.iter_rows():
        assert rows(facts, "throughput", "whole").filter(pl.col("series") == route)["bytes"].sum() == pytest.approx(
            value, rel=2e-2
        )
    with pytest.raises(ValueError):
        compute(facts, "throughput", by="mood")


def test_transfers_under_way(facts):
    """The mean of the levels is the time of all transfers together."""
    length = facts["run"]["duration_s"][0]
    t = (
        facts["transfers"]
        .filter(pl.col("route").is_in(["worker to worker", "url to worker"]))
        .with_columns(pl.col("ended").fill_null(length))
    )
    mean = {row["series"]: row["mean"] for row in rows(facts, "transfers_open", "whole").iter_rows(named=True)}
    every = mean.pop("all")
    assert sum(mean.values()) == pytest.approx(every, rel=1e-6, abs=1e-9)
    assert every * length == pytest.approx((t["ended"] - t["requested"]).sum(), rel=1e-6, abs=1e-3)
    bad = t.filter(pl.col("result").is_in(["failed", "worker left"]))
    assert mean["fails"] * length == pytest.approx((bad["ended"] - bad["requested"]).sum(), rel=1e-6, abs=1e-3)


def test_machines_that_send_and_receive(facts):
    for window in windows(facts):
        table = rows(facts, "host_transfers", window=window)
        peers = rows(facts, "routes", window=window).filter(pl.col("route") == "worker to worker")
        counts = rows(facts, "peer_transfers", "totals", window)
        failed = counts.filter(pl.col("series").str.ends_with("failed"))["count"].sum()
        assert table["sent"].sum() == table["received"].sum() == peers["transfers"].sum() == counts["count"].sum()
        assert table["sent_bytes"].sum() == table["received_bytes"].sum() == peers["bytes"].sum()
        assert table["send_failed"].sum() == table["receive_failed"].sum() == failed
        matrix = rows(facts, "host_matrix", window=window)
        assert matrix["transfers"].sum() == counts["count"].sum() and matrix["failed"].sum() == failed
        by_source = dict(matrix.group_by("source").agg(pl.col("transfers").sum()).rows())
        assert by_source == {h: n for h, n in table.select("host", "sent").iter_rows() if n}


def test_the_matrix_can_be_cut(facts):
    result = compute(facts, "host_matrix", most=2)
    assert len(result.tables["machines"]) <= 2 and result.counted == result.tables["main"]["transfers"].sum()
    assert result.total == compute(facts, "host_matrix").total and (result.counted == result.total or result.left_out)
    fast = rows(facts, "host_matrix").filter(pl.col("speed").is_not_null())
    big = facts["transfers"].filter(
        (pl.col("route") == "worker to worker")
        & (pl.col("result") == "ok")
        & (pl.col("bytes") >= 2**20)
        & (pl.col("seconds") > 0)
    )
    assert len(fast) <= len(big) and fast.is_empty() == big.is_empty()


def test_costs_of_the_files(facts):
    for window in windows(facts):
        result = compute(facts, "file_costs", window, rows=10**6)
        main, groups = result.tables["main"], result.tables["groups"]
        routes = rows(facts, "routes", window=window).filter(pl.col("purpose") != "stdout")
        assert main["transfers"].sum() == groups["transfers"].sum() == result.counted
        assert main["moved_bytes"].sum() == groups["moved_bytes"].sum() and groups["files"].sum() == len(main)
        assert main["moved_bytes"].sum() == routes["bytes"].sum()
        assert groups["extra_bytes"].sum() == routes.filter(pl.col("purpose") == "extra copy")["bytes"].sum()
    for by, column in (("bytes", "moved_bytes"), ("transfers", "transfers"), ("failed", "failed")):
        assert rows(facts, "file_costs", by=by, rows=5)[column].is_sorted(descending=True)
    with pytest.raises(ValueError):
        compute(facts, "file_costs", by="mood")


def test_one_copy_of_each_file(facts):
    """At a few moments, the files with a copy counted one by one."""
    length = facts["run"]["duration_s"][0]
    r = facts["replicas"].with_columns(pl.col("end").fill_null(length), pl.col("bytes").fill_null(0))
    sizes = r.group_by("file").agg(size=pl.col("bytes").max())
    main = rows(facts, "distinct_bytes")
    for row in main.gather_every(max(1, len(main) // 7)).iter_rows(named=True):
        middle = (row["start"] + row["end"]) / 2
        there = (
            r.filter((pl.col("start") <= middle) & (pl.col("end") > middle))
            .select("file")
            .unique()
            .join(sizes, "file")["size"]
            .sum()
        )
        assert row["low"] - 1 <= there <= row["high"] + 1
    cached = rows(facts, "cached_bytes", "whole").filter(pl.col("series") == "all")["mean"].sum()
    assert rows(facts, "distinct_bytes", "whole")["mean"].sum() <= cached * (1 + 1e-9) + 1e-6


def test_lost_files(facts):
    """The files that lost their last copy are those with 0 copies."""
    for window in windows(facts):
        result = compute(facts, "files_lost", window)
        whole, events, totals = (
            result.tables["whole"].row(0, named=True),
            result.tables["events"],
            dict(result.tables["totals"].rows()),
        )
        assert totals["lost"] == whole["files"] and totals["at the end"] == whole["at_end"]
        assert events["files"].sum() == whole["files"] + whole["at_end"]
        assert (
            events.filter(~pl.col("at_end"))["back"].sum() == whole["back"] + whole["back_later"]
            or events["at_end"].any()
        )
    whole = rows(facts, "files_lost", "whole").row(0, named=True)
    lost = numbers_of_copies(compute(facts, "copies"), facts).filter(pl.col("copies") <= 0)
    assert len(lost) == whole["files"] + whole["at_end"]
    if len(lost):
        last = facts["attempts"]["end"].max()
        assert whole["files"] == lost.filter(pl.col("time") < last).height
        made = facts["files"].filter(pl.col("file").is_in(lost["file"].unique().implode()))
        assert made["times_lost"].sum() == whole["files"]  # the panel of a file counts as the page does


def test_cached_lines_are_right(facts):
    """Numbers from lines that were kept for the next window are those of a fresh start."""
    fresh = lambda name, window: compute(dict(facts), name, window).tables
    length = facts["run"]["duration_s"][0]
    for name in (
        "throughput",
        "cached_bytes",
        "manager",
        "cache_hits",
        "disk_use",
        "copies",
        "idle_states",
        "machine_map",
        "hosts",
    ):
        compute(facts, name)
        for window in ((0.21 * length, 0.22 * length), (0.5 * length, length)):
            ours, again = compute(facts, name, window).tables, fresh(name, window)
            assert all(ours[t].equals(again[t]) for t in ours), (name, window)


def test_the_disk_is_counted_in_powers_of_two(facts):
    """TaskVine writes the disk of a worker in units of 1024 times 1024 bytes."""
    fullest = rows(facts, "disk_use", "fullest")
    for row in fullest.iter_rows(named=True):
        r = facts["replicas"].filter(pl.col("session") == row["session"])
        ends = np.sort(np.concatenate([r["start"].to_numpy(), r["end"].drop_nulls().to_numpy()]))
        value = (
            max(
                (
                    r.filter((pl.col("start") <= t) & (pl.col("end").is_null() | (pl.col("end") > t)))["bytes"]
                    .fill_null(0)
                    .sum()
                    for t in ends
                ),
                default=0,
            )
            if len(ends) < 400
            else None
        )
        assert row["disk_bytes"] == facts["sessions"].filter(pl.col("session") == row["session"])["disk_mb"][0] * 2**20
        assert value is None or value / row["disk_bytes"] == pytest.approx(row["share"], rel=0.2)


def test_buckets_are_those_of_the_other_charts(facts):
    for window in windows(facts):
        a, b = window or (0, facts["run"]["duration_s"][0])
        bounds, _ = edges(a, b)
        for name in ("idle_states", "transfers_open", "distinct_bytes", "files_lost"):
            assert sorted(rows(facts, name, window=window)["start"].unique()) == [
                pytest.approx(x) for x in bounds[:-1]
            ], name


def test_what_is_made_ahead_stays(tmp_path):
    """The tables that the metrics keep for the next window fit together, so that one page does not push out those of
    another one.
    """
    shutil.copytree(RUNS[0], tmp_path / "run")
    facts = open_log(tmp_path / "run").runs[0]
    for name, params, where in [
        *QUESTIONS,
        *((a, {}, {}) if isinstance(a, str) else (*a, {}) for a in (*SOON, *LATER)),
    ]:
        compute(facts, name, None, where, **params)
    ahead = set(facts.cache)
    for name in METRICS:
        compute(facts, name)
    assert len(ahead) > 10 and ahead <= set(facts.cache)
    assert len(facts.cache) + 4 <= MOST_RESULTS, "leave room for some filters"


def test_machine_without_a_name():
    from taskvine_report.figures import hosts

    names = ["a1.x.org", None, "b2.x.org"]
    assert hosts.shared_domain(names) == ".x.org"
    assert [hosts.shorten(name, ".x.org") for name in names] == ["a1", "unknown", "b2"]
    assert hosts.end_of_name(None, 5) == "unknown"


def test_a_chart_gets_no_list_that_grows_with_the_run(facts):
    """A table of an answer is for a picture.  One row for each of 3.5 million lost files was 249 MB."""
    assert set(compute(facts, "copies").tables) == {"main", "whole"}
