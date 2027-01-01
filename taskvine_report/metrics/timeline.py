"""Every attempt of a run as plain numbers for the timeline.

The page gets all attempts at once and never a sample, so it can show any window of time in any order of the rows
without another question.  An attempt with its times is about 30 bytes, and 300,000 of them would be ten times as large
as JSON.

4 bytes      TVT1
4 bytes      length of the head
head         JSON with the columns, the words behind the numbers, and the length of a tick in seconds
columns      one after the other, each from a multiple of 8 bytes on, little endian

Times are whole ticks since the start of the run.  An attempt holds its cores from a to d.  It runs from b to c, before
that it was sent and has not begun, and after that its result is not fetched.  An attempt that held no core has four
equal times.  These times are those of the ledger of the cores, so the picture and core_states show the same.
"""

import json

import numpy as np
import polars as pl

MAGIC = b"TVT1"
RESULTS = ["success", "failed", "cancelled", "unfinished"]
KINDS = ["workflow", "recovery"]
MOST_TICKS = 2**32 - 2


def timeline(facts):
    """The bytes for the page."""
    length = facts["run"]["duration_s"][0]
    tick = 1e-6
    while length / tick > MOST_TICKS:
        tick *= 10
    ticks = lambda seconds: np.rint(seconds.to_numpy() / tick).astype(np.uint32)
    attempts, sessions, ledger = facts["attempts"], facts["sessions"], facts["core_ledger"]
    if not np.array_equal(attempts["attempt"].to_numpy(), np.arange(len(attempts))) or not np.array_equal(
        sessions["session"].to_numpy(), np.arange(len(sessions))
    ):
        raise ValueError("attempts and sessions are not numbered from 0")
    words = {
        name: sorted(set(column.drop_nulls().unique()))
        for name, column in (
            ("category", attempts["category"]),
            ("reason", attempts["reason"]),
            ("host", sessions["host"]),
        )
    }
    code = lambda column, known: column.cast(pl.Enum(known)).to_physical().fill_null(len(known)).to_numpy()

    a, b, c, d = (ticks(attempts["dispatched"]).copy() for _ in range(4))
    state, start, end = ledger["state"], ticks(ledger["start"]), ticks(ledger["end"])
    attempt = ledger["attempt"].fill_null(-1).to_numpy()
    for name, first, later in (("sent", a, (b, c, d)), ("running", b, (c, d)), ("retrieving", c, (d,))):
        rows = (state == name).to_numpy()
        mine = attempt[rows]
        first[mine] = start[rows]
        for times in later:
            times[mine] = end[rows]
    idle = (state == "idle").to_numpy()
    # The picture shows for how long the cores were held, and the words at the pointer say the times that are in the
    # log.  They can differ.  A worker says a moment later that an attempt has begun or stopped, and the cores are free
    # when the worker leaves or when the next attempt has them, which can be before the manager gives the attempt up
    log = [
        np.where(attempts[name].is_null().to_numpy(), held, ticks(attempts[name].fill_null(0.0)))
        for name, held in (("exec_start", b), ("exec_end", c), ("end", d))
    ]
    other = np.flatnonzero((log[0] != b) | (log[1] != c) | (log[2] != d)).astype(np.uint32)
    # A worker has cores from its first report of them on, a moment after it has connected
    known = (
        sessions.select("session", "connected")
        .join(ledger.group_by("session").agg(pl.col("start").min()), "session", "left", maintain_order="left")
        .select(pl.coalesce("start", "connected"))
        .to_series()
    )
    columns = {
        "session": attempts["session"].fill_null(0).to_numpy(),
        "a": a,
        "b": b,
        "c": c,
        "d": d,
        "cores": attempts["cores"].to_numpy().astype(np.float32),
        "task": attempts["task"].to_numpy(),
        "try": attempts["try"].to_numpy(),
        "kind": code(attempts["kind"], KINDS),
        "result": code(attempts["result"], RESULTS),
        "category": code(attempts["category"], words["category"]),
        "reason": code(attempts["reason"], words["reason"]),
        "other": other,
        "other_start": log[0][other],
        "other_stop": log[1][other],
        "other_end": log[2][other],
        "idle_session": ledger["session"].to_numpy()[idle],
        "idle_start": start[idle],
        "idle_end": end[idle],
        "idle_cores": ledger["cores"].to_numpy()[idle].astype(np.float32),
        "session_worker": sessions["worker"].to_numpy(),
        "session_host": code(sessions["host"], words["host"]),
        "session_start": ticks(known),
        "session_end": ticks(sessions["end"]),
        "session_cores": sessions["cores"].fill_null(0.0).to_numpy().astype(np.float32),
    }
    return pack(
        {
            "tick": tick,
            "length": length,
            "attempts": len(attempts),
            "sessions": len(sessions),
            "words": {**words, "result": RESULTS, "kind": KINDS},
        },
        columns,
    )


def pack(head, columns):
    """One block of bytes with a head.

    Whole numbers take the smallest size that has room, and a column with one value is only a word in the head.
    """
    about, parts, place = [], [], 0
    for name, values in columns.items():
        if len(values) and (values == values[0]).all():
            about.append({"name": name, "length": len(values), "value": values[0].item()})
            continue
        if values.dtype != np.float32:
            values = values.astype(
                next(
                    (t for t in (np.uint8, np.uint16) if not len(values) or values.max() <= np.iinfo(t).max), np.uint32
                )
            )
        data = values.tobytes()
        about.append({"name": name, "length": len(values), "type": values.dtype.name, "place": place})
        parts += [data, bytes(-len(data) % 8)]
        place += len(data) + len(parts[-1])
    text = json.dumps({**head, "columns": about}, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace")
    text += b" " * (-(len(text) + 8) % 8)
    return b"".join([MAGIC, len(text).to_bytes(4, "little"), text, *parts])
