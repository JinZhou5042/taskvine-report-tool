"""Rows of the fact tables for lists, with search, sorting and pages.

The pages, the exported lists and the findings all ask here which rows a time range and a filter leave.

Everything stays in memory, so a page of 300,000 rows costs no more than a small one.
"""

import json
import re

import polars as pl

from .facts.schema import TABLES
from .formatting import LABELS

MOST_ROWS = 1000
MOST_ORDERS = 6  # orders of a list that are kept for each run
FEW = 2000  # different texts in a column of which each is looked at only once in a search
# For each table its number, the columns that a number in the search looks at, and the start and end of the time a row
# covers
LISTS = {
    "tasks": ("task", ("task",), "created", "done"),
    "attempts": ("attempt", ("task",), "dispatched", "end"),
    "waits": (None, ("task",), "start", "end"),
    "workers": ("worker", ("worker",), "first_connected", "last_seen"),
    "sessions": ("session", ("worker",), "connected", "end"),  # the pages never show the number of a connection
    "libraries": ("library", ("library",), "sent", "ended"),
    "files": ("file", ("file",), "first_copy", "last_gone"),
    "replicas": (None, ("file",), "start", "end"),
    "transfers": ("transfer", ("file",), "requested", "ended"),
    "task_files": (None, ("task", "file"), None, None),
    "notices": (None, ("line",), "time", "time"),
}
# Names that a list shows beside the numbers of other tables, as new column -> (column with the number, table, its
# column, meaning)
NAMES = {
    "attempts": {
        "host": ("session", "sessions", "host", "machine"),
        "worker": ("session", "sessions", "worker", "workers.worker"),
    },
    "libraries": {
        "host": ("session", "sessions", "host", "machine"),
        "worker": ("session", "sessions", "worker", "workers.worker"),
    },
    "replicas": {
        "host": ("session", "sessions", "host", "machine"),
        "worker": ("session", "sessions", "worker", "workers.worker"),
        "file_name": ("file", "files", "name", "name of the file"),
    },
    "transfers": {
        "file_name": ("file", "files", "name", "name of the file"),
        "source_host": ("source_session", "sessions", "host", "machine that sends, null for the manager and a url"),
        "dest_host": ("dest_session", "sessions", "host", "machine that receives, null for the manager"),
        "source_worker": (
            "source_session",
            "sessions",
            "worker",
            "workers.worker that sends, null for the manager and a url",
        ),
        "dest_worker": ("dest_session", "sessions", "worker", "workers.worker that receives, null for the manager"),
    },
    "waits": {"category": ("task", "tasks", "category", "category of the task")},
}
# Filters of a transfer, which belongs to the machine that sends and to the one that receives
EITHER = {"transfers": {"host": ("source_host", "dest_host"), "worker": ("source_worker", "dest_worker")}}
# Lengths that a list can show, sort and limit to a range, each made from columns of the log once for the whole table
LENGTHS = {
    "attempts": {
        "took": "from its dispatch to its end, also of failed attempts",
        "until_lost_s": "for a failed attempt, time from the dispatch until the manager knew",
        "until_result_s": "time from the end that the manager heard of to the result",
    },
    "tasks": {
        "longest_s": "longest time that one of its attempts ran at a worker",
        "response_s": "time from the submission to the result",
    },
    "sessions": {"stayed_s": "time from the connection to its end"},
    "workers": {
        "connected_s": "time of all its connections together",
        "failed_attempts": "its failed attempts",
        "ran_s": "time that its attempts with success ran, added up",
        "ran_mean_s": "mean of these times",
        "most_bytes": "largest size of its cache",
        "cached_files": "different files that it had a copy of",
    },
}
# Texts of another table that belong to a row without being shown, as its number -> (table, column)
UNSEEN = {"workers": {"worker": ("sessions", "address")}}
# Columns whose values the pages say in words of style.json, which the search knows too
WORDS = {
    "reason": "attempts_ended",
    "left_reason": "joins_leaves",
    "state": "wait_states",
    "end_reason": "end_reason",
    "result": "result",
}
OTHER_WORDS = {("tasks", "result"): "task_result", ("transfers", "result"): "how"}
# A number as the pages write it, 2593, #2593, 2,593 or 2 593.  One that begins with 0 is a part of a name
NUMBER = r"#?(0|[1-9]\d*|[1-9]\d{0,2}(?:[ ,]\d{3})+)"


