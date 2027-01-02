"""Which tasks need the files of which others, for each task and for the groups that they form."""

import numpy as np
import polars as pl

from ..arrays import distinct, find, numbers, place_of
from .core import AS_IT_IS, SUMMARY, metric, summary
from .tasks import BARS, IN_ORDER, bars_of, in_order

MOST_GROUPS = 50  # in the list, the largest first


def links(result, facts):
    """The workflow tasks, and each pair of a task and another one whose file it reads, as places among the tasks."""

    def make():
        tasks = facts["tasks"].filter(pl.col("kind") == "workflow").sort("created", "task", maintain_order=True)
        place, files = place_of(tasks["task"].to_numpy()), facts["files"]
        inputs = facts["task_files"].filter(pl.col("direction") == "input").select("file", "task")
        maker = np.append(find(place, numbers(files["producer"])), -1)
        row = find(place_of(files["file"].to_numpy()), inputs["file"].to_numpy())
        reader = find(place, inputs["task"].to_numpy())
        good = (reader >= 0) & (maker[row] >= 0) & (maker[row] != reader)
        every = max(len(files), 1)
        reads = distinct(reader[good].astype(np.int64) * every + row[good])  # each file of each reader once
        reader, row = reads // every, reads % every
        return tasks, maker[row], reader, row

    return result.once("links", make)


def groups_of(size, one, other):
    """The number of its group for each of so many things, where each pair of one and other is in the same group."""
    group = np.arange(size)
    while True:
        lowest = np.minimum(group[one], group[other])
        after = group.copy()
        np.minimum.at(after, group[one], lowest)
        np.minimum.at(after, group[other], lowest)
        while (after[after] != after).any():
            after = after[after]
        if (after == group).all():
            return group
        group = after


def grouped(result, facts):
    """The group of each task, where the largest one has the number 1."""

    def make():
        tasks, maker, reader, _ = links(result, facts)
        rows = tasks.with_row_index("place").with_columns(first=pl.Series(groups_of(len(tasks), maker, reader)))
        sizes = rows.group_by("first").agg(tasks=pl.len()).sort("tasks", "first", descending=[True, False])
        return rows.join(sizes.select("first", group=pl.int_range(1, pl.len() + 1)), "first", maintain_order="left")[
            "group"
        ].to_numpy()

    return result.once("groups of tasks", make)


DIRECTIONS = {
    "before": "other tasks that made a file which the task reads",
    "after": "other tasks that read a file which the task made",
}


