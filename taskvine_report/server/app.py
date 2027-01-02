"""The addresses of the server.

    /                                         the page
    /web/<version>/<file>                     the files of the page, which never change under one version

    /api/v2/metrics                           what every metric means and which messages it is made from
    /api/v2/figures                           the figures that can be exported
    /api/v2/compare                           the numbers of two runs, with a, b, and their versions va, vb
    /api/v2/runs                              all runs, also those that are not parsed yet or cannot be parsed

    /api/v2/runs/<run>                        one run, 202 while its log is being read
    /api/v2/runs/<run>/metrics/<name>         a metric, with v, from, to, where, and its own parameters
    /api/v2/runs/<run>/timeline               every attempt of the run as plain numbers, see metrics/timeline.py
    /api/v2/runs/<run>/insights               the conclusions and the critical path
    /api/v2/runs/<run>/tables/<table>         rows of a list, with v, from, to, where, search, sort, start, size,
                                              and ended for only what ended in the window
    /api/v2/runs/<run>/values/<table>/<column>
                                              the values of a column and how often each one is there, with v, from,
                                              to, where, search, ended
    /api/v2/runs/<run>/details/<kind>/<n>     one task, worker or file by its number, or a machine by its name, with
                                              everything about it, see details.py
    /api/v2/runs/<run>/lines                  lines of the debug log, with v, first, last
    /api/v2/runs/<run>/lines_between          the first and the last line between two seconds, with v, from, to
    /api/v2/runs/<run>/figures/<name>         a file for a paper, 202 while it is being drawn, with v, from, to,
                                              where, format, width, choice, hide

v is the version of the parsed log that a page was opened with.  An answer for a version never changes, so the browser
keeps it.  A log that has only grown still has its answers.  When the result of this version is not there any more the
answer is 409, and the page opens the run again.
"""

import gzip
import hashlib
import ipaddress
import json
import logging
import math
import pathlib
import re
import threading
import traceback
from urllib.parse import urlencode

import polars as pl
from flask import Blueprint, Flask, Response, current_app, redirect, request

from .. import lists
from ..cache import make_once
from ..colours import read_style, words_on
from ..compare import compare
from ..metrics import METRICS, as_json, columns_used, compute, question_key, sources
from ..metrics.timeline import timeline
from ..store import LogError
from . import details, figures
from .runs import Changed, Reading, Runs, Unknown

WEB = pathlib.Path(__file__).resolve().parents[1] / "web"
SHARED = [WEB.parent / name for name in ("style.json", "charts.json")]  # the figures read them too
MOST_LINES, LONGEST_LINE = 500, 20_000
POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; font-src 'self'; "
    "connect-src 'self'; worker-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
TYPES = {
    "css": "text/css",
    "js": "text/javascript",
    "json": "application/json",
    "svg": "image/svg+xml",
    "txt": "text/plain",
    "woff2": "font/woff2",
}
FOREVER = "private, max-age=31536000, immutable"

api = Blueprint("api", __name__, url_prefix="/api/v2")


# ------------------------------------------------------------------------------------------------------------ answers


def answer(value, status=200, keep=False):
    return written(as_json(value), status, keep)


def written(text, status=200, keep=False):
    out = Response(text.encode("utf-8", "replace"), status, mimetype="application/json")
    out.headers["Cache-Control"] = FOREVER if keep else "no-store"
    return out


def problem(status, code, message, **more):
    return answer({"error": {"code": code, "message": message, **more}}, status)


def number(name, default=None, kind=float):
    text = request.args.get(name)
    if text is None:
        return default
    try:
        value = kind(text)
    except ValueError:
        value = math.nan
    if not math.isfinite(value):
        raise ValueError(f"{name} is not a number")
    return value


def window(length):
    a, b = number("from"), number("to")
    return None if a is None and b is None else (a or 0.0, length if b is None else b)


