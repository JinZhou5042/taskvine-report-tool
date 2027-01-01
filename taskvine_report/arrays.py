"""Columns of whole numbers as arrays, where a row is found by its number instead of by a join.

Tasks, files and connections have small whole numbers, so an array has a place for each of them.
"""

import numpy as np
import polars as pl

NONE = np.iinfo(np.int64).min  # stands for null in an array


def or_null(values):
    """A column of whole numbers where NONE stands for null."""
    column = pl.Series(values)
    return column.set(column == NONE, None)


def numbers(series):
    """A column of whole numbers that are not negative as an array, with -1 for null."""
    return (series.fill_null(-1) if series.null_count() else series).to_numpy()


def can_be_places(series, most):
    """Whether whole numbers can be places in an array that is not much larger than a table of this many rows.

    In a damaged log they can be anything.
    """
    return series.dtype.is_integer() and (series.min() or 0) >= 0 and (series.max() or 0) < 8 * most + 1_000_000


def is_rising(values):
    return len(values) < 2 or bool((values[1:] >= values[:-1]).all())


def place_of(keys, size=None):
    """For each number from 0 on, the last row that has it, or -1.  Keys below 0 do not count."""
    keys = np.asarray(keys)
    out = np.full(size if size is not None else int(keys.max()) + 1 if len(keys) else 0, -1, np.int64)
    known = keys >= 0
    out[keys if known.all() else keys[known]] = np.arange(len(keys)) if known.all() else np.flatnonzero(known)
    return out


def find(places, keys):
    """The row of each key, from what place_of gives, or -1."""
    keys = np.asarray(keys)
    good = (keys >= 0) & (keys < len(places))
    if good.all():
        return places[keys] if len(places) else np.full(len(keys), -1, np.int64)
    return np.where(good, places[np.where(good, keys, 0)] if len(places) else -1, -1)


def rows_at(frame, places):
    """The rows at these places, and a row of nulls where the place is negative."""
    found, frame = pl.Series(places), frame.rechunk()  # rows of a table in several pieces take far longer to pick
    return frame.select(pl.all().gather(found.set(found < 0, None)))


def row_for_each(table, key, size):
    """The table with one row for each number from 0 on, which is the last row that has it as its key, or nulls."""
    return rows_at(table.drop(key), place_of(numbers(table[key]), size))


def words_of(numbers, words):
    """The word with each number, and null for -1."""
    return rows_at(pl.DataFrame({"word": pl.Series(words, dtype=pl.Enum(words))}), numbers)["word"]


def largest_of_each(places, values, size):
    """The largest value for each place, or null.  Values that are null do not count."""
    if values.null_count():
        known = values.is_not_null().to_numpy()
        places, values = places[known], values.drop_nulls()
    out = np.full(size, NONE)
    np.maximum.at(out, places, values.to_numpy())
    return or_null(out)


def one_key(*sides):
    """Two columns of numbers as one number for each row, which is -1 where one of the two is negative.

    It takes the two columns of several tables, and the same pair has the same number in all of them.
    """
    sides = [[np.asarray(x) for x in side] for side in sides]
    most = [max(int(side[n].max(initial=0)) for side in sides) + 1 for n in (0, 1)]
    if most[0] * most[1] >= 2**63:
        # In a damaged log a number can be anything, so its place among all of them stands for it
        for n in (0, 1):
            known = np.unique(np.concatenate([side[n] for side in sides]))
            for side in sides:
                side[n] = np.where(side[n] < 0, -1, np.searchsorted(known, side[n]))
            most[n] = len(known) + 1
        if most[0] * most[1] >= 2**63:
            raise OverflowError("two numbers do not fit into one")
    return [
        np.where((first < 0) | (second < 0), -1, first.astype(np.int64) * most[1] + second) for first, second in sides
    ]


