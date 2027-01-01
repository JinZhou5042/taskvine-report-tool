"""The picture of the timeline, by the same rule as web/marks/timeline.js and from the same bytes.

Every pixel stands for the same amount of core time.  A row is as high as the most cores that it had at once, and each
of its pixel columns is divided among the states by the core time that they have there.  What does not come out even
goes along to the next column.  So the coloured area is the core time, and the order of the attempts decides nothing.  A
test compares the pixels with those of the page.

The picture is one image in a figure, so a run with 300,000 attempts makes a file as small as one with 300.
"""

import json
import math
from types import SimpleNamespace

import numpy as np

from ..formatting import natural

# From the top of a row to its bottom.  The four before failed are only there when failures are coloured by their
# reason, and then failed is a lost worker
STATES = (
    "idle",
    "other",
    "waiting",
    "unfinished",
    "cancelled",
    "other reason",
    "exit code",
    "output not fetched",
    "forsaken",
    "failed",
    "recovery",
    "success",
)
IDLE, OTHER, WAITING, UNFINISHED, CANCELLED, _, _, _, _, FAILED, RECOVERY, SUCCESS = range(len(STATES))
REASONS = ("worker lost", "forsaken", "output not fetched", "exit code", "other reason")  # in the order of the legend
NOTHING, BORDER = 255, 254  # no worker, and the place where another worker takes over a row
LEAST_HEIGHT = 3  # pixels, the smallest height of a row
ORDERS = {
    "compact": "a worker that comes takes the first free row",
    "join": "workers by their first connection",
    "machine": "the workers of a machine side by side",
}


def decode(raw):
    """The bytes of metrics/timeline.py as columns."""
    if raw[:4] != b"TVT1":
        raise ValueError("These are not the bytes of a timeline")
    size = int.from_bytes(raw[4:8], "little")
    head = json.loads(raw[8 : 8 + size])
    data = SimpleNamespace(
        tick=head["tick"],
        length=head["length"] / head["tick"],
        attempts=head["attempts"],
        sessions=head["sessions"],
        words=head["words"],
    )
    for column in head["columns"]:
        values = (
            np.frombuffer(raw, column["type"], column["length"], 8 + size + column["place"])
            if "type" in column
            else np.full(column["length"], column["value"])
        )
        setattr(
            data,
            "try_" if column["name"] == "try" else column["name"],
            values if column["name"].endswith("cores") else values.astype(np.int64),
        )
    data.lanes = np.maximum(1, np.ceil(data.session_cores - 1e-6)).astype(np.int64)
    return data


def chosen(data, where):
    """Which attempts and which sessions pass the filter, or None when nothing is left out."""
    known = lambda name, values: [
        len(data.words[name]) if v is None else data.words[name].index(v) if v in data.words[name] else -1
        for v in values
    ]
    attempts = [
        np.isin(getattr(data, name), known(name, where[name]))
        for name in ("kind", "result", "category", "reason")
        if where.get(name)
    ]
    sessions = [np.isin(data.session_host, known("host", where["host"]))] if where.get("host") else []
    if where.get("worker"):
        sessions.append(np.isin(data.session_worker, [int(w) for w in where["worker"]]))
    return np.logical_and.reduce(attempts) if attempts else None, np.logical_and.reduce(sessions) if sessions else None


def reason_group(reason):
    """The reason with a colour of its own that a reason of the log belongs to."""
    return "exit code" if reason == "signal" else reason if reason in REASONS else "other reason"


def states_of_attempts(data, keep=None, reasons=False):
    """The state of each attempt while it runs.  One that fails is lost from its dispatch on."""
    state = np.array([SUCCESS, FAILED, CANCELLED, UNFINISHED])[data.result]
    state = np.where((data.result == 0) & (data.kind == 1), RECOVERY, state)
    if reasons:
        by = np.array(
            [
                FAILED if reason_group(r) == "worker lost" else STATES.index(reason_group(r))
                for r in [*data.words["reason"], None]
            ]
        )
        state = np.where(state == FAILED, by[np.minimum(data.reason, len(by) - 1)], state)
    return state if keep is None else np.where(keep, state, OTHER)


# ------------------------------------------------------------------------------------------------------------ the rows