def with_names(facts, table, rows, only=None):
    """Rows of a table with the names beside them, all names or only those of some columns.

    A run can have 45 million transfers, and giving all of them their names takes ten seconds.  So this is for the rows
    that are shown, and filters, searches and sorts look at the names in the other table.
    """
    for name, (number, other, column, _) in NAMES.get(table, {}).items():
        if only is None or name in only:
            words = facts[other].select(pl.col(LISTS[other][0]).alias(number), pl.col(column).alias(name))
            rows = rows.join(words, number, "left", maintain_order="left")
    return rows


def schema_of(facts, table):
    """The types of all columns of a list, those with names too."""
    names = {name: facts[other].schema[column] for name, (_, other, column, _) in NAMES.get(table, {}).items()}
    return {**facts[table].schema, **names, **{name: pl.Float64 for name in LENGTHS.get(table, {})}}


def filters_of(facts, table):
    """The types of all columns that a filter can name."""
    known = schema_of(facts, table)
    return {**known, **{name: known[one] for name, (one, _) in EITHER.get(table, {}).items()}}


def about_workers(facts):
    """What the other tables say about each worker."""
    sessions = facts["sessions"].select("session", "worker", stayed=pl.col("end") - pl.col("connected"))
    of = lambda table: facts[table].join(sessions, "session")
    good = pl.col("ran_s").filter(pl.col("result") == "success")
    attempts = (
        of("attempts")
        .group_by("worker")
        .agg(failed_attempts=(pl.col("result") == "failed").sum(), ran_s=good.sum(), ran_mean_s=good.mean())
    )
    size = pl.col("bytes").fill_null(0)
    copies = of("replicas").select("worker", "file", "start", "end", size)
    changes = pl.concat(
        [copies.select("worker", at="start", by="bytes"), copies.select("worker", at="end", by=-pl.col("bytes"))]
    ).drop_nulls("at")
    held = changes.group_by("worker", "at").agg(pl.col("by").sum()).sort("worker", "at")
    most = (
        held.with_columns(held=pl.col("by").cum_sum().over("worker"))
        .group_by("worker")
        .agg(most_bytes=pl.col("held").max())
    )
    return (
        facts["workers"]
        .select("worker")
        .join(
            sessions.group_by("worker").agg(connected_s=pl.col("stayed").sum()), "worker", "left", maintain_order="left"
        )
        .join(attempts, "worker", "left", maintain_order="left")
        .join(most, "worker", "left", maintain_order="left")
        .join(
            copies.group_by("worker").agg(cached_files=pl.col("file").n_unique()),
            "worker",
            "left",
            maintain_order="left",
        )
        .select(
            "connected_s",
            pl.col("failed_attempts").fill_null(0),
            pl.col("ran_s").fill_null(0),
            "ran_mean_s",
            pl.col("most_bytes", "cached_files").fill_null(0),
        )
        .cast(pl.Float64)
    )


def lengths(facts, table):
    """The columns of LENGTHS for all rows of a table."""

    def longest_runs():
        longest = facts["attempts"].group_by("task").agg(pl.col("ran_s").max())
        return facts["tasks"].select("task").join(longest, "task", "left", maintain_order="left")["ran_s"]

    def make():
        if table == "attempts":
            lost = pl.when(pl.col("result") == "failed").then(pl.coalesce("finished", "end") - pl.col("dispatched"))
            return facts[table].select(
                took=pl.col("end") - pl.col("dispatched"),
                until_lost_s=lost,
                until_result_s=pl.col("end") - pl.col("finished"),
            )
        if table == "tasks":
            return facts[table].select(longest_s=longest_runs(), response_s=pl.col("done") - pl.col("created"))
        if table == "sessions":
            return facts[table].select(stayed_s=pl.col("end") - pl.col("connected"))
        if table == "workers":
            return about_workers(facts)
        return pl.DataFrame()

    return cached(facts, "lengths", table, make)