def where(ranges=False):
    """The filter of a question.  Lists also take a range {"from": 2, "to": 3} in the place of the values."""
    try:
        out = json.loads(request.args.get("where") or "{}")
    except json.JSONDecodeError:
        out = None
    if not isinstance(out, dict) or not all(isinstance(v, list) or (ranges and is_range(v)) for v in out.values()):
        raise ValueError("where is a JSON object with a list for each name")
    return out


def is_range(given):
    return isinstance(given, dict) and all(
        name in ("from", "to") and (v is None or isinstance(v, int | float)) for name, v in given.items()
    )


def with_facts(run, use):
    """Calls use with the parsed log and the tables of the run.

    When another process has replaced the files, it is opened once more.
    """
    runs, version = current_app.config["RUNS"], request.args.get("v")
    for again in (True, False):
        parsed, n = runs.version(run, version) if version else runs.current(run)
        try:
            return use(parsed, parsed.runs[n])
        except FileNotFoundError:
            runs.forget(run)
            if not again:
                raise Changed() from None


# ---------------------------------------------------------------------------------------------------------- addresses


@api.get("/runs")
def list_runs():
    runs = current_app.config["RUNS"]
    if request.args.get("read") == "small":
        runs.read_small()
    return answer({"runs": runs.list()})


@api.get("/runs/<run>")
def one_run(run):
    def use(parsed, facts):
        about = facts["run"].row(0, named=True)
        known = next(known for mine, known in zip(parsed.runs, parsed.meta["runs"]) if mine is facts)
        return answer(
            {
                "id": run,
                "name": current_app.config["RUNS"].title(run, parsed),
                "version": parsed.version,
                "state": "ready",
                "run": about,
                "counts": {name: known[name] for name in ("tasks", "attempts", "workers", "transfers", "copies")},
                "log_there": bool(parsed.files),
                "log_bytes": sum(f[1] for f in parsed.meta["files"]),
                "headline": facts["outlook"]["headline"][0],
                "open_tasks": facts["tasks"].filter(pl.col("kind") == "workflow")["done"].null_count(),
                "checks": facts["checks"].to_dicts(),
                "performance": len(facts["performance"]) > 0,
            }
        )

    return with_facts(run, use)


@api.get("/runs/<run>/metrics/<name>")
def one_metric(run, name):
    if name not in METRICS:
        return problem(404, "unknown_metric", f"There is no metric {name}")
    given = {}
    for key, (default, _) in METRICS[name].params.items():
        if key in request.args:
            given[key] = number(key, kind=type(default)) if isinstance(default, (int, float)) else request.args[key]
    if unknown := set(request.args) - set(given) - {"v", "from", "to", "where"}:
        raise ValueError(f"{name} has no parameter {sorted(unknown)}")

    def use(_, facts):
        known = None if {"from", "to"} & set(request.args) else facts.answers.get(question_key(name, given, where()))
        return written(
            known or as_json(compute(facts, name, window(facts["run"]["duration_s"][0]), where(), **given).to_dict()),
            keep="v" in request.args,
        )

    return with_facts(run, use)


@api.get("/runs/<run>/timeline")
def bars(run):
    """All attempts for the timeline, made and packed once for each run, since packing takes longer than sending."""
    small = "gzip" in request.headers.get("Accept-Encoding", "")

    def use(_, facts):
        out = Response(
            make_once(facts, ("timeline", small), facts.packed_timeline if small else lambda: timeline(facts)),
            mimetype="application/octet-stream",
        )
        out.headers["Cache-Control"] = FOREVER if "v" in request.args else "no-store"
        out.headers["Vary"] = "Accept-Encoding"
        if small:
            out.headers["Content-Encoding"] = "gzip"
        return out

    return with_facts(run, use)


@api.get("/runs/<run>/insights")
def insights(run):
    def use(_, facts):
        found = [{**row, "where": json.loads(row["where"])} for row in facts["insights"].iter_rows(named=True)]
        return answer(
            {
                "insights": found,
                "outlook": facts["outlook"].row(0, named=True),
                "critical_path": facts["critical_path"].to_dicts(),
            },
            keep="v" in request.args,
        )

    return with_facts(run, use)


