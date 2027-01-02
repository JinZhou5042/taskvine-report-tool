"""Transfers and files."""

import numpy as np
import polars as pl

from ..arrays import find, place_of, together_by
from ..formatting import natural
from ..grouped_rows import is_first_row, value_near
from .core import (
    AS_IT_IS,
    BUCKET,
    bucketed,
    counts_over_time,
    edges,
    in_buckets,
    inside,
    level_columns,
    lines_by,
    lines_of,
    metric,
    open_connections,
    overlapping,
    show_levels,
    total_of,
    totals,
    whole_microseconds,
)

ROUTES = ("manager to worker", "worker to worker", "url to worker", "worker to manager")
CAUSES = (
    ("connection refused", "refused"),
    ("no route", "No route to host|unreachable|Could not resolve|resolve host"),
    ("timed out", "timed out|[Tt]imeout"),
    ("did not arrive completely", "Failed processing file .*temporarily unavailable"),
    ("resources ran out", "temporarily unavailable|Too many open|Cannot allocate|[Ff]ork"),
    ("disk full", "No space|disk"),
    ("file not there", "No such file|not found|404|does not exist"),
    ("connection broken", "reset|closed|[Bb]roken pipe|partial|Empty reply|transfer closed"),
)
LARGE_FILE = (
    2**20
)  # bytes.  A smaller file is there before its connection is up to speed, so it tells nothing of the speed


def codes_and_words(column):
    """A number from 0 on for each value of a column of words, and the words.  Null is a word as well."""
    words = column.unique().sort()
    if not len(words):
        return np.zeros(0, np.int64), []
    known = words.drop_nulls().to_list()
    return column.cast(pl.Enum(known)).to_physical().cast(pl.Int64).fill_null(len(known)).to_numpy(), known + [None] * (
        len(words) - len(known)
    )


def kinds_of(frame, *names):
    """The rows of each of a few kinds, without the columns that name the kind."""
    for kind in frame.select(names).unique().sort(names).rows():
        yield kind, frame.filter(*(pl.col(name) == value for name, value in zip(names, kind))).drop(names)


# A transfer whose worker left brought nothing either
FAILED_TRANSFER = ["failed", "worker left"]


def cause(column="error"):
    """A short name for the text of an error."""
    found = pl.when(pl.col(column).is_null()).then(pl.lit("not known"))
    for name, pattern in CAUSES:
        found = found.when(pl.col(column).str.contains(pattern)).then(pl.lit(name))
    return found.otherwise(pl.lit("other"))


@metric(
    "How much data went which way?",
    "Transfers by their end.  Files that a task writes at its worker are no transfer.",
    ("transfers",),
    {
        "main": {
            "route": ("", "manager to worker, worker to worker, url to worker, worker to manager"),
            "purpose": ("", "needed, extra copy, result, stdout, checkpoint"),
            "transfers": ("transfers", "ended"),
            "ok": ("transfers", "that worked"),
            "failed": ("transfers", "that failed or whose worker left"),
            "bytes": ("bytes", "of those that worked"),
            "seconds": ("s", "time of those from the start of the fetch to its end, all added"),
            "p50_speed": ("bytes/s", "median speed of those that took at least 1 ms"),
            "p10_speed": ("bytes/s", "a tenth of these had less"),
            "waited_p50_s": (
                "s",
                (
                    "median time from the request to the start of the fetch, null for a transfer of the "
                    "manager, which begins at once"
                ),
            ),
            "waited_max_s": ("s", "longest of these times"),
            "took_p50_s": ("s", "median time from the start of the fetch to its end, with the time to connect"),
            "took_max_s": ("s", "longest"),
        }
    },
    filters=("host",),
    first=AS_IT_IS,
)
def routes(result, facts, a, b):
    every = facts["transfers"]
    rows = inside(
        every.select("route", "purpose", "requested", "started", "ended", "seconds", "bytes", "result").drop_nulls(
            "ended"
        ),
        a,
        b,
        facts["run"]["duration_s"][0],
        "ended",
    )
    speed = (pl.col("bytes") / pl.col("seconds")).filter(pl.col("seconds") >= 0.001)
    counts = rows.group_by("route", "purpose").agg(
        transfers=pl.len().cast(pl.Int64),
        ok=(pl.col("result") == "ok").sum().cast(pl.Int64),
        failed=pl.col("result").is_in(FAILED_TRANSFER).sum().cast(pl.Int64),
        **{c: pl.col(c).filter(pl.col("result") == "ok").sum() for c in ("bytes", "seconds")},
    )
    wait = pl.col("started") - pl.col("requested")
    # There are few of these groups, and a median of a whole column is faster than one in a group
    times = [
        mine.select(
            route=pl.lit(route),
            purpose=pl.lit(purpose),
            p50_speed=speed.median(),
            p10_speed=speed.quantile(0.1, "linear"),
            **(
                {"waited_p50_s": wait.median(), "waited_max_s": wait.max()}
                if "manager" not in route
                else dict.fromkeys(("waited_p50_s", "waited_max_s"), pl.lit(None, pl.Float64))
            ),
            took_p50_s=pl.col("seconds").median(),
            took_max_s=pl.col("seconds").max(),
        )
        for (route, purpose), mine in kinds_of(
            rows.filter(pl.col("result") == "ok").drop("ended", "result"), "route", "purpose"
        )
    ]
    nothing = pl.DataFrame(
        schema={
            "route": pl.String,
            "purpose": pl.String,
            **dict.fromkeys(
                ("p50_speed", "p10_speed", "waited_p50_s", "waited_max_s", "took_p50_s", "took_max_s"), pl.Float64
            ),
        }
    )
    result.tables["main"] = counts.join(pl.concat([nothing, *times]), ["route", "purpose"], "left").sort(
        "bytes", "route", "purpose", descending=[True, False, False]
    )
    result.counted = result.total = len(rows)
    if silent := int((every["result"] == "end not in the log").sum()):
        result.left_out.append(
            [
                silent,
                "transfers without a line about the end, which are of empty files and of files that no task waited for",
            ]
        )
    if open_ := every["ended"].null_count() - silent:
        result.left_out.append([open_, "transfers that had not finished when the log ended"])


