"""The transfers of files, each from the line that asks for it to the one that says how it went."""

import polars as pl

from ..arrays import asof
from .log import with_answer
from .worker_clocks import NO_ERRORS

FROM_WORKERS = ("workerip", "worker")  # how a url begins when another worker has the file
OK, FAILED = pl.lit("ok"), pl.lit("failed")


# ------------------------------------------------------------------------------- what workers were told to fetch


def worker_addresses(log, connections):
    """The ip of each worker, and the machine and the port where it gives files to others, as it said itself."""
    return connections.select(
        "session",
        ip=log.word("address").str.replace(r":\d+$", ""),
        host=log.word("transfer_host"),
        port="transfer_port",
    )


def transfer_ports(log, worker_addresses):
    """Which worker gives files at an address, from the line on in which it said so."""
    kinds = ("transfer_port", "transfer_hostport")
    said = (
        pl.concat([log.rows(kind).select("session", "line") for kind in kinds])
        .group_by("session")
        .agg(pl.col("line").min())
    )
    known = worker_addresses.join(said, "session")
    by = lambda name: known.select("port", "line", ip=name, source_session="session").drop_nulls("ip")
    return pl.concat([by("ip"), by("host")])


def fetches(log, file_messages, worker_addresses, transfer_ports):
    """Every "puturl" with which the manager told a worker to fetch a file, the worker that has it, and how it went."""
    asks = file_messages.asks.hstack(parts_of_urls(log, file_messages.asks["url"]))
    ends = worker_answers(log, file_messages).unique("transfer", keep="first", maintain_order=True)
    asks = asks.join(ends, "transfer", "left", maintain_order="left")
    # The addresses as numbers, since there are few of them and millions of transfers
    ips = pl.Enum(pl.concat([asks["ip"], worker_addresses["ip"], transfer_ports["ip"]]).drop_nulls().unique().sort())
    asks, ports, own = (
        frame.with_columns(pl.col("ip").cast(ips).to_physical().cast(pl.Int64))
        for frame in (asks, transfer_ports, worker_addresses.select("session", "ip"))
    )
    peers = pl.col("scheme").is_in(FROM_WORKERS)
    source = asof(asks.select("line", "port", ip=pl.when(peers).then("ip")), ports, ["ip", "port"])["source_session"]
    here, there = own.rename({"ip": "own_ip"}), own.rename({"session": "source_session", "ip": "source_ip"})
    return (
        asks.with_columns(source_session=source)
        .join(here, "session", "left", maintain_order="left")
        .join(there, "source_session", "left", maintain_order="left")
    )


def parts_of_urls(log, urls):
    """The scheme of each url, and the ip and the port when it has both."""
    url = pl.col("url").str
    return (
        pl.DataFrame({"url": log.words(urls)})
        .select(scheme=url.extract(r"^(\w+)://"), parts=url.extract_groups(r"^(\w+)://([^/]*):(\d+)/"))
        .unnest("parts")
        .select(pl.col("scheme").cast(pl.Categorical), ip="2", port=pl.col("3").cast(pl.Int64, strict=False))
    )


def worker_answers(log, file_messages):
    """What the workers said about transfers, "cache-update" for a good one and "cache-invalid" for one that failed.

    Both have the id of the transfer.  The text of the error is the next line of the same worker.
    """
    good = file_messages.reports.select(
        "transfer",
        end_line="line",
        end_t="t",
        ok=pl.lit(True),
        begin=pl.col("start_us") - log.start,
        moved="transfer_us",
        error=pl.lit(None, pl.String),
        real="size",
    )
    texts = log.rows("invalidated").select("session", "line", "t", error=log.word("error"))
    bad = with_answer(file_messages.broken.select("session", "line", "t", "transfer"), texts).select(
        "transfer",
        end_line="line",
        end_t="t",
        ok=pl.lit(False),
        begin=pl.lit(None, pl.Int64),
        moved=pl.lit(None, pl.Int64),
        error="error",
        real=pl.lit(None, pl.Int64),
    )
    return pl.concat([good, bad]).drop_nulls("transfer").sort("end_line", maintain_order=True)


