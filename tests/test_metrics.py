"""The metrics against simple recounts, against each other, and against the numbers of the two real runs."""

import json

import numpy as np
import polars as pl
import pytest

from taskvine_report.facts import read_facts
from taskvine_report.facts.schema import BESIDE, TABLES
from taskvine_report.insights import derive
from taskvine_report.metrics import METRICS, compute
from taskvine_report.metrics.core import FILTERS, TablesInUse, bucketed, edges, lines_by, series_of
from tests.logs import EXAMPLES, INVENTED, LARGE, PUBLIC, REAL, there
from tests.simulate import Log

RUNS = [
    *(INVENTED / name for name in ("killed-worker", "killed-library", "missing-input", "killed-manager")),
    *(PUBLIC / name for name in ("fork-max-retries", "fork-vault-reads")),
    *(
        EXAMPLES / name
        for name in (
            "upstream-worker-killed-recovery",
            "fork-peer-on",
            "upstream-library-killed",
            "upstream-input-missing",
            "upstream-manager-killed",
        )
    ),
    *LARGE,
]


@pytest.fixture(scope="module", params=RUNS, ids=lambda p: p.name)
def facts(request):
    return derive(read_facts(there(request.param))[0])


def test_recovery_tasks_stand_apart(facts):
    """Their core time and their waits are in no number of the workflow tasks beside them."""
    ledger = facts["core_ledger"].with_columns(core_s=pl.col("cores") * (pl.col("end") - pl.col("start")))
    waits = facts["waits"].filter(pl.col("end").is_not_null())
    of = lambda kind: pl.col("kind").fill_null("") == kind
    made = compute(facts, "categories").tables["main"]
    again = ledger.filter(of("recovery"))["core_s"].sum()
    assert made["recovery_core_s"].sum() == pytest.approx(again, abs=1e-3)
    every = made.select("useful_core_s", "lost_core_s", "cancelled_core_s").sum_horizontal().sum()
    assert every <= ledger.filter(~of("recovery") & pl.col("state").ne("idle"))["core_s"].sum() + 1e-3
    numbers = compute(facts, "wait_states").tables
    counted = dict(numbers["whole"].select("kind", "waits").rows())
    assert numbers["main"]["waits"].sum() <= counted["workflow"] and sum(counted.values()) == len(waits)


# What can be added up over windows side by side, as metric -> table, names of the rows, columns
SUMS = {
    "core_time": ("main", ["use"], ["core_s", "recovery_core_s", "queued_core_s"]),
    "attempts_ended": ("main", ["series"], ["count"]),
    "joins_leaves": ("main", ["series"], ["count"]),
    "wait_states": ("main", ["state"], ["seconds", "waits"]),
    "routes": ("main", ["route", "purpose"], ["transfers", "ok", "failed", "bytes", "seconds"]),
    "throughput": ("main", ["series"], ["bytes"]),
    "peer_transfers": ("main", ["series"], ["count"]),
    "host_matrix": ("main", ["source", "target"], ["transfers", "failed", "bytes"]),
    "cache_hits": ("main", ["kind", "source"], ["inputs", "bytes"]),
    "distribution": ("summary", ["group"], ["n", "sum"]),
    "phases": ("main", ["phase"], ["n", "sum"]),
    "categories": (
        "main",
        ["category"],
        ["tasks", "succeeded", "attempts", "failed_attempts", "useful_core_s", "lost_core_s"],
    ),
    "tries": ("main", ["attempts"], ["tasks"]),
    "recovery": ("main", ["wave"], ["tasks", "attempts"]),
    "libraries": ("main", ["name"], ["sent", "started", "calls"]),
    "hosts": (
        "main",
        ["host"],
        ["attempts", "failed", "core_s", "lost_core_s", "idle_core_s", "sent_bytes", "received_bytes"],
    ),
    "manager": ("main", [], ["checks"]),
    "idle_states": ("time", ["state"], ["core_s"]),
    "host_transfers": (
        "main",
        ["host"],
        [
            "sent",
            "sent_bytes",
            "send_failed",
            "received",
            "received_bytes",
            "receive_failed",
            "from_manager_bytes",
            "avoided",
        ],
    ),
    "file_costs": ("groups", ["origin", "category"], ["transfers", "failed", "moved_bytes", "extra_bytes"]),
    "files_lost": ("totals", ["series"], ["count"]),
}


