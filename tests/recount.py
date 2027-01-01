"""Counts the main numbers of a run straight from its raw debug log.

This file shares no code with the package on purpose.  It is the second opinion that the product is checked against.
    python tests/recount.py RUN/vine-logs/debug
"""

import collections
import datetime
import json
import re
import sys

ADDRESS = re.compile(r"\((\S+:\d+)\)")
STATE = re.compile(r"Task (\d+) state change: (\w+) \(\d\) to (\w+)")
REMOVED = re.compile(r"vine: worker \S+ \(\S+\) removed")
CROSS = re.compile(r"workerip://([\d.]+):\d+/")


def recount(path):
    days = {}

    def stamp(text):
        minute = text[:16]
        if minute not in days:
            days[minute] = (
                datetime.datetime.strptime(minute, "%Y/%m/%d %H:%M").replace(tzinfo=datetime.timezone.utc).timestamp()
            )
        return days[minute] + float(text[17:22])

    libraries, recovery = set(), set()
    attempts, failed, reasons = collections.Counter(), collections.Counter(), collections.Counter()
    last_state, result, tries = {}, {}, collections.Counter()
    leaves, why = collections.Counter(), {}
    sessions, session_of, worked, cores = 0, {}, set(), collections.Counter()
    asked, slots, waiting_since, running_since, place = {}, {}, {}, {}, {}
    library_core, use = {}, collections.Counter()
    load, changed, twice, gone_at = collections.Counter(), {}, 0.0, {}
    total_core, up, block, sending = 0.0, {}, None, None
    transfers, transfer_end, invalid = {}, {}, None
    libraries_sent, libraries_started = 0, set()
    start = first_worker = None
    ready = held = capacity = 0
    idle = fillable = 0.0
    before = None

    for line in open(path, errors="replace"):
        if line[4:5] != "/" or line[10:11] != " ":
            continue
        if start is None and "vine: manager start" not in line:
            continue
        process = line.split("[", 1)[1].split("]", 1)[0]
        if start is None:
            start = before = stamp(line)
            manager = process
        if process != manager:
            continue
        now = stamp(line)
        change = STATE.search(line)
        size = "vine: cores " in line and block
        gone = REMOVED.search(line)
        if change or size or gone:
            free = max(0.0, capacity - held)
            idle += free * (now - before)
            fillable += min(free, ready) * (now - before)
            before = now
        if change:
            task, old, new = int(change[1]), change[2], change[3]
            last_state[task] = new
            if old == "INITIAL" and new == "RUNNING":
                libraries.add(task)
                libraries_sent += 1
            if task in libraries:
                continue
            kind = "recovery" if task in recovery else "workflow"
            if new == "READY":
                ready += 1
            if old == "READY":
                ready -= 1
            if new == "RUNNING":
                attempts[kind] += 1
                tries[task] += 1
                running_since[task] = now
                worked.add(place[task])
                held += 1
                where, width = place[task][0], asked.get(task) or library_core.get(place[task][0], 0)
                twice += max(0, load[where] - cores[where]) * (now - changed.get(where, now))
                load[where] += width
                changed[where] = now
            elif new == "WAITING_RETRIEVAL":
                waiting_since[task] = now
            elif task in running_since:
                held -= 1
                width = asked.get(task) or library_core.get(place[task][0], 0)
                finished = waiting_since.pop(task, now)
                if result.get(task) == 40 and new != "RETRIEVED":  # the worker gave it back, and there is no result
                    finished = now
                where = place[task][0]
                if session_of[where] == place[task][1] and where in up:
                    twice += max(0, load[where] - cores[where]) * (now - changed.get(where, now))
                    load[where] -= width
                    changed[where] = now
                good = new == "RETRIEVED"
                last = gone_at.get(place[task], now)  # a core is gone when its worker is
                use["useful" if good else "lost"] += width * (min(finished, last) - running_since.pop(task))
                use["waiting"] += width * max(0, min(now, last) - finished)
                if not good:
                    failed[kind] += 1
                    if kind == "workflow":
                        reasons[
                            "worker lost"
                            if old == "RUNNING"
                            else {40: "forsaken", 0: "output not fetched"}.get(result.get(task), "other")
                        ] += 1
        elif "vine: tx to " in line:
            address = ADDRESS.search(line)[1]
            words = line.split("): ", 1)[1].split()
            if not words:
                continue
            if words[0] == "task" and len(words) == 2:
                sending = int(words[1])
                place[sending] = (address, session_of[address])
            elif words[0] == "function_slots" and sending is not None:
                slots[sending] = max(1, int(words[1]))
            elif words[0] == "cores" and sending is not None:
                asked[sending] = float(words[1])
                if sending in slots:
                    library_core[address] = asked[sending] / slots[sending]
            elif words[0] in ("puturl", "puturl_now"):
                source = CROSS.match(words[1])
                transfers[words[-1]] = (words[0], int(words[4]), source and (source[1] != address.split(":")[0]))
        elif "vine: rx from " in line:
            address = ADDRESS.search(line)[1]
            words = line.split("): ", 1)[1].split()
            if words[:1] == ["complete"]:
                result[int(words[-1])] = int(words[1])
            elif words[:1] == ["resources"]:
                block = address
            elif words[:1] == ["cache-update"]:
                transfer_end[words[-1]] = "ok"
            elif words[:1] == ["cache-invalid"] and len(words) == 4:
                invalid = words[-1]
                transfer_end[invalid] = "failed"
            elif words[:1] == ["taskvine"]:
                sessions += 1
                session_of[address] = sessions
            elif words[:2] == ["info", "library-update"] and words[3] == "2":
                libraries_started.add(int(words[2]))
        elif size:
            count = int(line.split()[-1])
            if block not in up:
                up[block] = now
                first_worker = first_worker or now
            capacity += count - cores[block]
            cores[block] = count
            block = None
        elif " invalidated " in line and "Connection refused" in line and invalid:
            transfer_end[invalid] = "refused"
        elif "Accepting disconnect request from worker" in line:
            why.setdefault(ADDRESS.search(line)[1], "idle exit")
        elif "Failed to read from worker" in line:
            why.setdefault(ADDRESS.search(line)[1], "lost")
        elif ": Releasing worker" in line:
            why[line.split(" repeated ")[1].split()[0]] = "kicked"
        elif "Submitted recovery task" in line:
            recovery.add(int(line.split("Submitted recovery task")[1].split()[0]))
        elif gone:
            address = ADDRESS.search(line)[1]
            twice += max(0, load[address] - cores[address]) * (now - changed.get(address, now))
            load.pop(address, None)
            gone_at[address, session_of.get(address)] = now
            if address in up:
                total_core += (now - up.pop(address)) * cores[address]
                leaves[why.pop(address, "released")] += 1
                capacity -= cores.pop(address)
    for address, since in up.items():
        total_core += (now - since) * cores[address]
    idle += max(0.0, capacity - held) * (now - before)
    fillable += min(max(0.0, capacity - held), ready) * (now - before)

    workflow = set(last_state) - libraries - recovery
    peer = {k: v for k, v in transfers.items() if v[2] is not None}
    done = [k for k in peer if transfer_end.get(k) == "ok"]
    size_of = lambda keys: round(sum(transfers[k][1] for k in keys) / 2**30, 1)
    share = lambda x: round(100 * x / total_core, 1) if total_core else 0.0
    return {
        "tasks": len(workflow),
        "tasks done": sum(last_state[t] == "DONE" for t in workflow),
        "attempts": attempts["workflow"],
        "attempts failed": failed["workflow"],
        "failure reasons": dict(reasons),
        "recovery tasks": len(recovery & set(last_state)),
        "recovery done": sum(last_state[t] == "DONE" for t in recovery if t in last_state),
        "recovery attempts": attempts["recovery"],
        "recovery failed": failed["recovery"],
        "leaves": dict(leaves),
        "still connected": len(up),
        "sessions": sessions,
        "sessions without a task": sessions - len({s for _, s in worked}),
        "core seconds": round(total_core),
        "core share": {
            "useful": share(use["useful"]),
            "lost": share(use["lost"]),
            "waiting for retrieval": share(use["waiting"]),
            "idle": share(total_core - sum(use.values())),
        },
        "core seconds counted twice": round(twice, 1),
        "core seconds by use": {k: round(v, 1) for k, v in use.items()},
        "idle that tasks could fill": round(100 * fillable / idle, 1) if idle else 0.0,
        "peer transfers": len(peer),
        "peer transfers ok": len(done),
        "peer GiB": size_of(done),
        "needed": [sum(peer[k][0] == "puturl" for k in peer), size_of(k for k in done if peer[k][0] == "puturl")],
        "extra copies": [
            sum(peer[k][0] == "puturl_now" for k in peer),
            size_of(k for k in done if peer[k][0] == "puturl_now"),
        ],
        "cross machine": [sum(v[2] for v in peer.values()), sum(peer[k][2] for k in done)],
        "refused": sum(transfer_end.get(k) == "refused" for k in peer),
        "first worker": round(first_worker - start, 2) if first_worker else None,
        "libraries": [libraries_sent, len(libraries_started)],
        "most attempts of a task": max(tries.values(), default=0),
    }


if __name__ == "__main__":
    print(json.dumps(recount(sys.argv[1]), indent=1))
