"""Metrics against plain loops over the rows of the facts, which share no code with them."""

import collections
import random
import statistics

import pytest

from taskvine_report.cache import CachedTables
from taskvine_report.facts import read_facts
from taskvine_report.metrics import compute
from taskvine_report.server.tables import about_workers
from tests.logs import EXAMPLES, INVENTED, LARGE, PUBLIC, there

LOGS = [
    *(INVENTED / name for name in ("killed-worker", "killed-library", "missing-input", "failures", "killed-manager")),
    *(PUBLIC / name for name in ("fork-lose-worker", "fork-vault-reads")),
    *(EXAMPLES / name for name in ("upstream-worker-killed-recovery", "fork-peer-on")),
    *LARGE,
]
SOME = 40  # cells or buckets that are counted again, chosen by chance


@pytest.fixture(scope="module", params=LOGS, ids=lambda log: log.name)
def facts(request):
    return CachedTables(read_facts(there(request.param))[0])


@pytest.fixture(params=[(0, 1), (0.21, 0.64)], ids=["whole run", "a part"])
def window(request, facts):
    length = facts["run"]["duration_s"][0]
    return length * request.param[0], length * request.param[1]


def rows_of(facts, table, **where):
    """Rows as dictionaries, with times that are whole microseconds like the edges of the steps."""
    plain = lambda r: {c: round(v, 6) if type(v) is float else v for c, v in r.items()}
    return [plain(r) for r in facts[table].iter_rows(named=True) if all(r[c] == v for c, v in where.items())]


def chosen(rows):
    return random.Random(5).sample(rows, min(len(rows), SOME))


def mean_of(spans, start, end):
    """The mean over a time of the weights of spans, which are a start, an end and a weight."""
    return sum(w * max(0, min(e, end) - max(s, start)) for s, e, w in spans) / (end - start)


def highest_of(spans, start, end):
    """The highest sum of weights from a start up to before an end."""
    near = [span for span in spans if span[0] < end and span[1] > start]
    moments = {start, *(s for s, _, _ in near if s > start)}
    return max(sum(w for s, e, w in near if s <= t < e) for t in moments)


def close(value):
    return pytest.approx(value, rel=1e-6, abs=2e-4)


def spans_of_stages(facts):
    """{stage: [(start, end, 1, session)]} of all attempts."""
    length, over = facts["run"]["duration_s"][0], {r["session"]: r["end"] for r in rows_of(facts, "sessions")}
    spans = collections.defaultdict(list)
    for a in rows_of(facts, "attempts"):
        last = min(length if a["end"] is None else a["end"], over.get(a["session"], length))
        at = lambda column, a=a, last=last: last if a[column] is None else min(a[column], last)
        heard = at("finished")
        if a["exec_start"] is None:
            steps = [("times not known", a["dispatched"], heard)]
        else:
            begun, ended = at("exec_start"), at("exec_end")
            steps = [("sent", a["dispatched"], begun), ("running", begun, ended), ("ended there", ended, heard)]
        for stage, start, end in [*steps, ("retrieval", heard, last)]:
            if end > start:
                spans[stage].append((start, end, 1, a["session"]))
    return spans


def test_attempt_stages(facts, window):
    spans = spans_of_stages(facts)
    result = compute(facts, "attempt_stages", window).tables
    for r in chosen(result["main"].rows(named=True)):
        mine = [span[:3] for span in spans[r["series"]]]
        assert r["mean"] == close(mean_of(mine, r["start"], r["end"])), r
    for r in result["whole"].rows(named=True):
        assert r["mean"] == close(mean_of([span[:3] for span in spans[r["series"]]], *window)), r


def test_attempts_sent(facts, window):
    found, (a, b) = collections.Counter(), window
    length = facts["run"]["duration_s"][0]
    for r in rows_of(facts, "attempts"):
        if a <= r["dispatched"] < b or r["dispatched"] == b == length:
            found["recovery" if r["kind"] == "recovery" else "first" if r["try"] == 1 else "again"] += 1
    result = compute(facts, "attempts_sent", window).tables
    assert dict(result["totals"].rows()) == {name: found[name] for name in ("first", "again", "recovery")}