@api.get("/runs/<run>/tables/<table>")
def rows(run, table):
    if table not in lists.LISTS:
        return problem(404, "unknown_table", f"There is no list {table}")

    def use(_, facts):
        return answer(
            lists.page(
                facts,
                table,
                window(facts["run"]["duration_s"][0]),
                where(ranges=True),
                request.args.get("search", ""),
                request.args.get("sort", ""),
                number("start", 0, int),
                number("size", 50, int),
                "ended" in request.args,
            ),
            keep="v" in request.args,
        )

    return with_facts(run, use)


@api.get("/runs/<run>/values/<table>/<column>")
def values(run, table, column):
    if table not in lists.LISTS:
        return problem(404, "unknown_table", f"There is no list {table}")
    return with_facts(
        run,
        lambda _, facts: answer(
            lists.values(
                facts,
                table,
                column,
                window(facts["run"]["duration_s"][0]),
                where(ranges=True),
                request.args.get("search", ""),
                ended="ended" in request.args,
            ),
            keep="v" in request.args,
        ),
    )


@api.get("/runs/<run>/details/<kind>/<path:n>")
def one_thing(run, kind, n):
    if kind not in details.KINDS or kind != "machine" and not re.fullmatch(r"[0-9]{1,18}", n):
        return problem(404, "not_found", f"There are no details of a {kind} {n}")
    n = n if kind == "machine" else int(n)

    def use(_, facts):
        found = details.KINDS[kind](facts, n)
        return (
            answer(found, keep="v" in request.args)
            if found
            else problem(404, "not_found", f"This run has no {kind} {n}")
        )

    return with_facts(run, use)


@api.get("/compare")
def two_runs():
    runs, found = current_app.config["RUNS"], []
    for name in ("a", "b"):
        run, version = request.args.get(name, ""), request.args.get(f"v{name}")
        parsed, n = runs.version(run, version) if version else runs.current(run)
        found.append((runs.title(run, parsed), parsed.runs[n]))
    return answer(compare(*found), keep="va" in request.args and "vb" in request.args)


@api.get("/runs/<run>/lines")
def lines(run):
    def use(parsed, facts):
        about = facts["run"].row(0, named=True)
        first = max(1, number("first", about["first_line"], int))
        last = min(number("last", first, int), first + MOST_LINES - 1, about["lines"])
        try:
            found = parsed.lines(first, last)
        except LogError as error:
            return problem(410, "log_gone", str(error))
        return answer(
            {
                "first": first,
                "lines": [line if len(line) <= LONGEST_LINE else line[:LONGEST_LINE] + " ..." for line in found],
                "last_line": about["lines"],
            }
        )

    return with_facts(run, use)


@api.get("/runs/<run>/lines_between")
def lines_between(run):
    """The lines between two seconds by their numbers, both null when the clock of the log leaps."""

    def use(parsed, facts):
        about = facts["run"].row(0, named=True)
        try:
            found = parsed.lines_between(about, *(window(about["duration_s"]) or (0.0, about["duration_s"])))
        except LogError as error:
            return problem(410, "log_gone", str(error))
        first, last = found or (None, None)
        return answer({"first": first, "last": last}, keep="v" in request.args)

    return with_facts(run, use)


@api.get("/figures")
def list_figures():
    return answer(figures.listing())


@api.get("/runs/<run>/figures/<name>")
def one_figure(run, name):
    if name not in figures.FIGURES:
        return problem(404, "unknown_figure", f"There is no figure {name}")
    if request.headers.get("Sec-Fetch-Site") == "cross-site":  # no other site can keep this machine busy
        return problem(403, "host", "Figures are only made for the pages of this server")

    def use(parsed, facts):
        asked = figures.question(
            facts,
            name,
            request.args,
            window(facts["run"]["duration_s"][0]),
            where(),
            current_app.config["RUNS"].title(run, parsed),
        )
        try:
            found = current_app.config["DRAWER"].ask(asked)
        except figures.Failed as error:
            return problem(figures.STATUS[error.code], error.code, str(error))
        if isinstance(found, float):
            return answer({"state": "drawing", "seconds": found}, 202)
        out = Response(found[0], mimetype=figures.KINDS[asked["kind"]])
        out.headers["Cache-Control"] = "no-store"
        out.headers["Content-Disposition"] = f'attachment; filename="{figures.file_name(run, asked, facts)}"'
        out.headers["X-Notes"] = json.dumps(found[1])
        return out

    return with_facts(run, use)