@metric(
    "When did data move, and how fast?",
    "Bytes of transfers that worked, spread evenly from their start to their end.",
    ("transfers",),
    {
        "main": {
            **BUCKET,
            "series": ("", "route, and its purpose behind a comma when the parameter by says so"),
            "rate": ("bytes/s", "mean over the step"),
            "bytes": ("bytes", "in the step"),
        },
        "whole": {
            "series": ("", "as in main"),
            "bytes": ("bytes", "in the time range"),
            "most": ("bytes/s", "highest rate of a step"),
        },
    },
    params={"by": ("route", "route for one line for each route, purpose for one line for each route and purpose")},
    filters=("host",),
    first=(({"by": "purpose"}, {}),),
)
def throughput(result, facts, a, b, by):
    if by not in ("route", "purpose"):
        raise ValueError(f"throughput goes by route or by purpose, not by {by}")
    bounds, result.bucket_s = edges(a, b)
    length = facts["run"]["duration_s"][0]

    def make():
        good = (
            facts["transfers"]
            .filter((pl.col("result") == "ok") & pl.col("ended").is_not_null())
            .select(
                "ended",
                "route",
                "purpose",
                begin=pl.coalesce("started", "requested").clip(0, length),
                seconds=pl.col("seconds").fill_null(0),
                size=pl.col("bytes").fill_null(0).cast(pl.Float64),
            )
        )
        # Where only the seconds are known, they end at the end
        good = good.with_columns(
            begin=pl.max_horizontal(pl.min_horizontal("begin", pl.col("ended") - pl.col("seconds")), pl.lit(0.0))
        )
        parts = {
            ", ".join(names): mine
            for names, mine in kinds_of(good, *(("route", "purpose") if by == "purpose" else ("route",)))
        }
        out = {}
        for name in sorted(parts, key=lambda s: (ROUTES.index(s.split(",")[0]), s)):
            mine = parts.pop(name)
            long = mine.filter(pl.col("ended") > pl.col("begin")).with_columns(
                rate=pl.col("size") / (pl.col("ended") - pl.col("begin"))
            )
            at_once = mine.filter(pl.col("ended") <= pl.col("begin")).sort("ended")
            at, line = lines_by(
                ["rate"],
                np.zeros(len(long), np.int8),
                *(long[c].to_numpy() for c in ("begin", "ended", "rate")),
                exact_zero=True,
            )
            line = line["rate"]  # nothing is left over by adding many rates
            out[name] = (
                at,
                line,
                at_once["ended"].to_numpy(),
                np.append(0.0, np.cumsum(at_once["size"].to_numpy())),
                np.sort(long["begin"].to_numpy()),
                np.sort(long["ended"].to_numpy()),
            )
        return out

    main, whole, span = [], [], np.diff(bounds)
    for name, (at, line, ends, sums, began, ended) in result.once(f"throughput {by}", make).items():
        place = np.searchsorted(ends, bounds, side="left")
        if b >= length:
            place[-1] = len(ends)
        moved = np.maximum(bucketed(at, line, bounds)[0] * span, 0) + np.diff(sums[place])
        rate = moved / np.maximum(span, 1e-12)
        main.append(
            pl.DataFrame(
                {"start": bounds[:-1], "end": bounds[1:], "series": [name] * len(moved), "rate": rate, "bytes": moved}
            )
        )
        whole.append({"series": name, "bytes": float(moved.sum()), "most": float(rate.max())})
        result.counted += int(
            np.searchsorted(began, b, side="left") - np.searchsorted(ended, a, side="right") + place[-1] - place[0]
        )
    result.tables["main"] = (
        pl.concat(main)
        if main
        else pl.DataFrame(
            schema={
                "start": pl.Float64,
                "end": pl.Float64,
                "series": pl.String,
                "rate": pl.Float64,
                "bytes": pl.Float64,
            }
        )
    )
    result.tables["whole"] = pl.DataFrame(whole, schema={"series": pl.String, "bytes": pl.Float64, "most": pl.Float64})
    result.total = result.counted


