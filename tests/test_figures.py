"""The figures for papers, against the pages, the terminal and the tables that they are made from."""

import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import types

import numpy as np
import polars as pl
import pytest

from taskvine_report import figures
from taskvine_report.figures import hosts, look, scales, timeline
from taskvine_report.figures.charts import FIGURES
from taskvine_report.figures.lines import DrawnLine, lines_of, reach, rows_of, stack_lines
from taskvine_report.formatting import count, percent
from taskvine_report.metrics import METRICS, compute
from taskvine_report.metrics.timeline import timeline as packed
from taskvine_report.store import open_log
from tests.logs import EXAMPLES, INVENTED, LARGE, PUBLIC, copied, there
from tests.simulate import busy_manager, performance_log

pytest.importorskip("matplotlib")
ROOT = pathlib.Path(__file__).resolve().parents[1]
WEB = ROOT / "tests" / "web"
NODE = shutil.which("node")
LOGS = [
    *(INVENTED / name for name in ("killed-worker", "killed-manager", "idle-workers", "two-managers")),
    PUBLIC / "fork-lose-worker",
    EXAMPLES / "upstream-worker-killed-recovery",
    *LARGE,
]


@pytest.fixture(scope="module", params=LOGS, ids=lambda p: p.name)
def facts(request, tmp_path_factory):
    log = there(request.param)
    if log in LARGE:
        return open_log(log).runs[0]
    run = copied(log, tmp_path_factory.mktemp("log"))
    if log.name == "killed-worker":
        length = open_log(run).runs[0]["run"]["duration_s"][0]
        (run / "vine-logs" / "performance").write_text(performance_log(busy_manager(length, length / 300)))
    return open_log(run).runs[0]


def test_what_does_not_follow_a_filter_has_a_name():
    """When only a part of a figure follows a filter, the note has to say which part does not."""
    for figure in FIGURES.values():
        every = set().union(*(METRICS[ask.metric].filters for ask in figure.ask.values()))
        for ask in figure.ask.values():
            assert every <= set(METRICS[ask.metric].filters) or ask.what != "These numbers", (figure.id, ask.metric)


@pytest.fixture
def sheets(monkeypatch):
    """Every sheet that is made in a test, with the texts on it."""
    from taskvine_report.figures.canvas import Canvas

    made, save = [], Canvas.save
    monkeypatch.setattr(Canvas, "save", lambda self, *args: made.append(self) or save(self, *args))
    return made