def value_of(facts, table, column):
    """A column of the list for a condition, a length too."""
    return pl.lit(lengths(facts, table)[column]) if column in LENGTHS.get(table, {}) else pl.col(column)


def in_range(facts, table, column, given):
    """The condition that a number is at least from and less than to, as in a bar of a chart.  None is no limit."""
    value = value_of(facts, table, column)
    low, high = given.get("from"), given.get("to")
    return (pl.lit(True) if low is None else value >= low) & (value.is_not_null() if high is None else value < high)


def has_value(facts, table, column, given):
    """The condition that a column of a list has one of the values, where None stands for a value that is missing.

    A range of numbers is {"from": 2, "to": 3} in the place of the list of values.
    """
    if column in EITHER.get(table, {}):
        return pl.any_horizontal(has_value(facts, table, name, given) for name in EITHER[table][column])
    if isinstance(given, dict):
        return in_range(facts, table, column, given)
    known = [v for v in given if v is not None]
    if column not in NAMES.get(table, {}):
        column = value_of(facts, table, column)
        listed = column.is_in(known)
        return listed | column.is_null() if len(known) < len(given) else listed
    number, other, name, _ = NAMES[table][column]
    numbers = lambda condition: facts[other].filter(condition)[LISTS[other][0]].implode()
    listed = pl.col(number).is_in(numbers(pl.col(name).is_in(known))).fill_null(False)
    named = pl.col(number).is_in(numbers(pl.col(name).is_not_null())).fill_null(False)
    return listed | ~named if len(known) < len(given) else listed


def cached(facts, name, key, make):
    """What make gives, kept with the facts.  Two threads that ask at the same time both make it, which does no harm."""
    place = facts.__dict__.setdefault(name, {})
    if key not in place:
        place[key] = make()
    return place[key]


def cached_last(facts, name, key, make):
    """The same for things of which only the last ones are kept."""
    place = facts.__dict__.setdefault(name, {})
    if key not in place:
        found = make()
        while len(place) >= MOST_ORDERS:
            place.pop(list(place)[0], None)
        place[key] = found
        return found
    return place[key]


def sort_ranks(facts, table, column):
    """Numbers that sort like the texts of a column that comes from another table.

    Each text is sorted once there, and not once for each row here.
    """

    def make():
        number, other, name, _ = NAMES[table][column]
        places = facts[other].select(pl.col(LISTS[other][0]).alias(number), rank=pl.col(name).rank("dense"))
        return (
            facts[table]
            .select(number)
            .join(places, number, "left", maintain_order="left")
            .select(pl.col("rank").alias(column))
        )

    return cached(facts, "ranks", (table, column), make)


def prepare_list(facts, table):
    """Makes everything that the first look at a list, the first sort and the first search need."""
    constant_columns(facts, table)
    lengths(facts, table)
    for column, kind in schema_of(facts, table).items():
        if kind == pl.String:
            if column in NAMES.get(table, {}):
                sort_ranks(facts, table, column)
            else:
                few_texts(facts, table, column)


def columns_of(table):
    units = {"time": "s", "s": "s", "line": "line", "lines": "line"}
    out = [
        {"name": name, "type": kind, "unit": units.get(kind, ""), "about": about}
        for name, (kind, about) in TABLES[table][1].items()
    ]
    return (
        out
        + [
            {"name": name, "type": "int" if name.endswith("worker") else "text", "unit": "", "about": about}
            for name, (_, _, _, about) in NAMES.get(table, {}).items()
        ]
        + [
            {
                "name": name,
                "type": "s" if name.endswith("_s") else "int",
                "unit": "s" if name.endswith("_s") else "",
                "about": about,
            }
            for name, about in LENGTHS.get(table, {}).items()
        ]
    )