@metric(
    "How many transfers were under way, and did they queue?",
    (
        "Transfers to workers from other workers and from urls, from the request of the manager to its "
        "answer, as the mean over each step with the lowest and highest value."
    ),
    ("transfers",),
    level_columns(
        "transfers",
        (
            "moving from the start of the fetch to its end, waiting when it was asked for and had not begun, "
            "fails for the whole time of one that failed or whose worker left, all for these three together"
        ),
    ),
    filters=("host",),
    first=AS_IT_IS,
)
def transfers_open(result, facts, a, b):
    bounds, result.bucket_s = edges(a, b)

    def make():
        rows = (
            facts["transfers"]
            .filter(pl.col("route").is_in(["worker to worker", "url to worker"]))
            .select("requested", "started", "result", end=pl.col("ended").fill_null(facts["run"]["duration_s"][0]))
        )
        ok = ~pl.col("result").is_in(FAILED_TRANSFER)
        rows = rows.with_columns(begun=pl.min_horizontal(pl.coalesce("started", "end"), "end"))
        return rows.select("requested", "end"), lines_of(
            {
                "moving": rows.filter(ok).select(start="begun", end="end"),
                "waiting": rows.filter(ok).select(start="requested", end="begun"),
                "fails": rows.filter(~ok).select(start="requested", end="end"),
            }
        )

    rows, lines = result.once("transfers open", make)
    names = ("moving", "waiting", "fails")
    show_levels(result, in_buckets(lines, bounds, {**{name: [name] for name in names}, "all": names}), bounds)
    result.counted = result.total = len(overlapping(rows, a, b, "requested"))


@metric(
    "Do transfers between workers work?",
    "Transfers between workers by their end.",
    ("transfers", "sessions"),
    {
        "main": {
            **BUCKET,
            "series": (
                "",
                "needed ok, needed failed, extra copy ok, extra copy failed.  Failed includes a worker that left",
            ),
            "count": ("transfers", "in the step"),
        },
        "errors": {
            "cause": ("", "short name of the error, or worker left"),
            "same_machine": ("", "both ends on one machine"),
            "transfers": ("transfers", "that failed"),
            "sources": ("", "machines they came from"),
            "example": ("", "one error text"),
            "first_line": ("line", "line of the first one"),
        },
        "sources": {
            "host": ("", "machine that sends"),
            "failed": ("transfers", "that failed"),
            "transfers": ("transfers", "ended"),
        },
        "places": {
            "same_machine": ("", "both ends on one machine"),
            "transfers": ("transfers", "ended"),
            "ok": ("transfers", "that worked"),
            "failed": ("transfers", "that failed or whose worker left"),
        },
        "totals": total_of("transfers"),
    },
    filters=("host",),
    first=AS_IT_IS,
)
def peer_transfers(result, facts, a, b):
    bounds, result.bucket_s = edges(a, b)
    rows = facts["transfers"].filter((pl.col("route") == "worker to worker") & pl.col("ended").is_not_null())
    rows = inside(rows, a, b, facts["run"]["duration_s"][0], "ended").with_columns(ok=pl.col("result") == "ok")
    rows = rows.with_columns(series=pl.col("purpose") + pl.when("ok").then(pl.lit(" ok")).otherwise(pl.lit(" failed")))
    result.tables["main"] = counts_over_time(
        rows, "ended", bounds, ["needed ok", "needed failed", "extra copy ok", "extra copy failed"]
    )
    totals(result)
    source = facts.every_session().select(source_session="session", host="host")
    bad = (
        rows.filter(~pl.col("ok"))
        .join(source, "source_session", "left")
        .sort("line")
        .with_columns(cause=pl.when(pl.col("result") == "worker left").then(pl.lit("worker left")).otherwise(cause()))
    )
    result.tables["errors"] = (
        bad.group_by("cause", "same_machine")
        .agg(
            transfers=pl.len().cast(pl.Int64),
            sources=pl.col("host").n_unique().cast(pl.Int64),
            example=pl.col("error").drop_nulls().first(),
            first_line=pl.col("end_line").min(),
        )
        .sort("transfers", "cause", descending=[True, False])
    )
    result.tables["sources"] = (
        rows.join(source, "source_session", "left")
        .group_by("host")
        .agg(failed=(~pl.col("ok")).sum().cast(pl.Int64), transfers=pl.len().cast(pl.Int64))
        .filter(pl.col("failed") > 0)
        .sort("failed", "host", descending=[True, False])
    )
    result.tables["places"] = (
        rows.group_by("same_machine")
        .agg(
            transfers=pl.len().cast(pl.Int64),
            ok=pl.col("ok").sum().cast(pl.Int64),
            failed=(~pl.col("ok")).sum().cast(pl.Int64),
        )
        .sort("same_machine")
    )
    result.counted = result.total = len(rows)


@metric(
    "Which machine sends to which, and how well?",
    "Transfers between workers by their end, for each pair of machines.",
    ("transfers", "sessions"),
    {
        "main": {
            "source": ("", "machine that sends"),
            "target": ("", "machine that receives"),
            "transfers": ("transfers", "ended"),
            "failed": ("transfers", "that failed or whose worker left"),
            "bytes": ("bytes", "of those that worked"),
            "speed": ("bytes/s", "bytes over time of those with at least 1 MiB, null when there was none"),
        },
        "machines": {
            "host": ("", "machine, in the order of the names"),
            "transfers": ("transfers", "from it or to it"),
        },
    },
    params={
        "most": (400, "machines, those with the most transfers that failed and then those with the most transfers")
    },
)
def host_matrix(result, facts, a, b, most):
    rows = facts["transfers"].filter((pl.col("route") == "worker to worker") & pl.col("ended").is_not_null())
    rows = inside(rows, a, b, facts["run"]["duration_s"][0], "ended")
    host = facts["sessions"].select("session", "host")
    result.total = len(rows)
    rows = rows.join(host.rename({"session": "source_session", "host": "source"}), "source_session").join(
        host.rename({"session": "dest_session", "host": "target"}), "dest_session"
    )
    if result.total > len(rows):
        result.left_out.append([result.total - len(rows), "transfers whose source the log does not name"])
    ok = pl.col("result") == "ok"
    timed = ok & (pl.col("seconds") > 0) & (pl.col("bytes") >= LARGE_FILE)
    pairs = rows.group_by("source", "target").agg(
        transfers=pl.len().cast(pl.Int64),
        failed=(~ok).sum().cast(pl.Int64),
        bytes=pl.col("bytes").filter(ok).sum(),
        speed=pl.when(timed.any()).then(pl.col("bytes").filter(timed).sum() / pl.col("seconds").filter(timed).sum()),
    )
    ends = pl.concat(
        [
            pairs.select("transfers", "failed", host="source"),
            pairs.filter(pl.col("source") != pl.col("target")).select("transfers", "failed", host="target"),
        ]
    )
    hosts = (
        ends.group_by("host")
        .agg(pl.col("transfers", "failed").sum())
        .sort("failed", "transfers", "host", descending=[True, True, False])
        .head(most)
    )
    names = sorted(hosts["host"], key=natural)
    result.tables["machines"] = pl.DataFrame({"host": names}, schema={"host": pl.String}).join(
        hosts.select("host", "transfers"), "host", "left", maintain_order="left"
    )
    result.tables["main"] = pairs.filter(pl.col("source").is_in(names) & pl.col("target").is_in(names)).sort(
        "source", "target"
    )
    result.counted = int(result.tables["main"]["transfers"].sum())
    if len(rows) > result.counted:
        result.left_out.append(
            [
                len(rows) - result.counted,
                f"transfers from or to a machine that is not among the {most:,} with the most",
            ]
        )