@api.get("/metrics")
def metrics():
    return answer(
        {
            name: {
                "about": m.about,
                "counts": m.counts,
                "tables": {
                    t: {c: {"unit": u, "about": a} for c, (u, a) in columns.items()} for t, columns in m.tables.items()
                },
                "params": {p: {"default": d, "about": a} for p, (d, a) in m.params.items()},
                "filters": list(m.filters),
                "sources": sources(name),
                "columns": columns_used(name),
            }
            for name, m in METRICS.items()
        }
    )


# --------------------------------------------------------------------------------------------------------- the page


class Web:
    """The files of the page, held in memory and packed, since a home directory on a network needs long for each look at
    a file.

    They are read again when the page is opened and one of them has changed.  The version changes with every one of
    them.
    """

    def __init__(self):
        self.lock = threading.Lock()
        self.seen, self.version, self.files = None, "", {}
        self.look()

    def look(self):
        with self.lock:
            paths = {p.relative_to(WEB).as_posix(): p for p in sorted(WEB.rglob("*")) if p.suffix[1:] in TYPES} | {
                path.name: path for path in SHARED
            }
            seen = [(name, stat.st_mtime_ns, stat.st_size) for name, path in paths.items() if (stat := path.stat())]
            if seen != self.seen:
                files = {name: path.read_bytes() for name, path in paths.items()}
                style = read_style(files["style.json"])
                files["style.json"] = json.dumps(style, ensure_ascii=False).encode()
                files["style.css"] = style_sheet(style).encode()
                total = hashlib.blake2b(digest_size=6)
                for name, content in files.items():
                    total.update(f"{name} {len(content)} ".encode() + content)
                self.files = {name: (content, gzip.compress(content, 6)) for name, content in files.items()}
                self.seen, self.version = seen, total.hexdigest()
            return self.version, self.files


def style_sheet(style):
    """The colours, sizes and lines of style.json as variables for the page, for a light and a dark screen.  Each colour
    has one for the words on it too, such as --on-success."""
    colours = lambda mode: "".join(
        f"--{name}:{value[mode]};--on-{name}:{words_on(value[mode])};" for name, value in style["colour"].items()
    )
    sizes = "".join(f"--text-{name}:{size}px;" for name, size in style["text"].items()) + f"--font:{style['font']};"
    return (
        f":root{{color-scheme:light;{sizes}{colours('light')}}}@media screen and "
        f"(prefers-color-scheme:dark){{:root{{color-scheme:dark;{colours('dark')}}}}}"
    )


def index():
    version, files = current_app.config["WEB"].look()
    early = (
        "".join(
            f'<link rel="modulepreload" href="/web/{version}/{name}">\n'
            for name in files
            if name.endswith(".js") and not name.startswith("vendor/")
        )
        + f'<link rel="preload" href="/web/{version}/charts.json" as="fetch" crossorigin>\n'
    )
    text = (WEB / "index.html").read_text().replace("{{web}}", f"/web/{version}").replace("{{early}}", early)
    return Response(text, mimetype="text/html", headers={"Cache-Control": "no-store"})