def values_in_order(facts, what):
    """[(since, number, try, value)] in the whole run."""
    attempts = rows_of(facts, "attempts", kind="workflow")
    if what == "execution":
        return [(a["ready"], a["task"], a["try"], a["ran_s"]) for a in attempts if a["result"] == "success"]
    if what == "retrieval":
        ended = [a for a in attempts if a["finished"] is not None and a["end"] is not None]
        return [(a["ready"], a["task"], a["try"], a["end"] - a["finished"]) for a in ended]
    if what == "response":
        done = [t for t in rows_of(facts, "tasks", kind="workflow") if t["done"] is not None]
        return [(t["created"], t["task"], None, t["done"] - t["created"]) for t in done]
    files = [f for f in rows_of(facts, "files") if f["first_copy"] is not None]
    if what == "most copies":
        return [(f["first_copy"], f["file"], None, f["most_copies"]) for f in files]
    return [(f["first_copy"], f["file"], None, f["kept_s"]) for f in files if f["kind"] != "temp"]


@pytest.mark.parametrize("what", ["execution", "retrieval", "response", "most copies", "other retention"])
def test_one_by_one(facts, what):
    known = [v for v in values_in_order(facts, what) if v[3] is not None]
    made = compute(facts, "one_by_one", what=what, most=10**9).tables["main"]
    made = [r for r in made.rows(named=True) if r["series"] == what]
    assert all(r["count"] == 1 and r["low"] == r["p50"] == r["high"] for r in made)
    assert {(r["number"], r["try"]): close(r["high"]) for r in made} == {(n, t): v for _, n, t, v in known}
    since = {(n, t): s for s, n, t, _ in known}
    order = [since[r["number"], r["try"]] for r in sorted(made, key=lambda r: r["place"])]
    assert order == sorted(order)
    together = compute(facts, "one_by_one", what=what, most=7).tables["main"]
    values = {r["place"]: r["high"] for r in made}
    for r in together.rows(named=True):
        if r["series"] == what and what != "execution":
            mine = [values[place] for place in range(r["place"], r["place"] + r["count"])]
            assert (r["low"], r["p50"], r["high"]) == (min(mine), close(statistics.median(mine)), max(mine))
    assert sum(r["count"] for r in together.rows(named=True) if r["series"] == what) == len(known)
    spread = compute(facts, "distribution", what=what).tables["summary"]
    whole = [r for r in spread.rows(named=True) if r["group"] == "all"]
    assert not known or (whole[0]["n"], whole[0]["max"]) == (len(known), close(max(v[3] for v in known)))


def test_bars_of_counted_things_have_whole_edges(facts):
    copies = collections.Counter(f["most_copies"] for f in rows_of(facts, "files") if f["first_copy"] is not None)
    for r in compute(facts, "distribution", what="most copies").tables["main"].rows(named=True):
        if r["low"] is not None:
            assert r["low"] == int(r["low"]) and r["high"] == int(r["high"])
            assert r["count"] == sum(n for copies_, n in copies.items() if r["low"] <= copies_ < r["high"])


def test_copied_bytes(facts, window):
    made = {f["file"] for f in rows_of(facts, "files") if f["producer"] is not None}
    events, seen = [], set()
    for r in sorted(rows_of(facts, "replicas"), key=lambda r: r["start"]):
        first, size = r["file"] not in seen, r["bytes"] or 0
        seen.add(r["file"])
        events.append(
            (r["start"], {"copies": size, "files": size * first, "made": size * (first and r["file"] in made)})
        )
    result = compute(facts, "copied_bytes", window).tables
    for r in chosen(result["main"].rows(named=True)):
        assert r["low"] == close(sum(e[r["series"]] for t, e in events if t <= r["start"])), r
    for r in result["whole"].rows(named=True):
        last = [e[r["series"]] for t, e in events if t < window[1] or window[1] == facts["run"]["duration_s"][0]]
        assert r["high"] == close(sum(last)), r