@metric(
    "How much did each machine send and receive, with which speed, and how many of its transfers failed?",
    "Transfers between workers by their end, for each machine, and files from the manager.",
    ("transfers", "sessions", "source_skips"),
    {
        "main": {
            "host": ("", "machine"),
            "sent": ("transfers", "to other workers, ended"),
            "sent_bytes": ("bytes", "of those that worked"),
            "send_failed": ("transfers", "that failed or whose worker left"),
            "send_speed": ("bytes/s", "median speed of those to another machine that took at least 10 ms"),
            "slow": (
                "",
                "its speed is less than a tenth of the median of all machines, with at least 20 transfers and 60 s",
            ),
            "received": ("transfers", "from other workers, ended"),
            "received_bytes": ("bytes", "of those that worked"),
            "receive_failed": ("transfers", "that failed or whose worker left"),
            "receive_speed": ("bytes/s", "as send_speed"),
            "from_manager_bytes": ("bytes", "from the manager"),
            "avoided": (
                "times",
                (
                    "that the manager did not take it as a source, when a transfer from it or to it had "
                    "failed shortly before, by the minute.  The log names an address, and machines that share "
                    "one have the same number"
                ),
            ),
        },
        "whole": {
            "usual_speed": ("bytes/s", "median of send_speed over the machines with at least 20 such transfers"),
            "slow": ("machines", "with less than a tenth of it"),
        },
    },
    filters=("host",),
    first=AS_IT_IS,
)
def host_transfers(result, facts, a, b):
    length = facts["run"]["duration_s"][0]
    place = facts["sessions"].select("session", "host", ip=pl.col("address").str.replace(r":\d+$", ""))
    rows = inside(
        facts["transfers"].filter(pl.col("dest_session").is_not_null() & pl.col("ended").is_not_null()),
        a,
        b,
        length,
        "ended",
    ).select("route", "source_session", "dest_session", "same_machine", "seconds", "bytes", ok=pl.col("result") == "ok")
    peers = rows.filter(pl.col("route") == "worker to worker")
    timed = pl.col("ok") & (pl.col("seconds") >= 0.01) & ~pl.col("same_machine")
    speed = (pl.col("bytes") / pl.col("seconds")).filter(timed)

    def side(column, names):
        n, size, failed, fast = names
        return (
            peers.join(place, left_on=column, right_on="session")
            .group_by("host")
            .agg(
                pl.len().cast(pl.Int64).alias(n),
                pl.col("bytes").filter("ok").sum().alias(size),
                (~pl.col("ok")).sum().cast(pl.Int64).alias(failed),
                speed.median().alias(fast),
                timed.sum().alias(f"{n}_timed"),
                pl.col("seconds").filter(timed).sum().alias(f"{n}_s"),
            )
        )

    given = (
        rows.filter((pl.col("route") == "manager to worker") & pl.col("ok"))
        .join(place, left_on="dest_session", right_on="session")
        .group_by("host")
        .agg(from_manager_bytes=pl.col("bytes").sum())
    )
    skips = (
        inside(facts["source_skips"], a, b, length, "minute")
        .group_by("host")
        .agg(avoided=pl.col("times").sum())
        .rename({"host": "ip"})
    )
    skips = (
        pl.concat([place.select("host", "ip"), place.select("host", ip="host")])
        .unique()
        .join(skips, "ip")
        .group_by("host")
        .agg(pl.col("avoided").sum())
    )
    table = open_connections(facts, a, b).select("host").unique()
    for frame in (
        side("source_session", ("sent", "sent_bytes", "send_failed", "send_speed")),
        side("dest_session", ("received", "received_bytes", "receive_failed", "receive_speed")),
        given,
        skips,
    ):
        table = table.join(frame, "host", "full" if frame is not skips else "left", coalesce=True)
    enough = table.filter(pl.col("sent_timed") >= 20)
    usual = enough["send_speed"].median()
    counts = [
        "sent",
        "sent_bytes",
        "send_failed",
        "received",
        "received_bytes",
        "receive_failed",
        "from_manager_bytes",
        "avoided",
    ]
    slow = (
        (pl.col("sent_timed") >= 20)
        & (pl.col("sent_s") >= 60)
        & (pl.col("send_speed") < 0.1 * (usual or 0))
        & (len(enough) >= 3)
    )
    table = table.with_columns(pl.col(counts).fill_null(0), slow=slow.fill_null(False))
    result.tables["main"] = table.sort("sent_bytes", "host", descending=[True, False])
    result.tables["main"] = result.tables["main"].select(
        [c for c in result.tables["main"].columns if not c.endswith(("_timed", "_s"))]
    )
    result.tables["whole"] = pl.DataFrame(
        {"usual_speed": [usual], "slow": [int(table["slow"].sum())]}, schema_overrides={"usual_speed": pl.Float64}
    )
    result.counted = result.total = len(rows)