def order(data, how):
    """The place of each session in the whole run, so that a row does not depend on the window."""
    start, end, worker, host = (
        values.tolist() for values in (data.session_start, data.session_end, data.session_worker, data.session_host)
    )
    lanes = data.lanes.tolist()
    every = sorted(range(data.sessions), key=lambda s: (start[s], s))
    unit, wide = np.zeros(data.sessions, np.int64), []
    if how == "compact":
        until, last = np.zeros(max(data.sessions, 1), np.int64), {}
        for s in every:
            at = last.get(worker[s])
            if at is None or until[at] > start[s]:
                free = np.flatnonzero(until[: len(wide)] <= start[s])
                at = int(free[0]) if len(free) else len(wide)
            if at == len(wide):
                wide.append(0)
            until[at] = max(end[s], start[s] + 1)
            wide[at] = max(wide[at], lanes[s])
            last[worker[s]] = unit[s] = at
        return SimpleNamespace(how=how, unit=unit, wide=np.array(wide, np.int64), group=None, worker=None)
    names, hosts = data.words["host"], list(dict.fromkeys(host[s] for s in every))
    if how == "machine":
        hosts.sort(key=lambda h: natural(names[h] if h < len(names) else ""))
    place = {h: n for n, h in enumerate(hosts)}
    first, groups = {}, []
    for s in sorted(every, key=lambda s: place[host[s]]) if how == "machine" else every:
        if worker[s] not in first:
            first[worker[s]] = len(first)
            groups.append(place[host[s]])
            wide.append(0)
        unit[s] = at = first[worker[s]]
        wide[at] = max(wide[at], lanes[s])
    return SimpleNamespace(
        how=how, unit=unit, wide=np.array(wide, np.int64), group=np.array(groups, np.int64), worker=list(first)
    )