def few_texts(facts, table, column):
    """The different texts of a column when they are few, and None when there are many."""

    def make():
        every = facts[table][column]
        if every.head(4 * FEW).n_unique() > FEW:
            return None
        found = every.unique()
        return found if len(found) <= FEW else None

    return cached(facts, "texts", (table, column), make)


def rows_of(facts, table, kind, number):
    """The condition for the rows that belong to one task, worker or file, or None when no column leads to it.

    A list of files or transfers has those of the files that the task read and made, and the other way round.
    """
    frame, this = facts[table], pl.col(kind) == number
    ways = [this] if kind in frame.columns else []
    if kind == "worker":
        mine = facts["sessions"].filter(this)["session"].implode()
        places = ("session", "source_session", "dest_session")
        ways += [pl.col(c).is_in(mine) for c in places if c in frame.columns and not ways]
        if table == "tasks":
            ways.append(pl.col("task").is_in(facts["attempts"].filter(pl.col("session").is_in(mine))["task"].implode()))
    other = {"task": "file", "file": "task"}.get(kind)
    if other in frame.columns and table != "task_files":
        ways.append(pl.col(other).is_in(facts["task_files"].filter(this)[other].unique().implode()))
    return pl.any_horizontal(c.fill_null(False) for c in ways) if ways else None


def called(table, column):
    """The words of the pages for the values of a column."""
    words = LABELS[OTHER_WORDS.get((table, column)) or WORDS[column]] if column in WORDS else {}
    found = pl.col(column).replace({value: word for value, (word, *_) in words.items()})
    return found.fill_null(words["null"][0]) if "null" in words else found


def with_words(facts, table, words):
    """The condition that one text of a row has all of these words, in any case."""

    def has(column):
        # The first way is faster but knows only the letters of ASCII
        each = [
            column.str.contains_any([word], ascii_case_insensitive=True)
            if word.isascii()
            else column.str.contains(f"(?i){re.escape(word)}")
            for word in words
        ]
        return pl.all_horizontal(each).fill_null(False)

    holds, looked = [], {}
    for column, kind in schema_of(facts, table).items():
        if kind != pl.String:
            continue
        if column in NAMES.get(table, {}):
            # A name of another table is looked at once there, and the rows with its number have it
            number, other, name, _ = NAMES[table][column]
            if (other, name) not in looked:
                looked[other, name] = facts[other].filter(has(pl.col(name)))[LISTS[other][0]]
            if len(looked[other, name]):
                holds.append(pl.col(number).is_in(looked[other, name].implode()))
        elif (few := few_texts(facts, table, column)) is None:
            holds.append(has(pl.col(column)))
        elif len(
            few := few.filter(few.to_frame().select(has(pl.col(column)) | has(called(table, column))).to_series())
        ):
            holds.append(pl.col(column).is_in(few.drop_nulls().implode()))
            if few.null_count():
                holds.append(pl.col(column).is_null())
    for number, (other, name) in UNSEEN.get(table, {}).items():
        holds.append(pl.col(number).is_in(facts[other].filter(has(pl.col(name)))[number].unique().implode()))
    return pl.any_horizontal(c.fill_null(False) for c in holds) if holds else pl.lit(False)


def plain_number(text):
    """The number that a text is, or None."""
    found = re.fullmatch(NUMBER, text)
    number = int(re.sub(r"\D", "", text)) if found else None
    return number if found and number < 2**63 else None