@metric(
    "How often was an input already at the worker?",
    "Input files of attempts by their dispatch.",
    ("task_files", "attempts", "files"),
    {
        "main": {
            "kind": ("", "kind of the file"),
            "source": (
                "",
                (
                    "cached when it needed no new transfer, also when one was on its way, or the route of the "
                    "transfer that brought it"
                ),
            ),
            "inputs": ("inputs", "pairs of an attempt and a file"),
            "bytes": ("bytes", "their size"),
            "share": ("fraction", "part of the inputs of this kind"),
        }
    },
    filters=("kind", "category", "host", "result", "reason"),
    first=AS_IT_IS,
)
def cache_hits(result, facts, a, b):
    def make():
        """The dispatch, the size, and the number of the pair of kind and source for each input."""
        of, files = facts["task_files"], facts["files"]
        mine = np.flatnonzero((of["direction"] == "input").to_numpy())
        attempt = find(place_of(facts["attempts"]["attempt"].to_numpy()), of["attempt"].to_numpy()[mine])
        file = find(place_of(files["file"].to_numpy()), of["file"].to_numpy()[mine])
        mine, attempt, file = mine[attempt >= 0], attempt[attempt >= 0], file[attempt >= 0]
        # Few words stand in many rows, and a number takes the place of each of them
        (kind, kinds), (source, sources) = (codes_and_words(column) for column in (files["kind"], of["source"]))
        pair = np.append(kind, -1)[file] * len(sources) + source[mine]
        names = [(k, s) for k in kinds for s in sources] + [(None, s) for s in sources]
        return (
            facts["attempts"]["dispatched"].to_numpy()[attempt],
            np.where(pair < 0, pair + len(names), pair).astype(np.int16),
            np.append(files["bytes"].fill_null(0).to_numpy(), 0)[file],
            names,
        )

    dispatched, pair, size, names = result.once("inputs", make)
    here = (dispatched >= a) & ((dispatched <= b) if b >= facts["run"]["duration_s"][0] else (dispatched < b))
    if not here.all():
        pair, size = pair[here], size[here]
    inputs = np.bincount(pair, minlength=len(names))
    table = pl.DataFrame(
        {
            "kind": [k for k, _ in names],
            "source": [s for _, s in names],
            "inputs": inputs,
            "bytes": np.rint(np.bincount(pair, size, len(names))).astype(np.int64),
        },
        schema={"kind": pl.String, "source": pl.String, "inputs": pl.Int64, "bytes": pl.Int64},
    ).filter(pl.col("inputs") > 0)
    result.tables["main"] = table.with_columns(share=pl.col("inputs") / pl.col("inputs").sum().over("kind")).sort(
        "kind", "source"
    )
    result.counted = result.total = len(pair)


@metric(
    "How much data did the workers hold?",
    "Bytes of all copies at all workers, as the mean over each step with the lowest and highest value.",
    ("replicas", "files"),
    level_columns("bytes", "kind of the file, and all for all of them"),
    filters=("host",),
    first=AS_IT_IS,
)
def cached_bytes(result, facts, a, b):
    bounds, result.bucket_s = edges(a, b)
    length = facts["run"]["duration_s"][0]

    def make():
        r = facts["replicas"].select("file", "start", pl.col("end").fill_null(length), pl.col("bytes").fill_null(0))
        kind, names = codes_and_words(facts["files"]["kind"].fill_null("unknown"))
        kind = np.append(kind, -1)[find(place_of(facts["files"]["file"].to_numpy()), r["file"].to_numpy())]
        r = r.select("start", "end", "bytes")
        parts = {name: r.filter(pl.Series(kind == n)) for n, name in enumerate(names)}
        kinds = sorted(
            (name for name, part in parts.items() if len(part)), key=lambda name: (-parts[name]["bytes"].sum(), name)
        )
        return (
            kinds,
            r.select("start", "end").filter(pl.Series(kind >= 0)),
            lines_of({name: parts[name] for name in kinds}, weight="bytes"),
        )

    kinds, r, lines = result.once("cached bytes", make)
    show_levels(result, in_buckets(lines, bounds, {**{kind: [kind] for kind in kinds}, "all": kinds}), bounds)
    result.counted = result.total = len(overlapping(r, a, b))