@pytest.mark.parametrize("name", SUMS)
def test_windows_side_by_side_add_up(facts, name):
    table, by, columns = SUMS[name]
    length = facts["run"]["duration_s"][0]
    cuts = [0, 0.2137 * length, 0.2137 * length, 0.5 * length, 0.9001 * length, length]
    total = lambda frame: frame.select(*by, *columns).group_by(by or pl.lit(0).alias("all")).agg(pl.col(columns).sum())
    whole = total(compute(facts, name).tables[table])
    parts = total(
        pl.concat(
            [compute(facts, name, window).tables[table] for window in zip(cuts, cuts[1:])], how="vertical_relaxed"
        )
    )
    keys = by or ["all"]
    both = whole.join(parts, keys, "full", suffix="_parts", nulls_equal=True, coalesce=True).fill_null(0)
    for column in columns:
        a, b = both[column].to_numpy().astype(float), both[column + "_parts"].to_numpy().astype(float)
        assert np.allclose(a, b, rtol=1e-9, atol=1e-6), (column, both)


@pytest.mark.parametrize("name", METRICS)
def test_output(facts, name):
    """Every metric works on every log, for the whole run, for a part, and for one moment, and fits its description."""
    length = facts["run"]["duration_s"][0]
    metric = METRICS[name]
    assert set(metric.uses) <= {*TABLES, *BESIDE} and set(metric.filters) <= set(FILTERS)
    for window in (None, (0.3 * length, 0.4 * length), (0.5 * length, 0.5 * length), (length, length)):
        result = compute(facts, name, window)
        out = json.loads(json.dumps(result.to_dict(), allow_nan=False))
        assert out["metric"] == name and set(out["tables"]) == set(metric.tables)
        for table, content in out["tables"].items():
            assert [c["name"] for c in content["columns"]] == list(metric.tables[table])
            assert {len(v) for v in content["data"].values()} == {content["rows"]}
        assert 0 <= result.counted <= result.total
        # The same call gives the same rows in the same order
        again = compute(facts, name, window)
        assert all(again.tables[t].equals(result.tables[t]) for t in result.tables)


@pytest.mark.parametrize("name", [n for n in METRICS if METRICS[n].filters])
def test_filters(facts, name):
    """Every filter of a metric works, also with a value that nothing has."""
    values = {
        "kind": ["workflow"],
        "category": facts["attempts"]["category"].drop_nulls().unique().sort().head(1).to_list(),
        "host": facts["sessions"]["host"].head(1).to_list(),
        "worker": facts["sessions"]["worker"].head(1).to_list(),
        "result": ["failed"],
        "reason": ["worker lost"],
    }
    for key in METRICS[name].filters:
        for value in (values[key], [-1] if key == "worker" else ["no such thing"]):
            json.dumps(compute(facts, name, where={key: value}).to_dict(), allow_nan=False)


def test_a_quantity_that_ignores_a_filter_says_so(facts):
    """Waits are those before the attempts that the filter leaves, and sizes of files belong to no machine."""
    host = facts["sessions"]["host"][0] if len(facts["sessions"]) else "none"
    size = compute(facts, "distribution", what="output size", where={"host": [host]})
    assert size.no_effect == ["host"] and size.total == compute(facts, "distribution", what="output size").total
    waits = compute(facts, "distribution", what="waiting", where={"host": [host]})
    sessions = facts["sessions"].filter(pl.col("host") == host)["session"].implode()
    sent = facts["attempts"].filter(pl.col("session").is_in(sessions) & (pl.col("kind") == "workflow"))
    assert waits.no_effect == [] and waits.total <= len(sent)


def test_filter_values_cover_everything(facts):
    whole = compute(facts, "attempts_ended").tables["main"]["count"].sum()
    for key, column in (("category", "category"), ("kind", "kind"), ("result", "result")):
        values = facts["attempts"][column].drop_nulls().unique().to_list()
        assert (
            sum(compute(facts, "attempts_ended", where={key: [v]}).tables["main"]["count"].sum() for v in values)
            == whole
        )
    cores = {row["use"]: row["core_s"] for row in compute(facts, "core_time").tables["main"].iter_rows(named=True)}
    by_host = [
        compute(facts, "core_time", where={"host": [h]}).tables["main"]["core_s"].sum()
        for h in facts["sessions"]["host"].unique().to_list()[:400]
    ]
    if len(by_host) < 400:
        assert abs(sum(by_host) - sum(cores.values())) < 1e-3 * max(1, sum(cores.values())) ** 0.5