def arrange(data, ranks, window, keep, height, ratio=1):
    """The rows of a window.  A row is a core when that leaves 3 pixels for each of them, else a worker, else a machine,
    else
    several of them.  height is in the pixels of a page, and ratio is how many pixels of the picture one of them has.
    """
    start, end, most = data.session_start, data.session_end, height * 1.2
    inside = (start < window[1]) & (end > window[0]) & (end > start)
    inside = np.flatnonzero(inside if keep is None else inside & keep)
    units = np.unique(ranks.unit[inside])
    cores, row = int(ranks.wide[units].sum()), np.full(data.sessions, -1, np.int64)
    out = SimpleNamespace(how=ranks.how, inside=inside, row=row, units=len(units))
    if cores * LEAST_HEIGHT <= most:
        first = np.concatenate([[0], np.cumsum(ranks.wide[units])])
        row[inside] = first[np.searchsorted(units, ranks.unit[inside])]
        high = round(max(LEAST_HEIGHT, min(max(14, min(28, 96 // max(cores, 1))), height // max(cores, 1))) * ratio)
        starts = [
            (int(first[n]), int(ranks.wide[u]), ranks.worker[u] if ranks.worker else None) for n, u in enumerate(units)
        ]
        out.__dict__.update(
            level="core", each=1, rows=cores, tops=np.arange(cores + 1) * high, weights=np.ones(cores), starts=starts
        )
        return out

    def settle(place, rows):
        """The most cores that each row has at once.  Rows are as high as that."""
        row[inside] = r = place[np.searchsorted(units, ranks.unit[inside])]
        rows_, times = np.concatenate([r, r]), np.concatenate([start[inside], end[inside]])
        change = np.concatenate([data.session_cores[inside], -data.session_cores[inside]]).astype(float)
        by = np.lexsort((change, times, rows_))
        now = np.cumsum(change[by])  # every row comes back to 0 at its end
        weights = np.zeros(rows)
        np.maximum.at(weights, rows_[by], np.round(now, 6))
        return np.where(weights > 0, weights, 1.0)

    level, each, rows, place = "worker", 1, len(units), np.arange(len(units))
    weights = settle(place, rows)
    middle = np.sort(weights)[rows >> 1]
    if middle * most / weights.sum() < LEAST_HEIGHT:
        if ranks.group is not None:
            level = "machine"
            groups = ranks.group[units]
            known = np.unique(groups)
            place, rows = np.searchsorted(known, groups), len(known)
            weights = settle(place, rows)
        # A machine may have a very thin line, and with more machines than that several of them share a row
        each = math.ceil(rows / (height * ratio / 2) if level == "machine" else rows * LEAST_HEIGHT / most)
        if each > 1:
            place, rows = place // each, math.ceil(rows / each)
            weights = settle(place, rows)
    total = weights.sum()
    best = (
        min(most if level == "worker" and each == 1 and middle * height / total < LEAST_HEIGHT else height, 18 * rows)
        * ratio
    )
    tops, along = [0], np.cumsum(weights)
    for r in range(rows):
        tops.append(max(tops[-1] + 1, math.floor(best * along[r] / total + 0.5)))
    out.__dict__.update(level=level, each=max(each, 1), rows=rows, tops=np.array(tops), weights=weights, starts=[])
    return out


def cores_of_attempts(data, rows):
    """The core of each attempt as (attempt, core of its worker, part of that core).  The log does not say which core it
    was,
    so each attempt gets the lowest cores of its worker that are free.
    """
    mine = np.zeros(data.sessions, bool)
    mine[rows.inside] = True
    a, d, cores, session = (values.tolist() for values in (data.a, data.d, data.cores, data.session))
    lanes, free, out = data.lanes.tolist(), {}, []
    for n in np.flatnonzero(mine[data.session] & (data.d > data.a)).tolist():
        s, need = session[n], cores[n]
        count = lanes[s]
        on = free.setdefault(s, [[] for _ in range(count)])
        for lane in range(count):
            on[lane] = [held for held in on[lane] if held[0] > a[n]]
        left = [1 - sum(part for _, part in held) for held in on]

        def put(lane, part):
            nonlocal need
            on[lane].append((d[n], part))
            left[lane] -= part
            need -= part
            out.append((n, lane, part))

        whole = math.floor(need + 1e-6)
        if whole > 1:  # side by side when there is such a place
            at = next((lane for lane in range(count - whole + 1) if min(left[lane : lane + whole]) > 1 - 1e-6), None)
            for lane in range(at, at + whole) if at is not None else ():
                put(lane, 1)
        for lane in range(count):
            if need > 1e-6 and left[lane] >= min(1, need) - 1e-6:
                put(lane, min(1, need))
        for lane in range(count):
            if need > 1e-6 and left[lane] > 1e-6:
                put(lane, min(left[lane], need))
        if need > 1e-6:
            out.append((n, count - 1, need))
    n, lane, part = zip(*out) if out else ((), (), ())
    return np.array(n, np.int64), np.array(lane, np.int64), np.array(part, float)


# --------------------------------------------------------------------------------------------------------- the picture


def paint(data, rows, window, width, ratio, states):
    """One state for each pixel, with the first line at the top."""
    count, tops, weights, core = rows.rows, rows.tops, rows.weights, rows.level == "core"
    low, scale = window[0], width / (window[1] - window[0])
    area, used = np.zeros((len(STATES), count, width)), np.zeros(len(STATES), bool)
    used[IDLE] = True

    def add(state, row, start, end, weight):
        """Puts the core time of bars into the cells that they touch, exactly also for a part of a cell."""
        x0, x1 = np.maximum(0, (start - low) * scale), np.minimum(width, (end - low) * scale)
        used[np.unique(state[end > start])] = True
        seen = x1 > x0
        if not seen.any():
            return
        state, row, x0, x1, weight = (np.broadcast_to(v, seen.shape)[seen] for v in (state, row, x0, x1, weight))
        first, last = np.floor(x0).astype(np.int64), np.minimum(width - 1, np.floor(x1).astype(np.int64))
        base, one = (state * count + row) * width, first == last
        area.reshape(-1)[:] += np.bincount(base + first, np.where(one, x1 - x0, first + 1 - x0) * weight, area.size)
        area.reshape(-1)[:] += np.bincount(base + last, np.where(one, 0, x1 - last) * weight, area.size)
        long, wide = last > first + 1, width + 1
        if long.any():
            line, size = (state * count + row)[long] * wide, len(STATES) * count * wide
            steps = np.bincount(line + first[long] + 1, weight[long], size) - np.bincount(
                line + last[long], weight[long], size
            )
            area[:] += np.cumsum(steps.reshape(len(STATES), count, wide), axis=2)[:, :, :-1]

    def attempts(n, row, weight):
        a, b, c, d, state = data.a[n], data.b[n], data.c[n], data.d[n], states[n]
        late = np.where(state == OTHER, OTHER, WAITING)
        begins = np.where((state == SUCCESS) | (state == RECOVERY), WAITING, state)  # sent, and has not begun
        add(np.where(a >= c, late, begins), row, a, b, weight)
        add(state, row, b, c, weight)
        add(late, row, c, d, weight)

    if core:
        n, lane, part = cores_of_attempts(data, rows)
        seen = (data.a[n] < window[1]) & (data.d[n] > window[0])
        n, lane, part = n[seen], lane[seen], part[seen]
        attempts(n, rows.row[data.session[n]] + lane, part)
        # What is left of a core is idle
        s = np.repeat(rows.inside, data.lanes[rows.inside])
        lanes = np.arange(len(s)) - np.repeat(
            np.cumsum(data.lanes[rows.inside]) - data.lanes[rows.inside], data.lanes[rows.inside]
        )
        add(np.full(len(s), IDLE), rows.row[s] + lanes, data.session_start[s], data.session_end[s], 1.0)
        area[IDLE] = np.maximum(0, area[IDLE] - area[1:].sum(axis=0))
    else:
        row = rows.row[data.session]
        n = np.flatnonzero((row >= 0) & (data.d > data.a) & (data.a < window[1]) & (data.d > window[0]))
        attempts(n, row[n], data.cores[n].astype(float))
        row = rows.row[data.idle_session]
        n = np.flatnonzero((row >= 0) & (data.idle_start < window[1]) & (data.idle_end > window[0]))
        add(np.full(len(n), IDLE), row[n], data.idle_start[n], data.idle_end[n], data.idle_cores[n].astype(float))
    area[area <= 1e-6] = 0

    thick = tops[count] / count if count else 0
    gap = max(1, round(ratio)) if thick >= (6 if core else 5) * ratio else 0
    high = np.diff(tops) - gap
    take = pixels_of_states(area, high, weights, np.flatnonzero(used))
    pixels, look = np.full((tops[count], width), NOTHING, np.uint8), np.array([NOTHING, *range(len(STATES))], np.uint8)
    for r in range(count):  # the empty part is at the top of a row, then the states in their order
        ends = np.cumsum(take[:, r], axis=0)
        kind = (np.arange(high[r])[:, None, None] >= ends[None]).sum(axis=1)
        pixels[tops[r] : tops[r] + high[r]] = look[kind]

    line = max(1, round(ratio / 2))
    if core:  # a thin line between two attempts on a core when there is room
        seen = ((data.d[n] - data.a[n]) * scale >= 4 * ratio) & (data.a[n] > low)
        for x, r in zip(
            np.floor((data.a[n] - low) * scale).astype(int)[seen], (rows.row[data.session[n]] + lane)[seen]
        ):
            pixels[tops[r] : tops[r] + high[r], x : x + line] = NOTHING
    if (
        rows.how == "compact" and rows.each == 1
    ):  # where another worker takes over and the empty place between the two cannot be seen
        last, start, end = {}, data.session_start, data.session_end
        wide = (end - start) * scale >= 8 * ratio
        for s in rows.inside[np.argsort(start[rows.inside], kind="stable")]:
            r = rows.row[s]
            x, before = math.floor((start[s] - low) * scale + 0.5), last.get(r)
            if (
                before is not None
                and data.session_worker[before] != data.session_worker[s]
                and wide[before]
                and wide[s]
                and 0 < x < width
                and (start[s] - end[before]) * scale < 1.5 * ratio
            ):
                pixels[tops[r] : tops[r + (data.lanes[s] if core else 1)] - gap, x : x + line] = BORDER
            last[r] = s
    return pixels


def pixels_of_states(area, high, weights, used):
    """How many pixels each state gets in each column, as (empty and the states, rows, columns).  Whole pixels, and the
    rest of a
    state goes along to its next column.
    """
    kinds, count, width = area.shape
    take = np.zeros((kinds + 1, count, width), np.int32)
    total, each = area.sum(axis=0), high / weights
    full = total * each[:, None] > high[:, None] - 1e-3
    there = area > 0
    alone = (there.sum(axis=0) == 1) & full
    take[1:] = np.where(alone & there, high[None, :, None], 0)
    take[0] = np.where(total > 0, 0, high[:, None])
    hard = (total > 0) & ~alone
    # Each row begins with other rests, else the rare states would come up in all rows at the same time.  They come to 0
    # in a row, since the state with the most core time there takes what the others have
    carry, every = np.zeros((kinds + 1, count)), np.arange(count)
    most = used[np.argmax(area[used].sum(axis=2), axis=0)]
    carry[used + 1] = (every + 1) * np.sqrt(4 * used + 2)[:, None] % 1 - 0.5
    carry[most + 1, every] = 0
    carry[most + 1, every] = -carry.sum(axis=0)
    with np.errstate(divide="ignore", invalid="ignore"):
        unit = np.where(full, high[:, None] / total, each[:, None])
    for x in np.flatnonzero(hard.any(axis=0)):
        r = np.flatnonzero(hard[:, x])
        wish = np.full((kinds + 1, len(r)), np.nan)
        wish[1:] = np.where(there[:, r, x], area[:, r, x] * unit[r, x] + carry[1:, r], np.nan)
        wish[0] = np.where(full[r, x], np.nan, high[r] - total[r, x] * unit[r, x] + carry[0, r])
        known = ~np.isnan(wish)
        got = np.where(known, np.maximum(0, np.floor(np.where(known, wish, 0) + 1e-6)), 0)
        left = high[r] - got.sum(axis=0)
        while (open_ := np.flatnonzero(left)).size:
            sign = np.sign(left[open_])
            rest = np.where(
                known[:, open_] & ((sign > 0) | (got[:, open_] > 0)), (wish[:, open_] - got[:, open_]) * sign, -np.inf
            )
            best = np.argmax(np.roll(rest, -1, axis=0), axis=0)  # with the empty part last, as on the page
            got[(best + 1) % (kinds + 1), open_] += sign
            left[open_] -= sign
        carry[:, r] = np.where(known, wish - got, carry[:, r])
        take[:, r, x] = got
    return take