def searched(facts, table, text):
    """Pairs of what the search means and the condition for its rows, of which the first one that finds rows counts.

    A number finds the row with this number, and "task 2593" the rows of this task.  Everything else is looked for in
    the words of a row, at first as it is and then in parts, so that gpu-a40-06 finds gpu-a40-006.  A text in quotation
    marks is never a number.
    """
    text = text.strip()
    if quoted := re.fullmatch(r'"(.+)"', text):
        yield {"by": "text", "text": quoted[1]}, with_words(facts, table, [quoted[1]])
    elif (number := plain_number(text)) is not None:
        kinds = LISTS[table][1]
        meant = {"by": "number", "kind": kinds[0], "number": number}
        yield meant, pl.any_horizontal(pl.col(c) == number for c in kinds)
        text = digits_of(text)
    elif named := re.fullmatch(rf"(task|worker|file)\s*(?:no\.?|number)?\s*({NUMBER})", text, re.I):
        kind, number = named[1].lower(), plain_number(named[2])
        rows = rows_of(facts, table, kind, number) if number is not None else None
        if rows is not None:
            yield {"by": "number", "kind": kind, "number": number}, rows
    yield {"by": "text", "text": text}, with_words(facts, table, [text])
    parts = re.findall(r"[^\s*_.,:/-]+", text)
    if parts and parts != [text]:
        yield {"by": "parts", "text": text}, with_words(facts, table, parts)


def digits_of(text):
    """The digits of a number that was typed, as they would stand in a name."""
    return re.sub(r"\D", "", text)


def chosen(facts, table, window, where, search, ended=False):
    """The numbers of the rows that a filter and a search leave, or None for all of them."""
    return found_rows(facts, table, window, where, search, ended)[0]


def found_rows(facts, table, window, where, search, ended):
    """The same with what the search was taken for, which is None when it found nothing.

    A window leaves what touches it, or with ended what ended in it.  Only the columns that are looked at are touched.
    """
    if table not in LISTS:
        raise KeyError(table)
    frame, known = facts[table], filters_of(facts, table)
    _, _, begin, end = LISTS[table]
    keep = []
    if window and begin:
        a, b = window
        # The same edges as in the metrics, so that a list has as many rows as a chart has counted
        up_to = lambda name: pl.col(name) <= b if b >= facts["run"]["duration_s"][0] else pl.col(name) < b
        keep.append(
            (pl.col(end) >= a) & up_to(end)
            if ended or begin == end
            else up_to(begin) & (pl.col(end).is_null() | (pl.col(end) > a) | (pl.col(begin) >= a))
        )
    elif ended and end:
        keep.append(pl.col(end).is_not_null())
    for column, given in (where or {}).items():
        if column not in known:
            raise ValueError(f"{table} has no column {column}")
        keep.append(has_value(facts, table, column, given))
    if not keep and not search.strip():
        return None, None

    def make():
        ways = searched(facts, table, search) if search.strip() else [(None, pl.lit(True))]
        for meant, words in ways:
            rows = frame.lazy().with_row_index("row").filter(*keep, words).select("row").collect()["row"]
            if len(rows):
                return rows, meant
        return rows, None

    return cached_last(
        facts, "chosen", (table, window, ended, json.dumps(where or {}, sort_keys=True), search.strip()), make
    )  # the list and the values beside it ask for the same rows


def values(facts, table, column, window=None, where=None, search="", most=200, ended=False):
    """The values of a column in the chosen rows, the most common ones first, with the number of rows of each."""
    if column not in schema_of(facts, table):
        raise ValueError(f"{table} has no column {column}")
    rows = chosen(facts, table, window, {name: v for name, v in (where or {}).items() if name != column}, search, ended)
    number = NAMES[table][column][0] if column in NAMES.get(table, {}) else column
    found = facts[table].select(value_of(facts, table, number).alias(number))
    counted = (found if rows is None else found[rows]).group_by(number).len()
    found = (
        with_names(facts, table, counted, [column])
        .group_by(column)
        .agg(pl.col("len").sum())
        .sort("len", column, descending=[True, False], nulls_last=True)
    )
    return {
        "table": table,
        "column": column,
        "total": len(found),
        "values": found[column].head(most).to_list(),
        "rows": found["len"].head(most).to_list(),
    }