@metric(
    "How large is one copy of every file?",
    (
        "Bytes of all files with at least one copy at a worker, each counted once, as the mean over each "
        "step with the lowest and highest value."
    ),
    ("replicas",),
    level_columns("bytes", "one copy"),
    filters=("host",),
    first=AS_IT_IS,
)
def distinct_bytes(result, facts, a, b):
    bounds, result.bucket_s = edges(a, b)

    def make():
        r = facts["replicas"].select("file", "start", "end", "bytes")
        size = np.zeros(int(r["file"].max() or 0) + 1)
        np.maximum.at(size, r["file"].to_numpy(), r["bytes"].fill_null(0).to_numpy().astype(float))
        file, time, copies = open_copies(r.with_columns(pl.col("end").fill_null(facts["run"]["duration_s"][0])))
        there = np.append(copies["copies"] > 0, False)
        new = np.flatnonzero(there & ~np.append(False, there[:-1]))
        gone = np.flatnonzero(~there & np.append(False, there[:-1]))
        r = pl.DataFrame({"file": file[new], "start": time[new], "end": time[gone], "bytes": size[file[new]]})
        return r.select("file", "start", "end"), lines_of({"one copy": r}, weight="bytes")

    r, lines = result.once("distinct bytes", make)
    show_levels(result, in_buckets(lines, bounds, {"one copy": ["one copy"]}), bounds)
    result.counted = result.total = count_files(overlapping(r, a, b))


@metric(
    "How much data had been put into the caches, and how much of it was there for the first time?",
    (
        "Bytes of all copies that workers had got since the beginning of the run, as the mean over each step with the "
        "lowest and highest value, which are those at its two ends."
    ),
    ("replicas", "files"),
    level_columns(
        "bytes",
        "copies for all copies, files for the first copy of each file, made for the first copy of each file that a "
        "task made",
    ),
    filters=("host",),
    first=AS_IT_IS,
)
def copied_bytes(result, facts, a, b):
    bounds, result.bucket_s = edges(a, b)

    def make():
        r = facts["replicas"].select("file", "start", "bytes").sort("start", maintain_order=True)
        new = r.select(pl.col("file").is_first_distinct()).to_series()
        made = r["file"].is_in(facts["files"].filter(pl.col("producer").is_not_null())["file"].implode())
        size = r["bytes"].fill_null(0)
        parts = {"copies": size, "files": size * new, "made": size * (new & made)}
        lines = {name: np.append(0.0, np.cumsum(part.to_numpy())) for name, part in parts.items()}
        return r["start"], (np.append(0.0, r["start"].to_numpy()), lines), r["bytes"].is_null()

    start, lines, missing = result.once("copied bytes", make)
    show_levels(result, in_buckets(lines, bounds, {name: [name] for name in lines[1]}), bounds)
    result.counted = result.total = int(np.searchsorted(start.to_numpy(), b, side="right"))
    if short := int(missing[: result.counted].sum()):
        result.left_out.append([short, "copies of which the log does not say the size"])


def open_copies(rows, **more):
    """The files, the moments, and the number of copies of the file from then on, in the order of the files.
    What is in more is counted at each moment by the rows of a rule that end then."""
    file, start, end = (
        rows["file"].to_numpy(),
        *(np.rint(rows[c].fill_null(-1).to_numpy() * 1e6).astype(np.int64) for c in ("start", "end")),
    )
    known = rows["end"].is_not_null().to_numpy()
    parts = {"copies": [(file, start, 1), (file[known], end[known], -1)]}
    for name, rule in more.items():
        mine = known & rule.fill_null(False).to_numpy()
        parts[name] = [(file[mine], end[mine], 1)]
    files, time, sums = together_by(parts)
    total = np.cumsum(sums["copies"])
    first = np.flatnonzero(np.append(True, files[1:] != files[:-1])[: len(files)])
    sums["copies"] = total - np.repeat(np.append(0, total)[first], np.diff(np.append(first, len(files))))
    return (
        files,
        pl.Series(time) / 1e6,
        sums,
    )  # Polars made the times in the tables, and numpy would round some of them in another way


def lines_in_window(at, values, bounds):
    """The buckets of the lines of the whole run, with a line that begins where the window does."""
    start = whole_microseconds(bounds)[0]
    first = max(int(np.searchsorted(at, start, side="right")) - 1, 0)
    at = np.append(max(at[first], start), at[first + 1 :])
    return in_buckets(
        (at, {name: line if line is None else line[first:] for name, line in values.items()}),
        bounds,
        {name: [name] for name in values},
    )


def count_files(rows):
    """How many files are in rows that stand in the order of the files."""
    return int(rows.select(is_first_row("file").sum()).item())


def numbers_of_copies(result, facts):
    """The number of copies of each temporary file from each time up to stop, in the order of the files.

    A file with 0 copies is lost then.
    """

    def make():
        length = facts["run"]["duration_s"][0]
        about = facts["files"].select(
            "file", "deleted", temp=((pl.col("kind") == "temp") & pl.col("first_copy").is_not_null()).fill_null(False)
        )
        places = place_of(about["file"].to_numpy())
        temp = np.append(about["temp"].to_numpy(), False)
        rows = (
            facts["replicas"]
            .select("file", "start", "end", "end_reason")
            .filter(pl.Series(temp[find(places, facts["replicas"]["file"].to_numpy())]))
        )
        file, time, counts = open_copies(rows, lost=rows["end_reason"].is_in(["worker left", "worker lost its state"]))
        # Without a copy the file only counts as lost when a worker took the last one with it
        e = pl.DataFrame(
            {
                "file": file,
                "time": time,
                "copies": counts["copies"],
                "deleted": about["deleted"][pl.Series(find(places, file))],
            }
        )
        e = e.with_columns(until=value_near("file", "time", -1)).filter(
            pl.Series((counts["copies"] > 0) | (counts["lost"] > 0))
        )
        e = e.with_columns(
            stop=pl.min_horizontal(pl.col("until").fill_null(length), pl.col("deleted").fill_null(length))
        ).drop("deleted")
        return e.filter(pl.col("stop") > pl.col("time"))

    return result.once("numbers of copies", make)