@pytest.mark.parametrize("what", ["running", "retrieval", "incoming", "outgoing", "cached"])
def test_worker_map(facts, window, what):
    length = facts["run"]["duration_s"][0]
    worker = {s["session"]: s["worker"] for s in rows_of(facts, "sessions")}
    spans = collections.defaultdict(list)
    if what in ("running", "retrieval"):
        for start, end, weight, session in spans_of_stages(facts)[what]:
            spans[worker.get(session)].append((start, end, weight))
    elif what == "cached":
        for r in rows_of(facts, "replicas"):
            end = length if r["end"] is None else r["end"]
            spans[worker[r["session"]]].append((r["start"], end, r["bytes"] or 0))
    else:
        side = {"incoming": "dest_session", "outgoing": "source_session"}[what]
        for t in rows_of(facts, "transfers"):
            start, end = t["requested"] if t["started"] is None else t["started"], t["ended"]
            spans[worker.get(t[side])].append((start, length if end is None else end, 1))
    result = compute(facts, "worker_map", window, what=what, most=10**9).tables
    about = {r["row"]: r["first"] for r in result["rows"].rows(named=True)}
    times = {r["bucket"]: (r["start"], r["end"]) for r in result["times"].rows(named=True)}
    assert sorted(about.values()) == sorted({s["worker"] for s in rows_of(facts, "sessions")})
    filled = [r for r in result["main"].rows(named=True) if r["high"]]
    for r in [*chosen(filled), *chosen(result["main"].rows(named=True))]:
        mine, at = spans[about[r["row"]]], times[r["bucket"]]
        # Times are a microsecond off at most, and one sum goes through all workers, so a few bytes carry its rounding
        most = (
            2e-3
            + 1e-9 * (result["whole"]["mean"][0] or 0)
            + 4e-6 * sum(w for s, e, w in mine if s < at[1] and e > at[0]) / (at[1] - at[0])
        )
        assert r["mean"] == pytest.approx(mean_of(mine, *at), rel=1e-5, abs=most), (r, at)
        assert r["high"] == close(highest_of(mine, *at)), (r, at)
    few = compute(facts, "worker_map", window, what=what, most=3).tables
    total = lambda t: sum(r["mean"] * (times[r["bucket"]][1] - times[r["bucket"]][0]) for r in t.rows(named=True))
    assert total(few["main"]) == pytest.approx(total(result["main"]), rel=1e-3, abs=0.5)
    assert few["rows"]["workers"].sum() == len(about) and len(few["rows"]) <= 3


def links_of(facts):
    """{task: {another task that made files for it: those files}}"""
    tasks = {t["task"] for t in rows_of(facts, "tasks", kind="workflow")}
    maker = {f["file"]: f["producer"] for f in rows_of(facts, "files")}
    needs = {task: collections.defaultdict(set) for task in tasks}
    for r in rows_of(facts, "task_files", direction="input"):
        made_by = maker.get(r["file"])
        if r["task"] in tasks and made_by in tasks and made_by != r["task"]:
            needs[r["task"]][made_by].add(r["file"])
    return needs


def steps_from(task, needs, gives):
    """{task: steps} of all tasks that hang together with one."""
    steps, now = {task: 0}, [task]
    while now:
        near = {other for t in now for other in (*needs[t], *gives[t])} - set(steps)
        steps.update(dict.fromkeys(near, steps[now[0]] + 1))
        now = list(near)
    return steps


def gives_of(needs):
    gives = collections.defaultdict(set)
    for task, others in needs.items():
        for other in others:
            gives[other].add(task)
    return gives