# ------------------------------------------------------------------------------------------------ all transfers


def transfers(log, file_messages, fetches, timed_attempts, connections, transfer_ports, clock_errors=NO_ERRORS):
    """The table of the transfers, in the order in which they were asked for.  Times are those of the manager."""
    parts = [
        sent_by_manager(log, file_messages.puts),
        fetched_by_workers(fetches, clock_errors),
        fetched_by_manager(log, file_messages.gets),
        standard_output(log, timed_attempts),
        checkpoints(log, file_messages, transfer_ports),
    ]
    every = pl.concat(parts, how="diagonal_relaxed").sort("line", maintain_order=True)
    return with_open_ones(every, connections).with_columns(transfer=pl.int_range(pl.len()))


def result_of(ok):
    return pl.when(ok).then(OK).when(~ok).then(FAILED)


def sent_by_manager(log, puts):
    """What the manager sent itself, from "put NAME" up to "received" or a line that it failed.

    It does nothing else in between.
    """
    ends = pl.concat(
        [
            log.rows("received").select("session", "line", "t", "seconds", ok=pl.lit(True)),
            log.rows("put_failed").select("session", "line", "t", seconds=pl.lit(None, pl.Float64), ok=pl.lit(False)),
        ]
    )
    return with_answer(puts.select("session", "line", "t", "file", bytes="size"), ends).select(
        "file",
        "line",
        "bytes",
        "end_line",
        # Only a file with more than 0 bytes gets a line about its end
        no_end=pl.col("ok").is_null() & (pl.col("bytes") == 0),
        route=pl.lit("manager to worker"),
        purpose=pl.lit("needed"),
        dest_session="session",
        requested="t",
        started="t",
        ended="end_t",
        seconds=pl.col("seconds") * 1e6,
        result=result_of(pl.col("ok")),
    )


def fetched_by_workers(fetches, clock_errors):
    """What a worker fetched from another worker, from the manager or from a url, by the clock of the manager."""
    found = fetches.join(clock_errors, "session", "left", maintain_order="left")
    began = pl.max_horizontal(pl.min_horizontal(pl.col("begin") - pl.col("clock_error"), "end_t"), "t")
    peer = pl.col("scheme").is_in(FROM_WORKERS)
    route = (
        pl.when(peer)
        .then(pl.lit("worker to worker"))
        .when(pl.col("scheme") == "manager")
        .then(pl.lit("manager to worker"))
        .otherwise(pl.lit("url to worker"))
    )
    return found.select(
        "file",
        "line",
        "end_line",
        "purpose",
        "error",
        "source_session",
        route=route,
        dest_session="session",
        bytes=pl.coalesce("real", "size"),
        same_machine=pl.when(peer).then(pl.coalesce("source_ip", "ip") == pl.col("own_ip")),
        requested="t",
        started=pl.when((pl.col("begin") > 0) & pl.col("clock_error").is_not_null()).then(began),
        ended="end_t",
        seconds="moved",
        result=result_of(pl.col("ok")),
    )


def fetched_by_manager(log, gets):
    """What the manager asked a worker for with "get NAME".

    The worker answers with the size of the file, and a line at the manager says how it ended.
    """
    ends = pl.concat(
        [
            log.rows(kind).select(
                "line",
                "t",
                session=pl.col("worker") if by_worker else pl.col("session"),
                seconds=pl.col("seconds") if kind == "get_done" else pl.lit(None, pl.Float64),
                result=pl.lit(result),
            )
            for kind, by_worker, result in (
                ("get_done", False, "ok"),
                ("get_failed", True, "failed"),
                ("get_error", False, "not there"),
                ("get_unreadable", True, "not there"),
            )
        ]
    )
    sizes = log.rows("get_header").select("session", "line", "t", bytes="size")
    found = with_answer(gets.select("session", "line", "t", "file"), sizes)
    found = with_answer(found.rename({"end_line": "size_line"}).drop("end_t"), ends)
    return found.select(
        "file",
        "line",
        "bytes",
        "end_line",
        "result",
        # A worker that answered had the file, but the end of a file that no task was waiting for has no line
        no_end=pl.col("result").is_null() & pl.col("size_line").is_not_null(),
        route=pl.lit("worker to manager"),
        purpose=pl.lit("result"),
        source_session="session",
        requested="t",
        started="t",
        ended="end_t",
        seconds=pl.col("seconds") * 1e6,
    )