def web_file(version, name):
    """A file of the page.  Only names that are in memory get an answer, so no name can lead out of the folder."""
    web = current_app.config["WEB"]
    if name not in web.files:
        return problem(404, "not_found", "There is no such file")
    content, packed = web.files[name]
    small = "gzip" in request.headers.get("Accept-Encoding", "")
    # An old version in the address gets the file of today, which must not be kept under the old name
    return Response(
        packed if small else content,
        mimetype=TYPES[name.rsplit(".", 1)[-1]],
        headers={
            "Cache-Control": FOREVER if version == web.version else "no-store",
            "Vary": "Accept-Encoding",
            **({"Content-Encoding": "gzip"} if small else {}),
        },
    )


def is_loopback(host):
    try:
        return host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def create_app(paths, host="127.0.0.1"):
    """The pages for some logs and folders.  host is the address that the server listens on."""
    app = Flask(__name__, static_folder=None)

    if is_loopback(host):
        # A page of a stranger can give its own name the address of this machine and then read the answers like its own.
        # Its name stays in the Host header, so only the names of this machine get an answer.  The port can be any,
        # since a tunnel changes it.
        names = {"localhost", "127.0.0.1", "[::1]", f"[{host}]" if ":" in host else host}

        @app.before_request
        def only_this_machine():
            name = re.sub(r":\d+$", "", request.environ.get("HTTP_HOST", "")).lower()
            if name not in names:
                return problem(
                    403,
                    "host",
                    "This server only answers to the name localhost.  Use localhost in the address, with the same port",
                )

    app.config["RUNS"], app.config["WEB"] = Runs(paths), Web()
    app.config["DRAWER"] = figures.Drawer()
    app.register_blueprint(api)
    app.add_url_rule("/", view_func=index)
    app.add_url_rule("/web/<version>/<path:name>", view_func=web_file)
    app.add_url_rule("/favicon.ico", "icon", lambda: Response(status=204))

    app.register_error_handler(Unknown, lambda e: problem(404, "unknown_run", "There is no such run"))
    app.register_error_handler(
        Reading, lambda e: answer({"state": "reading", "seconds": e.seconds, "bytes": e.size, "ahead": e.ahead}, 202)
    )
    app.register_error_handler(
        Changed, lambda e: problem(409, "changed", "The result that the page was opened with is not there any more")
    )
    app.register_error_handler(LogError, lambda e: problem(422, "log", str(e)))
    app.register_error_handler(ValueError, lambda e: problem(400, "bad_request", str(e)))

    @app.errorhandler(404)
    def nothing(error):
        name = request.path.strip("/")
        # Somebody typed the name of a run, which can have folders in it
        if name.split("/")[0] not in ("api", "web") and "text/html" in request.headers.get("Accept", ""):
            return redirect(f"/?{urlencode({'run': name})}")
        return problem(404, "not_found", "There is nothing at this address")

    @app.errorhandler(Exception)
    def broken(error):
        if hasattr(error, "code") and hasattr(error, "description"):
            return problem(error.code, "http", error.description)
        traceback.print_exception(error)
        return problem(500, "broken", f"The server made a mistake, {type(error).__name__} {error}")

    @app.after_request
    def finish(response):
        response.headers["Content-Security-Policy"] = POLICY
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        # Many people look at the pages through a tunnel to a cluster, where a small answer is faster
        if (
            response.content_length
            and response.content_length > 2000
            and "Content-Encoding" not in response.headers
            and "gzip" in request.headers.get("Accept-Encoding", "")
        ):
            response.set_data(gzip.compress(response.get_data(), 1))
            response.headers["Content-Encoding"] = "gzip"
            response.headers["Vary"] = "Accept-Encoding"
        return response

    return app


def make_server(app, host="127.0.0.1", port=9122, threads=4):
    """The server, which runs until Ctrl C after a call of run().

    One loop holds all connections and only a whole request takes a thread, so connections that say nothing cost
    nothing.
    """
    import waitress

    logging.getLogger("waitress.queue").setLevel(logging.ERROR)  # it tells every request that waits for a moment
    return waitress.create_server(
        app,
        host=host,
        port=port,
        threads=threads,
        connection_limit=1000,
        channel_timeout=60,
        asyncore_use_poll=True,
        ident=None,
    )