def test_states_and_uses_are_the_same_cores(facts):
    """The states of the timeline are the uses of core_time, cut in another way, for the whole run and for a part of it,
    and a filter takes no core away.
    """
    length = facts["run"]["duration_s"][0]
    for window in (None, (0.31 * length, 0.64 * length)):
        use = dict(compute(facts, "core_time", window).tables["main"].select("use", "core_s").rows())
        every = sum(use.values())
        for where in ({}, {"kind": ["recovery"]}, {"result": ["failed"]}, {"result": ["nothing"]}):
            found = compute(facts, "core_states", window, where)
            state = dict(found.tables["time"].select("state", "core_s").rows())
            near = lambda x, y: abs(x - y) <= 1e-6 * max(1, every)
            assert (
                near(sum(state.values()), every)
                and near(state["idle"], use["idle"])
                and ("other" in state) == bool(where)
            )
            if not where:
                assert near(state["failed"], use["lost"]) and near(state["unfinished"], use["unfinished"])
                assert near(state["success"] + state["recovery"] + state["waiting"], use["useful"] + use["waiting"])
            if where == {"result": ["failed"]}:
                assert state["success"] == state["recovery"] == 0 and near(
                    state["failed"] + state["waiting"] + state["idle"] + state["other"], every
                )
            by_use = dict(compute(facts, "core_time", window, where).tables["main"].select("use", "core_s").rows())
            assert near(sum(by_use.values()), every) and near(by_use.get("other", 0), state.get("other", 0))


def test_choices(facts):
    """The values of each filter, with counts that are those of the table of the attempts."""
    rows = compute(facts, "choices").tables["main"]
    attempts = facts["attempts"].join(facts["sessions"].select("session", "worker", "host"), "session")
    for name in ("kind", "category", "result", "reason", "host", "worker"):
        ours = dict(rows.filter(pl.col("filter") == name).select("value", "attempts").rows())
        assert ours == {str(v): n for v, n in attempts[name].drop_nulls().value_counts().iter_rows()}


def test_unknown_names_are_refused(facts):
    for bad in (
        lambda: compute(facts, "core_time", (5, 1)),
        lambda: compute(facts, "core_time", where={"color": ["red"]}),
        lambda: compute(facts, "core_time", most=3),
        lambda: compute(facts, "progress", where={"host": ["x"]}),
        lambda: compute(facts, "distribution", what="mood"),
    ):
        with pytest.raises(ValueError):
            bad()
    with pytest.raises(KeyError):
        compute(facts, "no_such_metric")


def test_the_cores_in_use_have_their_own_lowest_and_highest_number(tmp_path):
    """There is always an attempt, first one that succeeds and then one that fails, so the lowest number is not 0."""
    log = Log()
    worker = log.join(0)
    log.run(1, 4, 1, worker)
    log.submit(0, 2)
    log.send(5, 2, worker)
    log.done(5, 9, 2, worker, exit_code=1)
    (facts,) = read_facts(log.write(tmp_path, 10))

    def levels(series, *window):
        whole = compute(facts, "core_states", window).tables["whole"]
        return whole.filter(pl.col("series") == series).select("low", "high").row(0)

    assert [levels(name, 2, 8) for name in ("success", "in use", "connected")] == [(0, 1), (1, 2), (4, 4)]
    assert levels("in use", 2, 10) == (0, 2)