def node(what, value, file="numbers.mjs"):
    done = subprocess.run(
        [NODE, WEB / file, what],
        input=json.dumps(value),
        capture_output=True,
        text=True,
        env={**os.environ, "UV_THREADPOOL_SIZE": "2"},
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def pages(facts, window=None, where=None):
    """What each chart of the pages writes for this run."""
    out = {}
    for chart, wanted in node("asks", None).items():
        out[chart] = {}
        for name, a in wanted.items():
            own = {
                **{k: v for k, v in (where or {}).items() if k in METRICS[a["metric"]].filters},
                **a.get("where", {}),
            }
            out[chart][name] = compute(facts, a["metric"], window, own, **a.get("params", {})).to_dict()
    return node("texts", out)


def every(facts, **about):
    """All figures that have something to show."""
    for name, choice in figures.names():
        try:
            yield name, choice, figures.make(facts, name, choice=choice, **about)
        except figures.NothingToDraw as reason:
            assert len(str(reason)) > 10


# ---------------------------------------------------------------------------------------------------------- numbers

# Cards that are a table or a list, which a paper has as a table when it has them at all
NO_FIGURE = {
    "what-stands-out",
    "checks",
    "main-numbers",
    "last-steps",
    "recovery",
    "together",
    "machines",
    "reconnects",
    "resources",
    "senders",
    "costs",
    "losses",
    "times-in-order",
    "files-in-order",
    "links",
    "groups",
    "worker-running",
    "worker-retrieval",
    "worker-incoming",
    "worker-outgoing",
    "worker-cached",
}


def test_the_steps_of_the_matrix_get_darker_in_grey():
    """In a grey print a failure never looks like a speed, and a higher speed is never paler than a lower one."""
    greys = [
        255 * look.lightness(look.rgb(c))
        for c in ("page", hosts.SMALL, *(f"transfer@{part}" for part in hosts.PARTS), hosts.SOME_FAILED, "failed")
    ]
    assert all(a - b >= 12 for a, b in zip(greys, greys[1:])) and greys[-3] - greys[-2] >= 25, greys


def test_the_steps_of_the_cores_in_use_get_darker_in_grey():
    """Each step of the picture of machines over time is darker than the one before by about the same."""
    greys = [255 * look.lightness(look.rgb(f"{hosts.RAMP['busy']}@{part}/idle")) for part in hosts.FILLED]
    assert all(a - b >= 12 for a, b in zip(greys, greys[1:])), greys


@pytest.mark.skipif(not NODE, reason="node is not there")
def test_a_card_and_its_figure_are_one_thing():
    """The same id, title, question, choices and words, for all cards of all pages."""
    cards = node("cards", None)
    assert set(cards) == set(FIGURES) | NO_FIGURE and not set(FIGURES) & NO_FIGURE
    for name, figure in FIGURES.items():
        card = cards[name]
        assert (figure.title, figure.question) == (card["title"], card["question"]), name
        assert {choice.name: choice.values for choice in figure.choices} == card["choices"], name
        assert [list(choice.values) for choice in figure.choices] == [
            list(card["choices"][choice.name]) for choice in figure.choices
        ], name
        assert {ask.metric for ask in figure.ask.values()} <= set(card["metrics"]), name


@pytest.mark.skipif(not NODE, reason="node is not there")
@pytest.mark.parametrize("part", [None, (0.2, 0.7)], ids=["whole run", "window and filter"])
def test_figures_say_what_the_pages_say(facts, part, sheets):
    length = facts["run"]["duration_s"][0]
    window, where = (
        part and (part[0] * length, part[1] * length),
        part and {"category": facts["tasks"]["category"].drop_nulls().unique().sort().to_list()[:1]},
    )
    where = where if where and where["category"] else None
    page, compared = pages(facts, window, where), 0
    for name, figure in FIGURES.items():
        answer, choice, _ = figures.ask(facts, name, window, where)
        if figure.rows:
            rows = {row.id: (row, lines_of(answer, row)) for row in rows_of(answer)}
            shown = [
                [
                    id_,
                    row.label,
                    row.nothing,
                    row.per_bucket,
                    [
                        [line.label, line.colour, line.hatched, line.mark, line.side, line.dash, line.band]
                        for line in lines
                    ],
                ]
                for id_, (row, lines) in rows.items()
            ]
            # The page leaves a line that is optional and 0 everywhere out when it draws
            theirs = [
                [
                    id_,
                    label,
                    nothing,
                    each,
                    [line[:-1] for line in lines if not line[-1] or line[0] in [mine[0] for mine in found[4]]],
                ]
                for (id_, label, nothing, each, lines), found in zip(page[name]["looks"], shown)
            ]
            assert len(shown) == len(page[name]["looks"]) and shown == theirs, name
            assert {row.id for row, _ in rows.values()} <= set(figure.row_ids)
            for id_, (_, lines) in rows.items():
                numbers = {label: number for label, number in page[name]["rows"][id_]}
                assert {line.label: line.text or None for line in lines} == {
                    line.label: numbers[line.label] for line in lines
                }, (name, id_)
                compared += len(lines)
        else:
            try:
                figures.make(facts, name, "png", figures.PAGE, window, where)
            except figures.NothingToDraw:
                continue
            # The page writes how many there are of everything that is in a plot, or it stands in the answer of the
            # metric
            written = " ".join(
                [
                    page[name]["text"],
                    page[name]["tell"] or "",
                    *(count(result.counted) for result in answer.results.values()),
                ]
            )
            for *_, text in sheets[-1].texts:
                if re.fullmatch(r"[\d.,]+ \S+", text) and name in (
                    "times",
                    "file-sizes",
                    "lifetimes",
                ):  # a mark of the axis
                    continue
                for number in re.findall(
                    (
                        r"(?<![\w.,-])\d[\d,.]*(?:%| [KMGT]?i?B(?:/s)?\b| core [hs]\b)|(?<![\w.,-])[\d,]+(?= "
                        r"(?:tasks?|attempts?|waits|files?|transfers?|machines?|failed)\b)"
                    ),
                    text,
                ):
                    assert number in written, (name, text)
                    compared += 1
    assert compared > (40 if where is None else 5)


def test_the_terminal_says_the_same(facts):
    from taskvine_report.summary import summary

    text = "\n".join(summary(facts, "run"))
    answer, *_ = figures.ask(facts, "what-happened")
    cores = {line.label: line.text for line in lines_of(answer, rows_of(answer)[0])}
    for name, number in cores.items():
        if name != "connected" and (found := re.search(rf"^  {re.escape(name)}  +([\d.]+%)", text, re.M)):
            assert found[1] == number
    answer, *_ = figures.ask(facts, "attempts-ended")
    ended = {line.label: line.text for line in lines_of(answer, FIGURES["attempts-ended"].rows[0])}
    if found := re.search(r"^  reasons +(.*)$", text, re.M):
        assert (
            dict((name.strip(), n) for name, n in re.findall(r"([a-z ]+) (\d[\d,]*)(?=, |$)", found[1])).items()
            <= ended.items()
        )
    else:
        assert not [n for n in ended if n not in ("succeeded", "cancelled") and not n.startswith("recovery")]


@pytest.mark.parametrize("part", [None, (0.3, 0.55)], ids=["whole run", "window"])
def test_the_csv_adds_up_to_the_figure(facts, part):
    length = facts["run"]["duration_s"][0]
    window = part and (part[0] * length, part[1] * length)
    a, b = window or (0, length)
    number = lambda text: int(text.replace(",", ""))
    for name, figure in FIGURES.items():
        frame, _ = figures.data(facts, name, window)
        assert pl.read_csv(io.BytesIO(figures.csv(frame)), infer_schema_length=None).shape == frame.shape or not len(
            frame
        ), name
        if not figure.rows or name == "timeline":
            continue
        answer, *_ = figures.ask(facts, name, window)
        for row in rows_of(answer):
            for line in lines_of(answer, row):
                values = frame[f"{row.label}: {line.label}"]
                if line.mark == "bars":
                    assert values.sum() == number(line.text), (name, line.label)
                assert np.array_equal(np.nan_to_num(values.to_numpy().astype(float)), np.nan_to_num(line.value))
        if len(frame):
            assert (
                frame["from_s"][0] == a
                and frame["to_s"][-1] == pytest.approx(b)
                and frame["from_s"][1:].to_list() == frame["to_s"][:-1].to_list()
            )
    # The core time of every state, which is what the picture and its legend show
    frame, _ = figures.data(facts, "timeline", window)
    spent, answer = (
        dict(frame.group_by("state").agg(pl.col("core_s_in_range").sum()).iter_rows()),
        figures.ask(facts, "timeline", window)[0],
    )
    whole = sum(spent.values())
    for line in lines_of(answer, FIGURES["timeline"].rows[0]):
        if line.key not in ("cores.connected", "cores.in use"):
            assert percent(spent.get(line.label, 0) / whole if whole else 0, 1) == line.text, line.label
    if whole:
        assert whole == pytest.approx(
            answer.results["states"].tables["whole"].filter(pl.col("series") == "connected")["mean"][0] * (b - a),
            rel=1e-6,
        )


# ----------------------------------------------------------------------------------------------------- the timeline


@pytest.mark.skipif(not NODE, reason="node is not there")
def test_the_timeline_is_the_one_of_the_page(facts, tmp_path):
    raw, length = packed(facts), facts["run"]["duration_s"][0]
    (tmp_path / "bars").write_bytes(raw)
    cases = [
        {"rows": how, "width": w, "height": h, "ratio": r, "where": where, "from": a * length, "to": b * length}
        for how in timeline.ORDERS
        for a, b in ((0, 1), (0.31, 0.47))
        for w, h, r, where in ((900, 300, 1, {}), (700, 240, 2, {}), (900, 300, 1, {"result": ["failed"]}))
    ]
    theirs, data = node(tmp_path / "bars", cases, "pixels.mjs"), timeline.decode(raw)
    pixels, at = np.fromfile(tmp_path / "bars.pixels", np.uint8), 0
    for case, page in zip(cases, theirs):
        attempts, sessions = timeline.chosen(data, case["where"])
        window = case["from"] / data.tick, case["to"] / data.tick
        rows = timeline.arrange(
            data, timeline.order(data, case["rows"]), window, sessions, case["height"], case["ratio"]
        )
        assert rows.rows == page["rows"]
        if not page["rows"]:
            continue
        mine = timeline.paint(
            data, rows, window, case["width"], case["ratio"], timeline.states_of_attempts(data, attempts)
        )
        assert (rows.level, rows.each, mine.shape[0]) == (page["level"], page["each"], page["height"])
        other = pixels[at : at + mine.size].reshape(mine.shape)
        at += mine.size
        # The page adds with 32 bits, so a pixel can go to the neighbour, but no state gets more or less room
        assert (mine == other).mean() > 0.94
        assert np.abs(
            np.bincount(mine.ravel(), minlength=256) - np.bincount(other.ravel(), minlength=256)
        ).max() <= max(20, 0.0005 * mine.size), case


@pytest.mark.parametrize("width", [figures.COLUMN, figures.PAGE])
def test_the_area_is_the_core_time(facts, width):
    """The coloured part of the picture has the shares of the legend, whatever the order of the rows."""
    data, length = timeline.decode(packed(facts)), facts["run"]["duration_s"][0]
    found = compute(facts, "core_states").tables["time"]
    shares = {s: v or 0 for s, v in found.select("state", "share").iter_rows()}
    if not sum(shares.values()):
        pytest.skip("no worker was connected")
    attempts, sessions = timeline.chosen(data, {})
    for how in timeline.ORDERS:
        rows = timeline.arrange(data, timeline.order(data, how), (0, length / data.tick), sessions, 250, 2)
        pixels = timeline.paint(
            data, rows, (0, length / data.tick), round(width * 280), 2, timeline.states_of_attempts(data, attempts)
        )
        count = np.bincount(pixels.ravel(), minlength=256)[: len(timeline.STATES)]
        for state, n in zip(timeline.STATES, count / count.sum()):
            assert n == pytest.approx(shares.get(state, 0), abs=0.012), (how, state)


# ---------------------------------------------------------------------------------------------------------- the look


@pytest.mark.parametrize("width", [figures.COLUMN, figures.PAGE])
def test_text_can_be_read_and_does_not_overlap(facts, width, sheets):
    names = []
    for name, _, (_, notes) in every(facts, kind="png", width=width):
        names.append(name)
        assert not [note for note in notes if "mores" in note]
    assert len(names) == len(sheets) > 8
    for name, sheet in zip(names, sheets):
        assert min(size for *_, size, _ in sheet.texts) >= 6, name
        for n, (x0, y0, x1, y1, _, text) in enumerate(sheet.texts):
            assert x0 >= -0.01 and x1 <= sheet.width + 0.5 and y0 >= -0.5 and y1 <= sheet.height + 0.5, (name, text)
            for a0, b0, a1, b1, _, other in sheet.texts[n + 1 :]:
                assert min(x1, a1) - max(x0, a0) < 0.3 or min(y1, b1) - max(y0, b0) < 0.8, (name, text, other)


def test_a_grey_print_tells_the_lines_apart(facts):
    for name, figure in FIGURES.items():
        answer, *_ = figures.ask(facts, name)
        for row in rows_of(answer):
            lines = [line for line in lines_of(answer, row) if np.nan_to_num(line.value).any()]
            for n, one in enumerate(lines):
                for two in lines[n + 1 :]:
                    looks = [
                        (
                            line.mark if line.mark in ("line", "range", "words") else "area",
                            line.dash,
                            line.hatched,
                            "" if line.mark in ("line", "range", "words") else look.texture(line.colour),
                        )
                        for line in (one, two)
                    ]
                    grey = [255 * look.lightness(look.rgb(line.colour)) for line in (one, two)]
                    assert looks[0] != looks[1] or abs(grey[0] - grey[1]) > 15 or one.side != two.side, (
                        name,
                        one.label,
                        two.label,
                    )


def test_one_bar_that_is_far_higher_than_all_others_is_cut():
    """The numbers are those of the page, tests/web/modules.test.mjs."""

    def bars(*values):
        edges = np.arange(len(values) + 1) * 10.0
        return stack_lines(
            [DrawnLine("a.b", "", "failed", False, "bars", -1, False, False, "", edges, np.array(values))]
        )

    [cut] = reach(bars(20, 10, 30, 0, 5, 120))[2]
    assert (cut.side, cut.step, cut.value, cut.limit) == (-1, 5, 120, 37.5)
    for values in ((20, 10, 30, 110, 5, 120), (20, 30, 70), (0, 0, 0, 120), (5, 5, 5, 12)):
        assert reach(bars(*values)) == (0, max(values), [])


def test_files(facts):
    """Text is text with its font in the file, never Type 3, and the same figure is always the same file."""
    pypdf = pytest.importorskip("pypdf")
    for name, choice, (content, _) in every(facts, kind="pdf"):
        page = pypdf.PdfReader(io.BytesIO(content)).pages[0]
        assert float(page.mediabox.width) == pytest.approx(3.33 * 72, abs=0.01)
        fonts = [f.get_object() for f in page["/Resources"]["/Font"].values()]
        assert fonts
        for font in fonts:
            assert font["/Subtype"] in ("/TrueType", "/Type0"), name
            inner = font["/DescendantFonts"][0].get_object() if font["/Subtype"] == "/Type0" else font
            assert "/FontFile2" in inner["/FontDescriptor"].get_object(), name
        assert len(content) < 400_000 and page.extract_text().strip(), name
        if name in ("timeline", "categories"):
            assert content == figures.make(facts, name, "pdf", choice=choice)[0]
            svg = figures.make(facts, name, "svg", choice=choice)[0]
            assert svg == figures.make(facts, name, "svg", choice=choice)[0] and svg.count(b"<text") > 3
            png = figures.make(facts, name, "png", choice=choice)[0]
            assert (
                png == figures.make(facts, name, "png", choice=choice)[0] and int.from_bytes(png[16:20], "big") == 999
            )


def test_attempts_are_a_picture_inside_of_the_file(facts):
    """A run with a million attempts gives no file with a million shapes."""
    pypdf = pytest.importorskip("pypdf")
    page = pypdf.PdfReader(io.BytesIO(figures.make(facts, "timeline")[0])).pages[0]
    shapes = re.findall(rb"\s(?:re|l|c)(?=\s)", page.get_contents().get_data())
    assert len(shapes) < 6000 and len(page.images) == 1


def test_the_timeline_of_a_second_manager(tmp_path):
    assert figures.make(open_log(copied(INVENTED / "two-managers", tmp_path)).runs[1], "timeline")


def test_names_from_a_log_can_be_anything(sheets, tmp_path):
    """Formulas of matplotlib, other alphabets and long names stay text and stay inside."""
    odd = {"a": "$x^2$ and \\frac", "b": "分析 第二次", "c": "x" * 300, "d": "<b>&amp;"}
    facts = open_log(copied(INVENTED / "killed-worker", tmp_path)).runs[0]
    names = facts["tasks"]["category"].unique().sort().to_list()
    change = {name: value for name, value in zip(names, odd.values())}
    for table in ("tasks", "attempts"):
        facts[table] = facts[table].with_columns(
            category=pl.lit("$x^2$ 分析 <b>&amp; " + "x" * 300)
            if len(names) == 1
            else pl.col("category").replace(change)
        )
    for kind in ("pdf", "svg", "png"):
        figures.make(facts, "categories", kind)
    for sheet in sheets:
        assert all(x1 <= sheet.width + 0.5 for _, _, x1, *_ in sheet.texts)


# ------------------------------------------------------------------------------------------------- parts of it


@pytest.mark.skipif(not NODE, reason="node is not there")
def test_moments_are_written_as_on_the_page():
    cases = [
        (t, step)
        for step in (0.001, 0.01, 0.1, 1, 5, 60, 900, 3600, 86400)
        for t in (0, 0.25, 1, 59.9, 60, 90, 3600, 3660, 5400, 86400, 90000, 200000)
    ]
    assert [scales.time_text(*case) for case in cases] == node("words", [["moment", *case] for case in cases])


PAGE_NAMES, PAGE_DATA = (
    ROOT / "taskvine_report" / "web" / "core" / "names.js",
    ROOT / "taskvine_report" / "web" / "views" / "data.js",
)


def test_names_of_machines_keep_the_part_that_differs():
    lpc = [
        "someone-58309766-0-batch2215.example.org",
        "someone-58309768-0-batch2238.example.org",
        "someone-2119001-0-batch2238.example.org",
    ]
    assert hosts.shared_domain(lpc) == ".example.org" and hosts.host_labels(lpc, hosts.CELL) == [
        "…-batch2215",
        "…-batch2238",
        "…-batch2238",
    ]
    assert hosts.host_labels(["a12node021.one.example.org", "my-gpubox-001.one.example.org"], hosts.CELL) == [
        "a12node021",
        "…gpubox-001",
    ]
    assert (
        hosts.host_labels(["one.site.org"], 20) == ["one.site.org"]
        and hosts.host_labels(["a", None], 9) == ["a", "unknown"]
        and hosts.host_labels([], 9) == []
    )


@pytest.mark.skipif(not NODE or not PAGE_NAMES.exists(), reason="the page of the machines is not there yet")
def test_names_of_machines_are_those_of_the_page():
    for names in (
        ["a.b.c", "x.b.c"],
        ["a.b.c"],
        ["node1", "node22"],
        ["same.org", "same.org"],
        [".org", "a.org"],
        ["someone-58309766-0-batch2215.example.org", "someone-2119001-0-batch2238.example.org"],
        ["a12node021.one.example.org", "my-gpubox-001.one.example.org", "head01.two.example.org"],
    ):
        code = (
            f"import {{domain, shorten, tail}} from {json.dumps(PAGE_NAMES.as_uri())}; const names = "
            f"{json.dumps(names)}, end = domain(names); console.log(JSON.stringify([11, 7].map(most => "
            f"names.map(name => tail(shorten(name, end), most)))))"
        )
        done = subprocess.run([NODE, "--input-type=module", "-e", code], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        assert json.loads(done.stdout) == [hosts.host_labels(names, hosts.CELL), hosts.host_labels(names, hosts.ROW)]


@pytest.mark.skipif(not PAGE_DATA.exists(), reason="the page of the data is not there yet")
def test_the_steps_of_the_speed_are_those_of_the_page():
    text = PAGE_DATA.read_text()
    sizes = re.search(r"AMOUNTS = \[(.*?)\]", text)[1]
    assert [eval(v, {"MIB": 1024**2}) for v in sizes.split(",")] == list(hosts.SIZES)
    speeds, parts = re.search(r"SPEEDS = \[(.*?)\]", text)[1], re.search(r"PARTS = \[(.*?)\]", text)[1]
    assert [eval(v, {"MIB": 1024**2}) for v in speeds.split(",")] == list(hosts.SPEEDS) and json.loads(
        f"[{parts}]"
    ) == list(hosts.PARTS)
    assert 'SOME_FAILED = shade("failed", 0.7), FILLS = [shade("harmless", 0.25)' in text
    text = PAGE_DATA.with_name("workers.js").read_text()
    steps, words = re.search(r"=> (\[[\d., ]+\])\[step\]", text)[1], re.search(r"LABELS = (\[.*?\])", text)[1]
    assert json.loads(steps) == list(hosts.FILLED) and json.loads(words) == list(hosts.STEPS)
    code = (
        f"import {{stepOf}} from {json.dumps((ROOT / 'taskvine_report/web/marks/heatmap.js').as_uri())}; "
        f"console.log(JSON.stringify([null, 0, 1e-9, 0.25, 0.4999, 0.5, 0.75, 0.99, 0.995, 1].map(v => "
        f"stepOf(v, 5))))"
    )
    assert json.loads(
        subprocess.run([NODE, "--input-type=module", "-e", code], capture_output=True, text=True).stdout
    ) == [hosts.ramp_step(v) for v in (None, 0, 1e-9, 0.25, 0.4999, 0.5, 0.75, 0.99, 0.995, 1)]


def test_the_colour_of_a_pair_of_machines():
    mib = 1024**2
    colour = lambda *of: hosts.cell_colour("speed", *of)
    assert [colour(3, 0, mib, v * mib) for v in (1, 3.9, 4, 63, 64, 256, 9000)] == [
        f"transfer@{p}" for p in (0.3, 0.3, 0.4, 0.5, 0.6, 0.7, 0.7)
    ]
    assert [colour(3, 3, 0, None), colour(3, 1, mib, 300 * mib), colour(3, 0, mib, None)] == [
        "failed",
        hosts.SOME_FAILED,
        hosts.SMALL,
    ]


def test_the_colour_of_a_pair_of_machines_by_its_bytes():
    mib = 1024**2
    colour = lambda *of: hosts.cell_colour("bytes", *of)
    assert [colour(3, 0, v * mib, None) for v in (1, 64, 600, 5000, 99999)] == [
        f"transfer@{p}" for p in (0.3, 0.4, 0.5, 0.6, 0.7)
    ]
    assert [colour(3, 3, 0, None), colour(3, 1, mib, None)] == ["failed", "transfer@0.3"]  # some of it came


def test_nothing_loads_matplotlib_before_a_figure(tmp_path):
    log = copied(PUBLIC / "fork-lose-worker", tmp_path)
    code = f"""
import sys
from taskvine_report.cli import parse, print_summary, report
from taskvine_report.server import create_app
assert parse([{str(log)!r}]) == 0 and print_summary([{str(log)!r}]) == 0
app = create_app([{str(log)!r}]).test_client()
assert app.get('/api/v2/figures').json['timeline']
assert report(['--export', '--list']) == 0
assert not [m for m in sys.modules if m.startswith('matplotlib')]
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT)
    assert done.returncode == 0, done.stderr


def test_disks_with_nearly_nothing_on_them_are_no_figure(facts):
    answer, *_ = figures.ask(facts, "disk-use")
    fullest = answer.results["disk"].tables["fullest"]
    for share, drawn in ((0.0099, False), (0.01, True)):
        answer.results["disk"].tables["fullest"] = fullest.with_columns(share=pl.lit(share))
        assert bool(figures.charts.disk_rows(answer.results)) == drawn


def test_wrong_questions(facts):
    for wrong in (
        {"name": "nope"},
        {"name": "timeline", "kind": "gif"},
        {"name": "timeline", "choice": "nope"},
        {"name": "progress", "choice": "compact"},
        {"name": "host-use", "choice": "lost:nope"},
        {"name": "host-use", "choice": "lost:name:more"},
    ):
        with pytest.raises(ValueError):
            figures.make(facts, **wrong)


def test_the_timeline_is_one_chart_as_on_its_card(facts, sheets):
    if not len(facts["sessions"]):
        pytest.skip("no worker was connected")
    words = lambda: {text.strip() for *_, text in sheets[-1].texts}
    titles = {row.label for row in FIGURES["timeline"].rows}
    figures.make(facts, "timeline", "png")
    assert not titles & words() and {"succeeded", "Task Execution Details"} <= words()


@pytest.mark.parametrize(
    "seconds, said", [(1, "as much core time as the last one here or less"), (0.5, "less core time")]
)
def test_a_figure_says_what_it_leaves_out(seconds, said, sheets, tmp_path):
    from taskvine_report.figures import canvas, draw

    table = pl.DataFrame(
        {"category": [f"c{n:02}" for n in range(15)], "tasks": 1, "attempts": 1, "failed_attempts": 0}
    ).with_columns(
        useful_core_s=pl.when(pl.col("category") < "c12").then(1.0).otherwise(seconds), lost_core_s=pl.lit(0.0)
    )
    sheet = canvas.Canvas(3.33, 72)
    (note,) = draw.categories(sheet, {"categories": types.SimpleNamespace(tables={"main": table})})
    assert note == f"Not shown, 3 categories with {said}."
    # All such notes stand in the picture too
    facts = open_log(copied(INVENTED / "killed-worker", tmp_path)).runs[0]
    for name, choice in figures.names():
        try:
            _, notes = figures.make(facts, name, "png", choice=choice)
        except figures.NothingToDraw:
            continue
        words = " ".join(text for *_, text in sheets[-1].texts)
        assert all(note in words for note in notes if note.startswith("Not shown")), name


def test_lines_can_be_left_out(facts, sheets):
    _, notes = figures.make(facts, "what-happened", "png", hide=["cores.idle", "cores.nope"])
    assert "idle" not in [text.strip() for *_, text in sheets[-1].texts]
    assert any("cores.nope" in note for note in notes)
    assert any('switched off, "idle".' in " ".join(text) for text in [[t for *_, t in sheets[-1].texts]])
    assert figures.hidden_suffix(["cores.idle"]) == "-without-cores.idle" and figures.hidden_suffix([]) == ""
    if len(facts["sessions"]):
        group = figures.ask(facts, "lifetimes")[0].results["stays"].tables["groups"]["group"][0]
        _, notes = figures.make(facts, "lifetimes", "png", hide=[f"length.{group}", "length.nope"])
        assert look.words_and_colour("lifetimes", group, "failed-3")[0] not in [
            text.strip() for *_, text in sheets[-1].texts
        ] and any("length.nope" in note for note in notes)
