"""The performance log beside the debug log, which is read strictly and shown only when it belongs to the run."""

import json
import os
import shutil

import polars as pl
import pytest

from taskvine_report import cli, store
from taskvine_report.facts import performance
from taskvine_report.facts.performance import Unreadable, read_rows
from taskvine_report.metrics import METRICS, columns_used, compute
from taskvine_report.server import create_app
from tests.logs import INVENTED, copied
from tests.simulate import NAMES, START, performance_line, performance_log

# Seconds since the start, then the counters in the order of the names from time_send on, and the three capacities
ROWS = [
    (0.004, 0, 0, 0, 0, 0, 0, 0, 10, 10, 10),
    (2.004, 0.5, 0.1, 0.1, 0.1, 0.7, 0.4, 0.2, 10, 40, 12),
    (3.004, 1.3, 0.1, 0.1, 0.1, 0.8, 0.5, 0.6, 20, 30, 13),
    (5.004, 1.3, 0.3, 0.1, 0.1, 2.5, 0.6, 0.6, 25, 50, 15),
]


@pytest.fixture
def run(tmp_path):
    return copied(INVENTED / "killed-worker", tmp_path / "run")


def write(run, text):
    path = run / "vine-logs" / "performance"
    path.write_text(text)
    return path


def spent(facts, window=None):
    return dict(compute(facts, "manager_time", window).tables["time"].select("series", "spent_s").iter_rows())


# ------------------------------------------------------------------------------------------------------ the reader


def test_rows(tmp_path):
    path = tmp_path / "performance"
    path.write_text(performance_log(ROWS))
    rows = read_rows(path)
    assert len(rows) == 4 and rows["time_send"].to_list() == [0, 500_000, 1_300_000, 1_300_000]
    assert rows["capacity_weighted"].to_list() == [10, 12, 13, 15]


def test_other_versions_of_taskvine(tmp_path):
    """Columns are found by their names.  Old versions lack some, and for some days the header had one too many."""
    path, whole = tmp_path / "performance", performance_log(ROWS).splitlines()
    place = NAMES.index("time_scheduling")
    cells = [w.removeprefix("# ").split() for w in whole]
    without = [" ".join(c[:place] + c[place + 1 :]) for c in cells]
    path.write_text("# " + "\n".join(without) + "\n")
    rows = read_rows(path)
    assert "time_scheduling" not in rows.columns and rows["capacity_tasks"].to_list() == [10, 10, 20, 25]

    place = NAMES.index("tasks_recovery")
    path.write_text("\n".join([whole[0], *(" ".join(c[:place] + c[place + 1 :]) for c in cells[1:])]) + "\n")
    assert read_rows(path)["time_send"].to_list() == [0, 500_000, 1_300_000, 1_300_000]

    swapped = [" ".join(reversed(c)) for c in cells]
    path.write_text("# " + "\n".join(swapped) + "\n")
    assert read_rows(path)["time_polling"].to_list() == [0, 700_000, 800_000, 2_500_000]


def test_what_is_sound_is_read(tmp_path):
    """A cut last line, a word in the place of a number and a wrong number take only their own row with them."""
    path = tmp_path / "performance"
    path.write_text(
        performance_log(ROWS) + performance_line((6.004, 1.4, 0.3, 0.1, 0.1, 2.6, 0.6, 0.6, 25, 50, 15))[:-1]
    )
    assert len(read_rows(path)) == 4
    path.write_text(performance_log(ROWS) + "17900\n\n")
    assert len(read_rows(path)) == 4
    lines = performance_log(ROWS).splitlines()
    for new in ("13x", "13000000000", "nan", "", "3"):
        path.write_text("\n".join([*lines[:3], lines[3].replace("1300000", new, 1), lines[4]]) + "\n")
        # One that is too small could also mean that the row before is too large, so both are left out
        assert read_rows(path)["time_polling"].to_list() == [0, 700_000, 2_500_000][:: 2 if new == "3" else 1], new