@metric(
    "How many copies did temporary files have?",
    (
        "Temporary files from their first copy until the program deletes them or their last copy is deleted "
        "on purpose.  Files with 0 copies are lost at that moment."
    ),
    ("replicas", "files"),
    level_columns("files", "0 copies, 1 copy, 2 copies, 3 or more copies"),
    first=AS_IT_IS,
)
def copies(result, facts, a, b):
    bounds, result.bucket_s = edges(a, b)
    e = numbers_of_copies(result, facts)
    rules = {
        "0 copies": pl.col("copies") <= 0,
        "1 copy": pl.col("copies") == 1,
        "2 copies": pl.col("copies") == 2,
        "3 or more copies": pl.col("copies") >= 3,
    }
    lines = result.once(
        "copies", lambda: {name: lines_of({name: e.filter(rule)}, "time", "stop") for name, rule in rules.items()}
    )
    show_levels(result, {name: lines_in_window(*lines[name], bounds)[name] for name in rules}, bounds)
    result.counted, result.total = (
        count_files(overlapping(e, a, b, "time", "stop")),
        facts["files"].filter((pl.col("kind") == "temp") & pl.col("first_copy").is_not_null()).height,
    )


@metric(
    "Which files were lost, and were they made again?",
    "Temporary files by the moment their last copy went away with its worker, and by the moment they were there again.",
    ("replicas", "files", "sessions", "attempts", "tasks"),
    {
        "main": {
            **BUCKET,
            "series": (
                "",
                (
                    "lost, back when there was a copy again, and at the end when the file was lost after the "
                    "last attempt, which does no harm"
                ),
            ),
            "count": ("files", "in the step"),
        },
        "totals": total_of("files"),
        "events": {
            "host": ("", "machine that had the last copies"),
            "time": ("s", "first of these ends"),
            "files": ("files", "whose last copy went away with it within 10 s"),
            "bytes": ("bytes", "their size"),
            "back": ("files", "of these, that had a copy again later"),
            "back_p50_s": ("s", "median time until then"),
            "category": ("", "category of the tasks that made most of them"),
            "at_end": ("", "after the last attempt"),
            "first_line": ("line", "line of the first of them"),
        },
        "whole": {
            "files": ("files", "lost before the last attempt had ended, each time counted"),
            "bytes": ("bytes", "their size"),
            "back": ("files", "of these, that had a copy again in the time range"),
            "back_later": ("files", "of these, that had a copy again only after the time range"),
            "back_p50_s": ("s", "median time until they had a copy again"),
            "back_max_s": ("s", "longest"),
            "at_end": ("files", "lost after the last attempt"),
        },
    },
    first=AS_IT_IS,
)
def files_lost(result, facts, a, b):
    bounds, result.bucket_s = edges(a, b)
    length = facts["run"]["duration_s"][0]

    def make():
        last = facts["attempts"]["end"].max()
        gone = numbers_of_copies(result, facts).filter(pl.col("copies") <= 0).select("file", "time", "until")
        gone = gone.join(
            facts["files"].select("file", "bytes", "producer"), "file", "left", maintain_order="left"
        ).with_columns(at_end=pl.col("time") >= (length if last is None else last))
        copies = facts["replicas"]
        mine = find(place_of(gone["file"].to_numpy()), copies["file"].to_numpy()) >= 0
        ends = (
            copies.select("file", "session", "end_line", time="end")
            .filter(pl.Series(mine) & copies["end"].is_not_null())
            .join(facts["sessions"].select("session", "host"), "session")
            .sort("end_line")
        )
        ends = ends.group_by("file", "time", maintain_order=True).agg(pl.col("host", "end_line").last())
        return (
            gone.join(ends, ["file", "time"], "left")
            .join(facts["tasks"].select("category", producer="task"), "producer", "left", maintain_order="left")
            .sort("time", "end_line")
        )

    gone = result.once("files lost", make)
    here = inside(gone, a, b, length, "time")
    back = inside(gone.filter(pl.col("until").is_not_null()), a, b, length, "until")
    rows = pl.concat(
        [
            here.select("time", series=pl.when("at_end").then(pl.lit("at the end")).otherwise(pl.lit("lost"))),
            back.select(time="until", series=pl.lit("back")),
        ]
    )
    result.tables["main"] = counts_over_time(rows, "time", bounds, ["lost", "back", "at the end"])
    totals(result)
    away = pl.col("until") - pl.col("time")
    new = (pl.col("time") - pl.col("time").shift(1).over("host")).fill_null(1e9) > 10
    events = (
        here.sort("host", "time")
        .with_columns(event=new.cum_sum())
        .group_by("event", "at_end")  # a worker can take files with it before the last attempt ends and after it
        .agg(
            pl.col("host").first(),
            pl.col("time").min(),
            pl.col("bytes").sum(),
            files=pl.len().cast(pl.Int64),
            back=pl.col("until").count().cast(pl.Int64),
            back_p50_s=away.median(),
            category=pl.col("category").drop_nulls().mode().sort().first(),
            first_line=pl.col("end_line").min(),
        )
    )
    result.tables["events"] = events.drop("event").sort(
        "at_end", "files", "time", "host", descending=[False, True, False, False]
    )
    bad = here.filter(~pl.col("at_end"))
    returned = pl.col("until") <= b if b >= length else pl.col("until") < b
    result.tables["whole"] = bad.select(
        files=pl.len().cast(pl.Int64),
        bytes=pl.col("bytes").sum(),
        back=returned.sum().fill_null(0).cast(pl.Int64),
        back_later=(~returned).sum().fill_null(0).cast(pl.Int64),
        back_p50_s=away.median(),
        back_max_s=away.max(),
    ).with_columns(at_end=pl.lit(len(here) - len(bad), pl.Int64))
    result.counted = result.total = len(here)