def constant_columns(facts, table):
    """Columns that have one value in all rows of the run, with that value.

    They tell nothing about a row, so a list can leave them out.
    """

    def make():
        # Most columns differ in the first rows already, so only the others are looked at as a whole
        every, one = facts[table], lambda column: column.eq_missing(column[0]).all()
        if len(every) < 2:
            return {}
        some = with_names(facts, table, pl.concat([every.head(10_000), every.tail(1)]))
        alike = [c for c, kind in some.schema.items() if kind != pl.List and one(some[c])]
        names = [c for c in alike if c in NAMES.get(table, {})]
        every = with_names(facts, table, every.select({NAMES[table][c][0] if c in names else c for c in alike}), names)
        return {c: every[c][0] for c in alike if one(every[c])}

    return cached(facts, "same", table, make)


def ordered(facts, table, window, where, search, sort, ended=False):
    """The numbers of the chosen rows in the order of the list, or None for all rows as they are.

    The last ones are kept, so the next page costs nothing.
    """
    by = sort.lstrip("-")

    def make():
        rows = chosen(facts, table, window, where, search, ended)
        if not by:
            return rows
        if by in LENGTHS.get(table, {}):
            column = lengths(facts, table).select(by)
        else:
            column = sort_ranks(facts, table, by) if by in NAMES.get(table, {}) else facts[table].select(by)
        column = (column if rows is None else column[rows]).with_columns(
            row=pl.int_range(pl.len(), dtype=pl.UInt32) if rows is None else rows
        )
        return column.sort(by, descending=sort.startswith("-"), nulls_last=True, maintain_order=True)[
            "row"
        ]  # the same values stay in the order of the table

    return cached_last(
        facts, "orders", (table, window, ended, json.dumps(where or {}, sort_keys=True), search.strip(), sort), make
    )


def recovery_rows(facts, table, rows):
    """How many of the rows are about recovery tasks, or None for a list that does not tell the two apart."""
    if table not in ("tasks", "attempts", "waits"):
        return None
    kind = facts[table]["kind"] if rows is None else facts[table]["kind"][rows]
    return int((kind == "recovery").sum())


def told_of_search(facts, table, window, where, search, ended):
    """What the search was taken for, and for a number how many rows have its digits in a text."""
    rows, meant = found_rows(facts, table, window, where, search, ended)
    if not meant or meant["by"] != "number" or plain_number(search.strip()) is None:
        return meant
    digits = f'"{digits_of(search)}"'
    return {**meant, "in_text": len(chosen(facts, table, window, where, digits, ended)), "text": digits}


def whole(facts, table, window=None, where=None):
    """All rows that a time range and a filter leave, with every column of the list."""
    rows = chosen(facts, table, window, where, "")
    shown = lambda every: every if rows is None else every[rows]
    return shown_columns(facts, table, shown)


def shown_columns(facts, table, shown):
    """The rows that shown picks from a table, with the names and lengths beside them."""
    frame = with_names(facts, table, shown(facts[table]))
    return frame.hstack(shown(lengths(facts, table))) if table in LENGTHS else frame


def page(facts, table, window=None, where=None, search="", sort="", start=0, size=50, ended=False):
    """Some rows of a table, as plain values, and how many there are."""
    if table not in LISTS:
        raise KeyError(table)
    frame, by = facts[table], sort.lstrip("-")
    if by and by not in schema_of(facts, table):
        raise ValueError(f"{table} has no column {by}")
    rows, total = ordered(facts, table, window, where, search, sort, ended), len(frame)
    size, start = max(1, min(size, MOST_ROWS)), max(0, start)
    shown = lambda every: every[start : start + size] if rows is None else every[rows[start : start + size]]
    frame = shown_columns(facts, table, shown)
    return {
        "table": table,
        "columns": columns_of(table),
        "number": LISTS[table][0],
        "total": total,
        "same": constant_columns(facts, table),
        "matched": total if rows is None else len(rows),
        "recovery": recovery_rows(facts, table, rows),
        "search": told_of_search(facts, table, window, where, search, ended) if search.strip() else None,
        "start": start,
        "rows": len(frame),
        "sort": sort,
        "data": {c: frame[c].to_list() for c in frame.columns},
    }