@metric(
    "How many other tasks does each task depend on, how many depend on it, and which ones hang together?",
    (
        "Workflow tasks of the whole run, where each other task counts once however many files it gives.  Two tasks "
        "are in one group when files lead from one to the other, over as many tasks as it takes.  The time range has "
        "no effect."
    ),
    ("tasks", "files", "task_files"),
    {
        "summary": {"direction": ("", ", ".join(f"{k} for the {v}" for k, v in DIRECTIONS.items())), **SUMMARY},
        "bars": {"direction": ("", "as in summary"), **BARS},
        "order": {"direction": ("", "as in summary"), **IN_ORDER},
        "sizes": {"tasks": ("tasks", "in a group"), "groups": ("groups", "of this size")},
        "groups": {
            "group": ("", "number, 1 for the largest"),
            "tasks": ("tasks", "in it"),
            "files": ("files", "that one of its tasks made and another one reads"),
            "succeeded": ("tasks", "with success"),
            "failed_attempts": ("attempts", "without success"),
            "created": ("s", "first submission"),
            "done": ("s", "last end of a task, null when none ended"),
            "task": ("id", "its task that was submitted first"),
        },
        "whole": {
            "groups": ("groups", "all of them"),
            "alone": ("tasks", "that share no file with another task"),
        },
    },
    params={"most": (8000, "rows at most in order for each direction")},
    first=AS_IT_IS,
)
def task_links(result, facts, a, b, most):
    tasks, maker, reader, file = links(result, facts)
    size = max(len(tasks), 1)
    pairs = distinct(maker.astype(np.int64) * size + reader)
    counts = {
        "before": np.bincount(pairs % size, minlength=len(tasks)),
        "after": np.bincount(pairs // size, minlength=len(tasks)),
    }
    named = lambda frame, name, column="direction": frame.with_columns(pl.lit(name).alias(column))
    rows = {
        name: tasks.select(number="task", value=pl.Series(n, dtype=pl.Float64)).with_columns(
            pl.lit(None, pl.Int64).alias("try"), series=pl.lit(name)
        )
        for name, n in counts.items()
    }
    result.tables["summary"] = pl.concat(named(r.select(summary("value")), name) for name, r in rows.items())
    result.tables["bars"] = pl.concat(named(bars_of(np.sort(n), counted=True), name) for name, n in counts.items())
    result.tables["order"] = pl.concat(in_order(r, most) for r in rows.values()).rename({"series": "direction"})
    group = pl.Series(grouped(result, facts), dtype=pl.Int64)
    good = pl.col("result") == "success"
    every = (
        tasks.with_columns(group=group)
        .group_by("group")
        .agg(
            tasks=pl.len().cast(pl.Int64),
            succeeded=good.sum().cast(pl.Int64),
            failed_attempts=pl.col("failed_attempts").sum(),
            created=pl.col("created").min(),
            done=pl.col("done").max(),
            task=pl.col("task").first(),
        )
        .sort("group")
    )
    used = distinct(file)
    if len(used):
        made_in = pl.DataFrame({"group": group.gather(maker[place_of(file)[used]])})
        every = every.join(made_in.group_by("group").agg(files=pl.len().cast(pl.Int64)), "group", "left")
    else:
        every = every.with_columns(files=pl.lit(None, pl.Int64))
    every = every.with_columns(pl.col("files").fill_null(0)).sort("group")
    result.tables["sizes"] = every.group_by("tasks").agg(groups=pl.len().cast(pl.Int64)).sort("tasks")
    result.tables["groups"] = every.head(MOST_GROUPS)
    result.tables["whole"] = every.select(
        groups=pl.len().cast(pl.Int64), alone=(pl.col("tasks") == 1).sum().cast(pl.Int64)
    )
    result.counted = result.total = len(tasks)


@metric(
    "Which tasks give files to which, around one task?",
    (
        "A task and those that are the fewest steps away from it in its group, in the whole run.  The time range has "
        "no effect."
    ),
    ("tasks", "files", "task_files", "attempts"),
    {
        "nodes": {
            "task": ("id", "tasks.task"),
            "category": ("", "category, null for a task that was never sent"),
            "result": ("", "success, failed, cancelled, or null for a task without an end"),
            "failed_attempts": ("attempts", "without success"),
            "recoveries": ("tasks", "recovery tasks that made its files again"),
            "ran_s": ("s", "how long its attempt with success ran, null when there is none"),
            "steps": ("", "from the task in the middle"),
        },
        "edges": {
            "source": ("id", "task that made the files"),
            "target": ("id", "task that reads them"),
            "files": ("files", "different files"),
            "bytes": ("bytes", "their size"),
            "name": ("", "name of the first of them"),
            "waited_s": (
                "s",
                "from the first copy of the last of them to the dispatch of the first attempt that read them, "
                "null when one of the two is not known",
            ),
        },
        "whole": {
            "task": ("id", "the task in the middle, null when the workflow has no such task"),
            "group": ("", "its group as in task_links"),
            "tasks": ("tasks", "in the group"),
        },
    },
    params={
        "task": (None, "the task in the middle, and the first one of the largest group when none is given"),
        "most": (16, "tasks at most"),
    },
    first=AS_IT_IS,
)
def task_graph(result, facts, a, b, task, most):
    tasks, maker, reader, file = links(result, facts)
    group = grouped(result, facts)
    wanted = group == 1 if task is None else (tasks["task"] == int(task)).to_numpy()
    middle = int(np.argmax(wanted)) if wanted.any() else None
    steps = {} if middle is None else {middle: 0}
    now = list(steps)
    while now and len(steps) < most:
        near = [distinct(to[np.isin(of, now)]).tolist() for of, to in ((reader, maker), (maker, reader))]
        # Those before and those after take turns, so that many of one kind do not hide the others
        turns = [side[n] for n in range(max(map(len, near))) for side in near if n < len(side)]
        now = [n for n in dict.fromkeys(turns) if n not in steps][: most - len(steps)]
        steps.update(dict.fromkeys(now, max(steps.values()) + 1))
    chosen = np.array(sorted(steps), dtype=np.int64)
    mine = tasks["task"].gather(chosen)
    ran = (
        facts["attempts"]
        .filter((pl.col("result") == "success") & pl.col("task").is_in(mine.implode()))
        .group_by("task")
        .agg(pl.col("ran_s").last())
    )
    again = (
        facts["tasks"]
        .filter(pl.col("kind") == "recovery")
        .join(facts["files"].select(recovers="file", task="producer"), "recovers", suffix="_of")
        .group_by(task="task_of")
        .agg(recoveries=pl.len().cast(pl.Int64))
    )
    result.tables["nodes"] = (
        tasks[chosen]
        .select("task", "category", "result", "failed_attempts")
        .with_columns(steps=pl.Series([steps[n] for n in chosen.tolist()], dtype=pl.Int64))
        .join(ran, "task", "left", maintain_order="left")
        .join(again, "task", "left", maintain_order="left")
        .with_columns(pl.col("recoveries").fill_null(0))
    )
    inside = np.isin(maker, chosen) & np.isin(reader, chosen)
    number, files = tasks["task"], facts["files"]
    result.tables["edges"] = (
        pl.DataFrame(
            {
                "source": number.gather(maker[inside]),
                "target": number.gather(reader[inside]),
                "sent": tasks["first_dispatched"].gather(reader[inside]),
                **{c: files[c].gather(file[inside]) for c in ("file", "name", "bytes", "first_copy")},
            }
        )
        .sort("source", "target", "file")
        .group_by("source", "target", maintain_order=True)
        .agg(
            files=pl.len().cast(pl.Int64),
            bytes=pl.col("bytes").sum(),
            name=pl.col("name").first(),
            waited_s=pl.col("sent").first() - pl.col("first_copy").max(),
        )
    )
    its_group = None if middle is None else int(group[middle])
    size = 0 if middle is None else int((group == its_group).sum())
    result.tables["whole"] = pl.DataFrame(
        {"task": [None if middle is None else number[middle]], "group": [its_group], "tasks": [size]},
        schema={"task": pl.Int64, "group": pl.Int64, "tasks": pl.Int64},
    )
    result.counted, result.total = len(chosen), size
    if size > len(chosen):
        result.left_out.append([size - len(chosen), "tasks of the same group that are further away"])