def standard_output(log, attempts):
    """The standard output of a task, which comes on its own or with the message that the task is complete.

    It is of the last attempt that was sent before.  Its line stands before or after the one that the attempt is
    finished, which depends on the version of TaskVine.
    """
    output = log.rows("stdout_start").select("line", "t", "task", bytes="size")
    return asof(output, attempts.select("task", "session", line="dispatched_line"), "task").select(
        "line",
        "task",
        "bytes",
        end_line="line",
        route=pl.lit("worker to manager"),
        purpose=pl.lit("stdout"),
        source_session="session",
        requested="t",
        started="t",
        ended="t",
        result=OK,
    )


def checkpoints(log, file_messages, transfer_ports):
    """The copies of outputs that go from workers to the vault of vine-graph."""
    results = {
        "checkpoint_end": "ok",
        "checkpoint_failed": "failed",
        "vault_stored": "ok",
        "vault_failed": "failed",
        "vault_gives_up": "given up",
    }
    ends = pl.concat([log.rows(kind).select("file", "line", "t", result=pl.lit(how)) for kind, how in results.items()])
    ends = ends.with_columns(file=file_messages.numbered(ends["file"]))
    # The size stands in the line after the request, or before it in older versions
    sizes = log.rows("vault_asks").select("file", "line", bytes="size")
    sizes = sizes.with_columns(file=file_messages.numbered(sizes["file"]))
    sent = asof(file_messages.sends.select("session", "line", "t", "file"), sizes, "file", strategy="nearest")
    # The vault fetches the file from the address of a worker
    address = pl.col("source").str.extract_groups(r"^(.*):(\d+)$").struct
    fetched = file_messages.checkpoints.select("line", "t", "file", log.word("source"), bytes="size").with_columns(
        ip=address.field("1"), port=address.field("2").cast(pl.Int64)
    )
    fetched = asof(fetched, transfer_ports, ["ip", "port"]).with_columns(session="source_session")
    names = ("line", "t", "file", "session", "bytes")
    return with_answer(pl.concat([sent.select(names), fetched.select(names)]), ends, "file").select(
        "file",
        "line",
        "bytes",
        "end_line",
        "result",
        route=pl.lit("worker to manager"),
        purpose=pl.lit("checkpoint"),
        source_session="session",
        requested="t",
        ended="end_t",
    )


def with_open_ones(transfers, connections):
    """A transfer without an answer ended when its worker left, or was open at the end of the log."""
    left = connections.select(worker="session", left="left", left_line="left_line")
    found = transfers.with_columns(worker=pl.coalesce("dest_session", "source_session")).join(
        left, "worker", "left", maintain_order="left"
    )
    is_open, no_end = pl.col("result").is_null(), pl.col("no_end").fill_null(False)
    with_worker = is_open & ~no_end & pl.col("left").is_not_null()
    return found.with_columns(
        result=pl.when(with_worker)
        .then(pl.lit("worker left"))
        .when(is_open & no_end)
        .then(pl.lit("end not in the log"))
        .when(is_open)
        .then(pl.lit("unfinished"))
        .otherwise("result"),
        ended=pl.when(with_worker).then(pl.max_horizontal("left", "requested")).otherwise("ended"),
        end_line=pl.when(with_worker).then("left_line").otherwise("end_line"),
    )