@pytest.mark.parametrize(
    "text, why",
    [
        ("", "no whole line"),
        ("no end of the line", "no whole line"),
        ("1 2 3\n", "names of the columns"),
        ("# timestamp time_send\n1 2\n", "no column time_application"),
        (performance_log([]), "no row with numbers"),
        (performance_log([ROWS[2], ROWS[3], ROWS[0], ROWS[1]]), "gets smaller"),
    ],
)
def test_what_cannot_be_read_says_why(tmp_path, text, why):
    path = tmp_path / "performance"
    path.write_text(text)
    with pytest.raises(Unreadable, match=why):
        read_rows(path)


def about(start, offset=0.0):
    return {"start_epoch": start, "utc_offset_s": offset}


def test_it_belongs_to_the_manager_that_began_with_it(tmp_path):
    path = tmp_path / "performance"
    path.write_text(performance_log(ROWS))
    first = lambda runs, number: performance.read(path, runs, number)["time"][0]
    assert first([about(START)], 0) == pytest.approx(0.004, abs=1e-5)
    # Two managers of one process write into one file, which has only the last one
    two = [about(START - 0.2), about(START)]
    assert first(two, 1) == pytest.approx(0.004, abs=1e-5)
    with pytest.raises(Unreadable, match="another one"):
        first(two, 0)
    with pytest.raises(Unreadable, match="another one"):
        first([about(START - 5)], 0)
    # A debug log that does not say its time zone counts local time as UTC
    assert first([about(START - 5 * 3600, None)], 0) == pytest.approx(0.004, abs=1e-5)
    with pytest.raises(Unreadable, match="another one"):
        first([about(START - 5 * 3600)], 0)


# ------------------------------------------------------------------------------------------------------ the numbers


def test_where_the_time_went(run):
    write(run, performance_log(ROWS))
    facts = store.open_log(run).runs[0]
    length = facts["run"]["duration_s"][0]
    found = spent(facts)
    expected = {
        "application": 0.6,
        "choosing": 0.6,
        "sending": 0.7,
        "receiving": 0.3,
        "status": 0.1,
        "internal": 0.1,
        "polling": 2.5,
        "not recorded": length - 4.9,
    }
    assert found == pytest.approx(expected, abs=1e-4)
    # Between two rows the time is spread evenly, and time ranges side by side add up
    part = spent(facts, (2.504, 4.004))
    assert part["sending"] == pytest.approx(0.2, abs=1e-4) and part["choosing"] == pytest.approx(0.2, abs=1e-4)
    assert part["polling"] == pytest.approx(0.05 + 0.85, abs=1e-4)
    parts = [spent(facts, pair) for pair in ((0, 1.7), (1.7, 3.3), (3.3, length))]
    assert {name: sum(p[name] for p in parts) for name in expected} == pytest.approx(expected, abs=1e-4)
    main = compute(facts, "manager_time").tables["main"]
    sums = main.group_by("start").agg(pl.col("mean").sum())["mean"]
    assert sums.to_list() == pytest.approx([1] * len(sums))


def test_a_part_that_goes_on_while_a_row_is_written(run):
    """The row lacks this part and the next one has more than fits, so the two are one, and nothing is scaled."""
    rows = [ROWS[0], (2.004, 0, 0, 0, 0, 0, 0, 0, 10, 10, 10), (3.004, 0, 0, 0, 0, 0.9, 2.1, 0, 10, 10, 10)]
    write(run, performance_log(rows))
    facts = store.open_log(run).runs[0]
    main = compute(facts, "manager_time", (0.004, 3.004)).tables["main"]
    assert main["mean"].max() <= 1
    by = {name: part["mean"].mean() for (name,), part in main.partition_by("series", as_dict=True).items()}
    assert by["application"] == pytest.approx(0.7, abs=1e-3) and by["polling"] == pytest.approx(0.3, abs=1e-3)
    assert by["not recorded"] == pytest.approx(0, abs=1e-3)


def test_a_taskvine_that_does_not_count_the_choice_of_workers(run):
    place, lines = (
        NAMES.index("time_scheduling"),
        [w.removeprefix("# ").split() for w in performance_log(ROWS).splitlines()],
    )
    write(run, "# " + "\n".join(" ".join(c[:place] + c[place + 1 :]) for c in lines) + "\n")
    found = spent(store.open_log(run).runs[0])
    assert "choosing" not in found and found["sending"] == pytest.approx(1.3, abs=1e-4)