def test_task_links(facts):
    needs = links_of(facts)
    gives, result = gives_of(needs), compute(facts, "task_links", most=10**9).tables
    for name, others in (("before", needs), ("after", gives)):
        found = {r["number"]: r["high"] for r in result["order"].rows(named=True) if r["direction"] == name}
        assert found == {task: len(others[task]) for task in needs}
        bars = [r for r in result["bars"].rows(named=True) if r["direction"] == name]
        assert sum(r["count"] for r in bars) == len(needs)
        of_bar = lambda r: sum(r["low"] <= n < r["high"] for n in found.values())
        assert all(r["count"] == of_bar(r) for r in bars if r["low"] is not None)
        if needs:
            summary = next(r for r in result["summary"].rows(named=True) if r["direction"] == name)
            assert summary["max"] == max(found.values()) and summary["p50"] == statistics.median(found.values())
    groups, left = [], set(needs)
    while left:
        groups.append(set(steps_from(min(left), needs, gives)))
        left -= groups[-1]
    whole = result["whole"].row(0, named=True)
    assert (whole["groups"], whole["alone"]) == (len(groups), sum(len(g) == 1 for g in groups))
    assert dict(result["sizes"].rows()) == collections.Counter(map(len, groups))
    for r in result["groups"].rows(named=True):
        mine = next(g for g in groups if r["task"] in g)
        between = {file for task in mine for files in needs[task].values() for file in files}
        failed = sum(t["failed_attempts"] for t in rows_of(facts, "tasks") if t["task"] in mine)
        assert (r["tasks"], r["files"], r["failed_attempts"]) == (len(mine), len(between), failed)


def test_task_graph(facts):
    needs, size = links_of(facts), {f["file"]: f["bytes"] or 0 for f in rows_of(facts, "files")}
    gives = gives_of(needs)
    for task in random.Random(5).sample(sorted(needs), min(len(needs), 5)):
        result, steps = compute(facts, "task_graph", task=task, most=12).tables, steps_from(task, needs, gives)
        nodes = {r["task"]: r["steps"] for r in result["nodes"].rows(named=True)}
        assert nodes.items() <= steps.items() and len(nodes) == min(12, len(steps))
        assert max(nodes.values()) <= min((n for t, n in steps.items() if t not in nodes), default=10**9)
        edges = {(r["source"], r["target"]): (r["files"], r["bytes"]) for r in result["edges"].rows(named=True)}
        assert edges == {
            (one, other): (len(files), sum(size[f] for f in files))
            for other in nodes
            for one, files in needs[other].items()
            if one in nodes
        }
        assert result["whole"].row(0)[0::2] == (task, len(steps))
    nobody = compute(facts, "task_graph", task=10**9).tables
    assert not len(nobody["nodes"]) and not len(nobody["edges"]) and nobody["whole"]["task"][0] is None


def test_what_the_list_says_about_workers(facts):
    worker = {s["session"]: s["worker"] for s in rows_of(facts, "sessions")}
    length, attempts, copies = (
        facts["run"]["duration_s"][0],
        collections.defaultdict(list),
        collections.defaultdict(list),
    )
    for a in rows_of(facts, "attempts"):
        attempts[worker.get(a["session"])].append(a)
    for r in rows_of(facts, "replicas"):
        copies[worker[r["session"]]].append(r)
    for w, r in chosen(list(zip(facts["workers"]["worker"], about_workers(facts).rows(named=True), strict=True))):
        good = [a["ran_s"] for a in attempts[w] if a["result"] == "success" and a["ran_s"] is not None]
        assert r["connected_s"] == close(
            sum(s["end"] - s["connected"] for s in rows_of(facts, "sessions") if s["worker"] == w)
        )
        assert r["failed_attempts"] == sum(a["result"] == "failed" for a in attempts[w])
        assert r["ran_s"] == close(sum(good))
        assert r["ran_mean_s"] == (close(sum(good) / len(good)) if good else None)
        assert r["cached_files"] == len({c["file"] for c in copies[w]})
        spans = [(c["start"], length + 1 if c["end"] is None else c["end"], c["bytes"] or 0) for c in copies[w]]
        assert r["most_bytes"] == (highest_of(spans, 0, length + 1) if spans else 0)
