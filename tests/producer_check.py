"""Compares the fact tables of a real run with what the program did and with the transactions log.

The transactions log is only the answer key here.  The product never opens it.
"""

import json
from collections import Counter, defaultdict
from pathlib import Path

import polars as pl

from taskvine_report.facts import read_facts

# Name of a result in the transactions log for each reason of a task
NAMES = {
    "input missing": "INPUT_MISSING",
    "output missing": "OUTPUT_MISSING",
    "stdout missing": "STDOUT_MISSING",
    "signal": "SIGNAL",
    "resource limit": "RESOURCE_EXHAUSTION",
    "end time": "MAX_END_TIME",
    "unknown": "UNKNOWN",
    "forsaken": "FORSAKEN",
    "retries used up": "MAX_RETRIES",
    "wall time": "MAX_WALL_TIME",
    "monitor error": "RMONITOR_ERROR",
    "output transfer": "TRANSFER_MISSING",
    "fixed location": "FIXED_LOCATION_MISSING",
    "library exit": "LIBRARY_EXIT",
    "sandbox full": "SANDBOX_EXHAUSTION",
    "library missing": "MISSING_LIBRARY",
}


def read_transactions(path):
    """What each manager wrote, one dict for each."""
    runs = []
    for line in open(path, errors="replace"):
        if line.startswith("#"):
            continue
        time, _, what, *rest = line.split()
        if what == "MANAGER" and rest[1] == "START":
            runs.append(
                {
                    "start": int(time),
                    "sent": defaultdict(list),
                    "done": {},
                    "retrieved": [],
                    "ready": Counter(),
                    "connected": [],
                    "gone": 0,
                    "libraries": set(),
                    "started": set(),
                    "updates": 0,
                }
            )
        run = runs[-1]
        if what == "TASK":
            task, state = int(rest[0]), rest[1]
            if state == "RUNNING":
                given = json.loads(line[line.index("{") :])
                run["sent"][task].append((rest[2], given.get("cores", [None])[0], int(time)))
            elif state == "READY":
                run["ready"][task] += 1
            elif state == "RETRIEVED":
                run["retrieved"].append((task, rest[2]))
            elif state == "DONE":
                run["done"][task] = (rest[2], int(rest[3]) if len(rest) > 3 and rest[3].lstrip("-").isdigit() else None)
        elif what == "WORKER":
            if rest[1] == "CONNECTION":
                run["connected"].append(rest[0])
            elif rest[1] == "DISCONNECTION":
                run["gone"] += 1
            elif rest[1] == "CACHE_UPDATE":
                run["updates"] += 1
        elif what == "LIBRARY":
            run["libraries"].add(int(rest[0]))
            if rest[1] == "STARTED":
                run["started"].add(int(rest[0]))
    return runs