def test_capacity(run):
    write(run, performance_log(ROWS))
    facts = store.open_log(run).runs[0]
    whole = compute(facts, "manager_capacity", (2.004, 4.004)).tables["whole"]
    assert dict(whole.select("series", "mean").iter_rows()) == pytest.approx(
        {"last": 35, "weighted": 12.5, "recent": 15}, abs=0.01
    )


def test_every_column_has_a_name_of_the_log():
    for name, metric in METRICS.items():
        assert bool(columns_used(name)) == ("performance" in metric.uses)
        assert set(columns_used(name)) <= set(NAMES)


# --------------------------------------------------------------------------------- the pages, the command, the files


@pytest.mark.parametrize(
    "text", [None, "", "no log at all\n", performance_log(ROWS, start=START + 50), performance_log([])]
)
def test_without_one_of_this_manager_nothing_is_said(run, tmp_path, text, capsys):
    """No card, no word and no other number, whatever is wrong with it."""
    shutil.copytree(run, tmp_path / "plain" / "run")
    if text is not None:
        write(run, text)
    client = create_app([run]).test_client()
    store.open_log(run)
    (entry,) = client.get("/api/v2/runs").json["runs"]
    assert client.get(f"/api/v2/runs/{entry['id']}").json["performance"] is False
    said = []
    for folder in (run, tmp_path / "plain" / "run"):
        for way in (["--summary"], ["--export", "--csv"]):
            assert cli.report(["--debug-logs", str(folder), *way]) == 0
        out, err = capsys.readouterr()
        said.append(out.replace(str(folder), "RUN"))
        assert not err and "performance" not in said[-1] and "manager-time" not in said[-1]
    assert said[0] == said[1]
    assert {p.name for p in (run / "figures").iterdir()} == {
        p.name for p in (tmp_path / "plain" / "run" / "figures").iterdir()
    }


def test_with_one_there_is_a_card_a_figure_and_numbers(run, capsys):
    write(run, performance_log(ROWS))
    client = create_app([run]).test_client()
    store.open_log(run)
    (entry,) = client.get("/api/v2/runs").json["runs"]
    assert client.get(f"/api/v2/runs/{entry['id']}").json["performance"] is True
    assert cli.report(["--debug-logs", str(run), "--export", "--csv", "--format", "pdf"]) == 0
    assert {"manager-time.pdf", "manager-time.csv"} <= {p.name for p in (run / "figures").iterdir()}
    frame = pl.read_csv(run / "figures" / "manager-time.csv")
    assert any("choosing workers" in str(value) for value in (*frame.columns, *frame.row(0)))


def test_a_log_that_appears_or_grows_is_noticed(run, monkeypatch):
    """The page opens the run again, and the debug log is not parsed again for it."""
    store.open_log(run)
    monkeypatch.setattr(store, "parse", lambda *_: pytest.fail("the debug log was parsed again"))
    client = create_app([run]).test_client()
    (entry,) = client.get("/api/v2/runs").json["runs"]
    address = f"/api/v2/runs/{entry['id']}"
    versions, sending = [], []
    for rows in (None, ROWS[:2], ROWS):
        if rows:
            write(run, performance_log(rows))
        answer = client.get(address).json
        versions.append(answer["version"])
        found = client.get(f"{address}/metrics/manager_time?v={answer['version']}").json
        data = found["tables"]["time"]["data"]
        sending.append(data["spent_s"][data["series"].index("sending")])
    assert len(set(versions)) == 3 and sending == pytest.approx([0, 0.3, 0.7], abs=1e-4)
    assert client.get(f"{address}/metrics/manager_time?v={versions[0]}").status_code == 409


def test_the_results_of_the_debug_log_do_not_hold_it(run):
    write(run, performance_log(ROWS))
    parsed = store.open_log(run)
    assert not list(parsed.folder.rglob("*performance*"))
    meta = json.loads((parsed.folder / "meta.json").read_text())
    assert [os.path.basename(name) for name, *_ in meta["files"]] == ["debug"]