def order_of(keys):
    """The places of the rows in the order of their keys, where equal ones keep their order, like a stable argsort.

    To sort numbers is several times faster than to sort places, so each place becomes the lower part of its number when
    the keys are whole numbers with room for it.
    """
    if not len(keys):
        return np.zeros(0, np.int64)
    low, bits = int(keys.min()), len(keys).bit_length()
    if keys.dtype.kind != "i" or (int(keys.max()) - low).bit_length() + bits > 63:
        return np.argsort(keys, kind="stable")
    both = (keys.astype(np.int64) - low << bits) | np.arange(len(keys))
    both.sort()
    return both & (1 << bits) - 1


def distinct(values):
    """The different numbers in order.  For millions of them it takes a small part of the time of np.unique."""
    return pl.Series(values).unique().sort().to_numpy()


def ranks(values):
    """The different values in order, and the place of each value among them, as np.unique gives it."""
    order = order_of(values)
    values = np.asarray(values)[order]
    new = np.append(True, values[1:] != values[:-1])[: len(values)]
    place = np.empty(len(values), np.int64)
    place[order] = np.cumsum(new) - 1
    return values[new], place


def medians(group, values, groups):
    """The median of the values of each group, as Polars gives it, and NaN for a group without any."""
    order = order_of(group)
    values, stops = values[order], np.cumsum(np.bincount(group, minlength=groups))
    out = np.full(groups, np.nan)
    for n, (start, stop) in enumerate(zip([0, *stops[:-1].tolist()], stops.tolist())):
        if stop > start:
            low, high = (stop - start - 1) // 2, (stop - start) // 2
            part = np.partition(values[start:stop], (low, high))  # a median does not need them sorted
            out[n] = part[low] + (part[high] - part[low]) * 0.5
    return out


def together(parts):
    """Adds up what changes at the same time.

    parts is {name: [(times, changes)]}, where a change is an array or one whole number for all rows.  Gives all times
    in order, each once, and {name: the sum of the changes at each time}.
    """
    every, place = ranks(np.concatenate([times for of in parts.values() for times, _ in of]))
    out, at = {}, 0
    for name, of in parts.items():
        out[name] = np.zeros(len(every), np.int64)
        for times, changes in of:
            np.add.at(out[name], place[at : at + len(times)], changes)
            at += len(times)
    return every, out


def together_by(parts):
    """Adds up what changes at the same time in the same group.

    parts is {name: [(groups, times, changes)]}, with a small number for each group.  Gives the groups, their times and
    the sums, all in the order of groups and times.
    """
    every = [part for of in parts.values() for part in of if len(part[0])]
    low, high = (min((p[1].min() for p in every), default=0), max((p[1].max() for p in every), default=0))
    bits = int(high - low).bit_length()
    if bits + int(max((p[0].max() for p in every), default=0)).bit_length() <= 62:
        code, back = (lambda times: times - low), (lambda n: n + low)
    else:  # the clock of a damaged log can be anywhere
        known = distinct(np.concatenate([p[1] for p in every]))
        bits, code, back = len(known).bit_length(), (lambda times: np.searchsorted(known, times)), (lambda n: known[n])
    keys, sums = together(
        {
            name: [((groups.astype(np.int64) << bits) + code(times), changes) for groups, times, changes in of]
            for name, of in parts.items()
        }
    )
    return keys >> bits, back(keys & (1 << bits) - 1), sums


def asof(left, right, by, on="line", strategy="backward"):
    """The nearest earlier row of right for each row of left, which keeps its order.

    With the strategy forward it is the nearest later one.  A row without a key or a line has none.
    """
    by = [by] if isinstance(by, str) else by
    if right.is_empty():
        found = right.clear(len(left)).drop(on, *by)
        return left.hstack(found.rename({name: name + "_right" for name in found.columns if name in left.columns}))
    found = (
        left.select(on, *by)
        .with_row_index("place of left")
        .sort(on)
        .join_asof(
            right.drop_nulls([on, *by]).sort(on, maintain_order=True),
            on=on,
            by=by,
            strategy=strategy,
            check_sortedness=False,
        )
        .sort("place of left")
        .drop("place of left", on, *by)
    )
    return left.hstack(found.rename({name: name + "_right" for name in found.columns if name in left.columns}))