ORIGIN = pl.when(pl.col("category").is_not_null()).then(pl.lit("made by a task")).otherwise(pl.lit("from the program"))


@metric(
    "Which files were moved the most?",
    "Transfers by their end, for each file.",
    ("transfers", "files", "tasks"),
    {
        "main": {
            "file": ("id", "files.file"),
            "name": ("", "name in the cache"),
            "path": ("", "path or name at the manager, when the log has it"),
            "origin": ("", "from the program or made by a task"),
            "category": ("", "category of the task that made it"),
            "bytes": ("bytes", "size of the file"),
            "transfers": ("transfers", "ended"),
            "failed": ("transfers", "that failed or whose worker left"),
            "moved_bytes": ("bytes", "of those that worked"),
            "extra_bytes": ("bytes", "of these, for extra copies"),
            "readers": ("tasks", "that read it"),
            "first_line": ("line", "line of the first of these transfers"),
        },
        "groups": {
            "origin": ("", "as in main"),
            "category": ("", "as in main"),
            "files": ("files", "that moved"),
            "bytes": ("bytes", "one copy of each of them"),
            "transfers": ("transfers", "ended"),
            "failed": ("transfers", "that failed or whose worker left"),
            "moved_bytes": ("bytes", "of those that worked"),
            "extra_bytes": ("bytes", "of these, for extra copies"),
            "most": ("transfers", "of one file"),
        },
    },
    params={
        "by": ("bytes", "the order of the table main, bytes for moved_bytes, transfers, or failed"),
        "rows": (20, "rows of the table main"),
    },
    first=AS_IT_IS,
)
def file_costs(result, facts, a, b, by, rows):
    if by not in ("bytes", "transfers", "failed"):
        raise ValueError(f"file_costs cannot be ordered by {by}")
    length = facts["run"]["duration_s"][0]

    def make():
        ok = pl.col("result") == "ok"
        moved = (
            facts["transfers"]
            .filter(pl.col("ended").is_not_null())
            .select(
                "ended",
                "line",
                pl.col("file").fill_null(-1),
                good=ok,
                extra=ok & (pl.col("purpose") == "extra copy"),
                size=pl.col("bytes").fill_null(0),
            )
            .sort("ended")
        )
        return [moved[column].to_numpy() for column in ("ended", "file", "line", "good", "extra", "size")]

    ended, *columns = result.once("moved files", make)
    here = slice(
        int(np.searchsorted(ended, a, side="left")),
        len(ended) if b >= length else int(np.searchsorted(ended, b, side="left")),
    )
    result.total = here.stop - here.start
    named = columns[0][here] >= 0
    file, line, good, extra, size = (column[here][named] for column in columns)
    result.counted = len(file)

    def describe():
        about = (
            facts["files"]
            .select("file", "name", "path", "bytes", "readers", "producer")
            .join(facts["tasks"].select("category", producer="task"), "producer", "left")
            .with_columns(origin=ORIGIN, group=pl.struct("category").rank("dense"))
            .drop("producer")
            .sort("file")
        )
        return (
            about,
            about.select("group", "origin", "category").unique(),
            about.select("file", "group", pl.col("bytes").fill_null(0)),
        )

    about, names, small = result.once("about files", describe)
    # The files have small whole numbers, so counting by number is faster than any grouping
    count = lambda weight: np.rint(
        np.bincount(file, weight, small["file"].max() + 1 if len(small) else 0)[small["file"].to_numpy()]
    ).astype(np.int64)
    each = (
        small.with_columns(
            transfers=count(np.ones(len(file))),
            failed=count(~good),
            moved_bytes=count(good * size),
            extra_bytes=count(extra * size),
        )
        .with_row_index("place")
        .filter(pl.col("transfers") > 0)
    )
    order = {"bytes": "moved_bytes"}.get(by, by)
    top = each.sort(order, "transfers", "file", descending=[True, True, False]).head(rows)
    mine = np.isin(file, top["file"].to_numpy())
    lines = pl.DataFrame({"file": file[mine], "line": line[mine]}).group_by("file").agg(first_line=pl.col("line").min())
    result.tables["main"] = pl.concat(
        [about[top["place"]].drop("group"), top.select("transfers", "failed", "moved_bytes", "extra_bytes")],
        how="horizontal",
    ).join(lines, "file", "left", maintain_order="left")
    result.tables["groups"] = (
        each.group_by("group")
        .agg(
            files=pl.len().cast(pl.Int64),
            bytes=pl.col("bytes").sum(),
            transfers=pl.col("transfers").sum(),
            failed=pl.col("failed").sum(),
            moved_bytes=pl.col("moved_bytes").sum(),
            extra_bytes=pl.col("extra_bytes").sum(),
            most=pl.col("transfers").max(),
        )
        .join(names, "group", "left")
        .drop("group")
        .sort("moved_bytes", "transfers", "category", descending=[True, True, False])
    )
    if result.total > result.counted:
        result.left_out.append(
            [result.total - result.counted, "transfers of the standard output of a task, which is no file"]
        )