def test_different_ways_to_the_same_number(facts):
    """Metrics that show the same thing in two forms agree."""
    length = facts["run"]["duration_s"][0]
    time = {row["use"]: row["core_s"] for row in compute(facts, "core_time").tables["main"].iter_rows(named=True)}
    width = pl.col("end") - pl.col("start")
    use = dict(
        compute(facts, "core_states").tables["main"].group_by("series").agg((pl.col("mean") * width).sum()).rows()
    )
    sums = {
        **{name: time[name] for name in ("idle", "cancelled", "unfinished")},
        "failed": time["lost"],
        "connected": sum(time.values()),
        "in use": sum(time.values()) - time["idle"],
    }
    for name, value in sums.items():
        assert abs(value - use[name]) <= 1e-6 * max(1, sums["connected"])
    machines = compute(facts, "machine_map")
    machines = (
        machines.tables["main"]
        .join(machines.tables["times"], "bucket")
        .select(all=(pl.col("cores") * width).sum(), busy=(pl.col("cores") * width * pl.col("busy").fill_null(0)).sum())
        .row(0)
    )
    assert np.allclose(
        machines, (sum(time.values()), sum(time.values()) - time["idle"]), rtol=1e-4, atol=1e-3
    )  # its parts are rounded for the page
    hosts = compute(facts, "hosts").tables["main"]
    assert abs(hosts["core_s"].sum() - sum(time.values())) < 1e-3 and hosts["sessions"].sum() == len(facts["sessions"])
    ended = compute(facts, "attempts_ended").tables["main"]
    assert ended["count"].sum() == facts["attempts"]["end"].count() == hosts["attempts"].sum()
    moved = compute(facts, "throughput").tables["main"]["bytes"].sum()
    assert abs(moved - compute(facts, "routes").tables["main"]["bytes"].sum()) <= 1e-6 * max(1, moved)
    # One moment against a plain count
    for at in (0.25 * length, 0.61 * length):
        now = compute(facts, "moment", at=at).tables
        a = facts["attempts"]
        assert len(now["running"]) == len(a.filter((pl.col("dispatched") <= at) & (pl.col("end").fill_null(1e18) > at)))
        state = facts["cluster"].filter(pl.col("time") <= at)
        if len(state):
            last = state.row(-1, named=True)
            assert (now["workers"]["cores"].sum(), len(now["queued"])) == (last["cores"], last["waiting"])


def test_buckets():
    """The buckets against a sum over very small steps, with values that open and close at random."""
    r = np.random.default_rng(3)
    start = np.round(r.uniform(0, 90, 300), 2)
    end = np.round(start + r.exponential(4, 300), 2).clip(max=100)
    weight = r.integers(1, 5, 300).astype(float)
    bounds, width = edges(3.0, 97.5)
    time, lines = lines_by(["all"], np.zeros(300, np.int64), start, end, weight)
    mean, low, high = bucketed(time, lines["all"], bounds)
    for n, (a, b) in enumerate(zip(bounds, bounds[1:])):
        t = np.arange(round(a * 100), round(b * 100)) / 100 + 0.005
        value = (weight * ((start <= t[:, None]) & (t[:, None] < end))).sum(axis=1)
        assert np.allclose((mean[n], low[n], high[n]), (value.mean(), value.min(), value.max()))


@pytest.mark.parametrize(
    "weights",
    [[1, 2, 8], [0.25, 1 / 3, 1.5], np.random.default_rng(1).uniform(0, 4, 5000)],
    ids=["whole", "parts", "many"],
)
def test_lines_that_are_sorted_together(weights):
    """One sort for all names against a sum for each name, with many starts and ends at the same moment and at the
    edges.
    """
    r = np.random.default_rng(5)
    start = np.round(r.uniform(0, 90, 900), 1)
    frame = pl.DataFrame(
        {
            "start": start,
            "end": np.round(start + r.exponential(4, 900), 1).clip(max=100),
            "weight": r.choice(weights, 900).astype(float),
            "name": r.choice(["a", "b"], 900),
        }
    )
    groups = {name: frame.filter(pl.col("name") == name) for name in ("a", "b", "nothing")}
    for window in ((0, 100), (3, 97.5), (20.1, 20.4)):
        bounds, _ = edges(*window)
        found = series_of(groups, bounds, weight="weight", total="all")
        for name, rows in {**groups, "all": frame}.items():
            for n, (a, b) in enumerate(zip(bounds, bounds[1:])):
                t = np.unique(
                    np.concatenate(
                        [[a], *(rows[c].filter((rows[c] > a) & (rows[c] < b)).to_numpy() for c in ("start", "end"))]
                    )
                )
                value = (
                    rows["weight"].to_numpy()
                    * ((rows["start"].to_numpy() <= t[:, None]) & (t[:, None] < rows["end"].to_numpy()))
                ).sum(axis=1)
                expected = ((value * np.diff(np.append(t, b))).sum() / (b - a), value.min(), value.max())
                assert np.allclose([line[n] for line in found[name]], expected), (name, window, n)
    assert set(series_of({"a": frame.clear()}, bounds, total="all")) == {"a", "all"}


def test_a_line_does_not_fall_at_the_end(facts):
    """Workers that stay are there up to the end of the last bucket."""
    last = facts["sessions"]["end"] >= facts["run"]["duration_s"][0] - 1e-6
    if not last.any():
        pytest.skip("all workers left before the end")
    assert compute(facts, "workers_connected").tables["main"]["low"][-1] > 0