def compare(facts, wrote, expected):
    """Differences between the fact tables of one run and its transactions."""
    problems = []

    def same(name, got, want):
        if got != want:
            problems.append(f"{name} is {str(got)[:150]} and should be {str(want)[:150]}")

    tasks, attempts, sessions = facts["tasks"], facts["attempts"], facts["sessions"]
    libraries = facts["libraries"]
    same("libraries", set(libraries["library"]), {t for t in wrote["libraries"] if t in wrote["sent"]})
    same("started libraries", set(libraries.filter(pl.col("started").is_not_null())["library"]), wrote["started"])
    same("tasks", set(tasks["task"]), set(wrote["ready"]) | {t for t in wrote["done"] if t not in wrote["libraries"]})
    same("sessions", len(sessions), len(wrote["connected"]))
    same("leaves", sessions["left"].is_not_null().sum(), wrote["gone"])
    same(
        "attempts",
        dict(attempts.group_by("task").len().iter_rows()),
        {t: len(x) for t, x in wrote["sent"].items() if t not in wrote["libraries"]},
    )

    names = dict(facts["workers"].select("worker", "name").iter_rows())
    place = {s: names[w] for s, w in sessions.select("session", "worker").iter_rows()}
    where = defaultdict(list)
    late = 0.0
    for task, session, sent, cores in (
        attempts.sort("dispatched_line").select("task", "session", "dispatched", "cores").iter_rows()
    ):
        n = len(where[task])
        where[task].append(place[session] or wrote["sent"][task][n][0])
        given = wrote["sent"][task][n]
        late = max(late, abs(sent - (given[2] - wrote["start"]) / 1e6))
        if given[1] and abs(given[1] - cores) > 1e-6:
            problems.append(f"task {task} got {cores} cores and should have {given[1]}")
    same(
        "workers of attempts",
        dict(where),
        {t: [x[0] for x in v] for t, v in wrote["sent"].items() if t not in wrote["libraries"]},
    )
    if late > 0.1:
        problems.append(f"a dispatch is {late:.3f} s off")

    def word(result, reason, code):
        if result == "cancelled":
            return "CANCELLED"
        return "SUCCESS" if result == "success" or reason == "exit code" else NAMES.get(reason, result)

    got = {
        t: word(result, reason, code)
        for t, result, reason, code in tasks.filter(pl.col("done").is_not_null())
        .select("task", "result", "reason", "exit_code")
        .iter_rows()
    }
    want = {t: name for t, name in wrote["retrieved"] if t not in wrote["libraries"]}
    same("results", {t: x for t, x in got.items() if want.get(t) != x}, {})
    same("ended tasks", set(got), set(want))
    codes = dict(tasks.select("task", "exit_code").iter_rows())
    for task, (name, code) in wrote["done"].items():
        if task not in wrote["libraries"] and name == "SUCCESS" and code is not None:
            same(f"exit code of task {task}", codes[task], code)

    # What the program says about itself
    mine = tasks.filter(pl.col("kind") == "workflow")
    lost = len(attempts.filter(pl.col("reason") == "worker lost"))
    least = {
        "recovery_min": len(tasks) - len(mine),
        "worker_loss_attempts_min": lost,
        "libraries_min": len(wrote["started"]),
        "graph_tasks_min": len(mine),
        "checkpoints_min": len(facts["transfers"].filter(pl.col("purpose") == "checkpoint")),
        "manager_put_bytes_min": facts["transfers"].filter(pl.col("route") == "manager to worker")["bytes"].sum(),
        "manager_vault_transfers_min": len(facts["transfers"].filter(pl.col("route") == "manager to worker")),
    }
    for name, value in least.items():
        if value < expected.get(name, 0):
            problems.append(f"{name} wants {expected[name]}, found {value}")
    if "tasks" in expected and not expected.get("manager_killed"):
        same("tasks of the program", len(mine), expected["tasks"])
    if "outcomes" in expected and not expected.get("manager_killed"):
        same("results of the program", dict(Counter(got[t] for t in mine["task"] if t in got)), expected["outcomes"])
    if "workers" in expected:
        same("workers of the program", len(facts["workers"]), expected["workers"])
    if "function_calls" in expected:
        same("function calls", tasks["library"].is_not_null().sum(), expected["function_calls"])
    if "peer_transfers" in expected:
        same(
            "peer transfers",
            len(facts["transfers"].filter(pl.col("route") == "worker to worker")) > 0,
            expected["peer_transfers"],
        )
    for task, code in expected.get("exit_codes", {}).items():
        same(f"exit code of task {task}", codes[int(task)], code)
    for task, cores in expected.get("cores", {}).items():
        same(f"cores of task {task}", set(attempts.filter(pl.col("task") == int(task))["cores"]), {cores})
    for name, direction in (("inputs_min", "input"), ("outputs_min", "output")):
        for task, count in expected.get(name, {}).items():
            found = len(facts["task_files"].filter((pl.col("task") == int(task)) & (pl.col("direction") == direction)))
            if found < count:
                problems.append(f"task {task} has {found} {direction} files, wants {count}")
    same("end of the log", facts["run"]["complete"][0], not expected.get("manager_killed", False))
    return problems


def check_run(run_dir, expected):
    logs = Path(run_dir) / "vine-logs"
    runs, wrote = read_facts(logs), read_transactions(logs / "transactions")
    if len(runs) != expected.get("managers", 1):
        return [f"found {len(runs)} runs, the program had {expected.get('managers', 1)}"]
    problems = []
    for facts in runs:
        problems += [f"check {name}: {found}" for name, ok, found, _ in facts["checks"].iter_rows() if not ok]
    # Managers in one process add to the same debug log, but each starts the transactions anew
    for mine in wrote:
        facts = min(runs, key=lambda facts: abs(facts["run"]["start_epoch"][0] - mine["start"] / 1e6))
        problems += compare(facts, mine, expected if len(runs) == 1 else {})
    return problems