def test_the_whole_window(facts):
    """The tables for the whole window against the buckets, the core time, and the attempts themselves."""
    length = facts["run"]["duration_s"][0]
    window = (0.21 * length, 0.83 * length)
    held = dict(compute(facts, "core_time", window).tables["main"].select("use", "core_s").iter_rows())
    whole = {r["series"]: r for r in compute(facts, "core_states", window).tables["whole"].iter_rows(named=True)}
    for use, name in (("idle", "idle"), ("lost", "failed"), ("cancelled", "cancelled"), ("unfinished", "unfinished")):
        assert whole[name]["mean"] * (window[1] - window[0]) == pytest.approx(held[use], abs=1e-3)
    assert whole["connected"]["mean"] * (window[1] - window[0]) == pytest.approx(sum(held.values()), abs=1e-3)
    by_reason, by_result = (
        compute(facts, "attempts_ended", window, by=by).tables["totals"] for by in ("reason", "result")
    )
    ended = facts["attempts"].filter(pl.col("end").is_between(*window, closed="left"))
    assert by_reason["count"].sum() == by_result["count"].sum() == len(ended)
    assert dict(by_result.iter_rows()).get("failed", 0) == (ended["result"] == "failed").sum()
    with pytest.raises(ValueError):
        compute(facts, "attempts_ended", by="colour")


def test_edges():
    for a, b in ((0, 0.5), (0, 2040.94), (17.3, 32137.98), (0, 432000), (5, 5), (100, 100.013)):
        bounds, width = edges(a, b)
        assert bounds[0] == a and bounds[-1] == b and len(bounds) <= 202 and (np.diff(bounds) > 0).all() or a == b
        # Inner edges stand on multiples of the width, so a window that moves keeps its buckets
        assert np.allclose(bounds[1:-1] / width, np.round(bounds[1:-1] / width))
    assert edges(0, 1000)[1] == edges(500, 1500)[1]


# The numbers of the acceptance table, now out of the metrics


@pytest.mark.parametrize("name", ["trijet", "lpc"])
def test_real_numbers(name):
    from tests.test_acceptance import FILLABLE, LEDGER, WANTED

    facts, want = read_facts(there(REAL / name))[0], WANTED[name]
    use = {row["use"]: row for row in compute(facts, "core_time").tables["main"].iter_rows(named=True)}
    assert {k: round(100 * use[k.split(" ")[0]]["share"], 1) for k in LEDGER[name]} == LEDGER[name]
    assert round(sum(row["core_s"] for row in use.values())) == want["core seconds"]
    assert round(100 * use["idle"]["queued_core_s"] / use["idle"]["core_s"], 1) == FILLABLE[name]
    ended = dict(
        compute(facts, "attempts_ended", where={"kind": ["workflow"]})
        .tables["main"]
        .group_by("series")
        .agg(pl.col("count").sum())
        .filter(pl.col("count") > 0)
        .rows()
    )
    assert ended == {"success": want["attempts"] - want["attempts failed"], **want["failure reasons"]}
    joins = dict(compute(facts, "joins_leaves").tables["main"].group_by("series").agg(pl.col("count").sum()).rows())
    assert joins == {"joined": want["sessions"], **want["leaves"]}
    peers = compute(facts, "peer_transfers")
    assert peers.total == want["peer transfers"] and peers.tables["places"]["ok"].sum() == want["peer transfers ok"]
    causes = dict(peers.tables["errors"].group_by("cause").agg(pl.col("transfers").sum()).rows())
    assert causes.get("connection refused", 0) == want["refused"]
    waves = compute(facts, "recovery").tables["main"]
    assert (waves["tasks"].sum(), waves["done"].sum(), waves["attempts"].sum(), waves["failed"].sum()) == tuple(
        want[k] for k in ("recovery tasks", "recovery done", "recovery attempts", "recovery failed")
    )
    libraries = compute(facts, "libraries").tables["main"]
    assert [libraries["sent"].sum(), libraries["started"].sum()] == want["libraries"]
    assert compute(facts, "tries").tables["most"]["attempts"][0] == want["most attempts of a task"]
    assert compute(facts, "lifetimes").tables["main"].filter(~pl.col("used")).height == want["sessions without a task"]


def test_a_table_that_a_metric_does_not_name():
    tables = TablesInUse(METRICS["tries"], {name: None for name in TABLES})
    assert "tasks" in tables and "waits" not in tables
    with pytest.raises(LookupError, match="tries reads the table waits, which has to stand in its uses"):
        tables["waits"]
