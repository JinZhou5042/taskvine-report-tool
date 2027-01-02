"""Counts one moment, one task, one worker, or one file straight from the raw debug log.

This file shares no code with the package on purpose, like recount.py.  It reads the log line by line and knows only the
messages that each question needs.
"""

import collections
import datetime
import re

PLACE = re.compile(r"\((\d[\d.]*:\d+)\)")
STATE = re.compile(r"vine: Task (\d+) state change: (\w+) \(\d\) to (\w+)")


def lines(path):
    """(seconds since the start of the manager, number of the line, text without the head) of the first manager."""
    days, start, process = {}, None, None
    for number, line in enumerate(open(path, errors="replace"), 1):
        if line[4:5] != "/" or line[10:11] != " " or "[" not in line:
            continue
        if line[:10] not in days:
            days[line[:10]] = (
                datetime.datetime.strptime(line[:10], "%Y/%m/%d").replace(tzinfo=datetime.timezone.utc).timestamp()
            )
        now = days[line[:10]] + int(line[11:13]) * 3600 + int(line[14:16]) * 60 + float(line[17:22])
        pid, _, text = line.split("[", 1)[1].partition("]")
        if start is None:
            if "vine: manager start" not in line:
                continue
            start, process = now, pid
        if pid == process:
            yield now - start, number, text.rstrip("\n")


def moment(path, at, around):
    """What is there after the last line at that time, and what happened in the seconds around it."""
    hosts, cores, held, block, sending = {}, {}, {}, None, None
    state, place, width, slots, library_core, moving = {}, {}, {}, {}, {}, {}
    libraries, recovery, happened, now = set(), set(), collections.Counter(), None
    for t, _, text in lines(path):
        near = at - around <= t <= at + around
        if t > at and now is None:
            now = freeze(hosts, cores, state, place, held, libraries, moving)
        if t > at + around:
            break
        if change := STATE.match(text):
            task, old, new = int(change[1]), change[2], change[3]
            if old == "INITIAL" and new == "RUNNING":
                libraries.add(task)
            state[task] = new
            if new == "RUNNING":
                held[task] = width.get(task) or library_core.get(place[task], 0.0)
            if near and task not in libraries:
                happened["sent"] += new == "RUNNING"
                happened["submitted"] += old == "INITIAL"
                happened["failed"] += old in ("RUNNING", "WAITING_RETRIEVAL") and new == "READY"
                happened["succeeded"] += new == "RETRIEVED"
        elif text.startswith("vine: tx to "):
            address, words = PLACE.search(text)[1], text.split("): ", 1)[1].split()
            if words[:1] == ["task"] and len(words) == 2:
                sending = int(words[1])
                place[sending] = address
            elif words[:1] == ["function_slots"]:
                slots[sending] = int(words[1])
            elif words[:1] == ["cores"]:
                width[sending] = float(words[1])
                if sending in slots:
                    library_core[address] = width[sending] / slots[sending]
            elif words[:1] in (["puturl"], ["puturl_now"]) and words[1].startswith("workerip"):
                moving[words[-1]] = address
        elif text.startswith("vine: rx from "):
            address, words = PLACE.search(text)[1], text.split("): ", 1)[1].split()
            if words[:1] == ["taskvine"]:
                hosts[address] = words[2]
                happened["joined"] += near
            elif words[:1] == ["resources"]:
                block = address
            elif words[:1] in (["cache-update"], ["cache-invalid"]) and moving.pop(words[-1], None):
                happened["transfers failed"] += near and words[0] == "cache-invalid"
        elif text.startswith("vine: cores ") and block:
            cores[block], block = int(text.split()[-1]), None
        elif text.startswith("vine: worker ") and text.endswith(" removed"):
            address = PLACE.search(text)[1]
            happened["left"] += near and address in hosts
            hosts.pop(address, None), cores.pop(address, None)
            moving = {key: to for key, to in moving.items() if to != address}
        elif "Submitted recovery task" in text:
            recovery.add(int(text.split("Submitted recovery task")[1].split()[0]))
            happened["recovery submitted"] += near
    return {"now": now or freeze(hosts, cores, state, place, held, libraries, moving), "around": dict(happened)}


def freeze(hosts, cores, state, place, held, libraries, moving):
    tasks = {task: s for task, s in state.items() if task not in libraries}
    busy = [task for task, s in tasks.items() if s in ("RUNNING", "WAITING_RETRIEVAL") and place[task] in hosts]
    return {
        "workers": len(hosts),
        "machines": len(set(hosts.values())),
        "cores": sum(cores.values()),
        "busy cores": round(sum(held[t] for t in busy), 6),
        "running": sorted(t for t in busy if tasks[t] == "RUNNING"),
        "retrieving": sorted(t for t in busy if tasks[t] == "WAITING_RETRIEVAL"),
        "waiting": sorted(t for t, s in tasks.items() if s == "READY"),
        "peer transfers": len(moving),
    }


def task(path, wanted):
    """Its waits and its attempts with their lines, and the files that go in and out."""
    attempts, waits, inputs, outputs = [], [], set(), set()
    place = since = sending = created = done = None
    for t, n, text in lines(path):
        if text.startswith("vine: tx to "):
            words = text.split("): ", 1)[1].split()
            if words[:1] == ["task"] and len(words) == 2:
                sending = int(words[1])
                if sending == wanted:
                    place = text.split("vine: tx to ", 1)[1].split(" ")[0]
            elif sending == wanted and words[:1] in (["infile"], ["outfile"]):
                (inputs if words[0] == "infile" else outputs).add(words[1])
            elif words[:1] == ["end"]:
                sending = None
        elif (change := STATE.match(text)) and int(change[1]) == wanted:
            old, new = change[2], change[3]
            if new == "RUNNING":
                waits.append((since, t))
                attempts.append({"host": place, "sent": t, "sent line": n, "end": None, "good": False})
            elif new in ("READY", "RETRIEVED", "DONE") and attempts and attempts[-1]["end"] is None:
                attempts[-1].update(end=t, good=new == "RETRIEVED")
            if new == "READY":
                since = t
            if old == "INITIAL":
                created = t
            if new in ("RETRIEVED", "DONE"):
                done = t if done is None or new == "RETRIEVED" else done
    return {
        "created": created,
        "done": done,
        "attempts": attempts,
        "waits": waits,
        "inputs": inputs,
        "outputs": outputs,
    }


def worker(path, name):
    """Every connection of the worker with this name, and what its attempts came to."""
    sessions, here, place, results, files, cores, block = [], {}, {}, collections.Counter(), set(), {}, None
    greeted = {}
    libraries = set()
    for t, n, text in lines(path):
        if text.startswith("vine: rx from "):
            address, words = PLACE.search(text)[1], text.split("): ", 1)[1].split()
            if words[:2] == ["info", "worker-id"] and words[2] == name:
                here[address] = {
                    "connected": greeted[address][0],
                    "line": greeted[address][1],
                    "left": None,
                    "why": None,
                    "attempts": 0,
                }
                sessions.append(here[address])
            elif address in here and words[:1] == ["cache-update"]:
                files.add(words[1])
            elif words[:1] == ["resources"]:
                block = address
        elif text.startswith("vine: cores ") and block:
            if block in here:
                cores[name] = int(text.split()[-1])
            block = None
        elif text.startswith("vine: tx to "):
            words = text.split("): ", 1)[1].split()
            if words[:1] == ["task"] and len(words) == 2:
                place[int(words[1])] = PLACE.search(text)[1]
        elif change := STATE.match(text):
            number, old, new = int(change[1]), change[2], change[3]
            if old == "INITIAL" and new == "RUNNING":
                libraries.add(number)
            if number in libraries or place.get(number) not in here:
                continue
            if new == "RUNNING":
                here[place[number]]["attempts"] += 1
            elif new == "RETRIEVED":
                results["success"] += 1
            elif new == "READY" and old in ("RUNNING", "WAITING_RETRIEVAL"):
                results["failed"] += 1
        elif text.startswith("vine: worker ") and text.endswith(" connected"):
            greeted[text.split()[2]] = (t, n)
        elif "notice: Releasing worker" in text:
            if (address := text.split(" repeated ")[1].split()[0]) in here:
                here[address]["why"] = "kicked"
        elif "Failed to read from worker" in text or "Accepting disconnect request from worker" in text:
            if (address := PLACE.search(text)[1]) in here:
                here[address]["why"] = here[address]["why"] or ("lost" if "Failed" in text else "idle exit")
        elif text.startswith("vine: worker ") and text.endswith(" removed"):
            address = PLACE.search(text)[1]
            if address in here:
                here[address]["left"] = t
                # The tasks of a worker that left go back to the queue right after this line
                here["gone " + address] = here.pop(address)
                place = {k: "gone " + v if v == address else v for k, v in place.items()}
            greeted.pop(address, None)
    return {"sessions": sessions, "results": dict(results), "files": files, "cores": cores.get(name)}


def file(path, name):
    """Its copies with their times, and its transfers between workers."""
    copies, there, transfers, moving, hosts = [], {}, [], {}, {}
    # The workers that were asked for it, and those that were told to delete it before they answered
    waits, deleted = set(), set()
    for t, n, text in lines(path):
        if text.startswith("vine: rx from ") and ": taskvine " in text:
            hosts[PLACE.search(text)[1]] = text.split("): taskvine ", 1)[1].split()[1]
        if name in text and text.startswith("vine: "):
            address = PLACE.search(text)
            words = text.split("): ", 1)[1].split() if "): " in text else []
            if words[:1] in (["puturl"], ["puturl_now"]):
                moving[words[-1]] = {"asked": t, "line": n, "to": hosts[address[1]], "ended": None, "good": None}
                transfers.append(moving[words[-1]])
                waits.add(address[1])
            elif words[:1] == ["cache-update"]:
                waits.discard(address[1])
                if address[1] in deleted:
                    deleted.discard(address[1])  # the answer to a request that no longer holds
                else:
                    there[address[1]] = {"host": hosts[address[1]], "start": t, "line": n, "end": None}
                    copies.append(there[address[1]])
                if words[-1] in moving:
                    moving.pop(words[-1]).update(ended=t, good=True)
            elif words[:1] == ["cache-invalid"]:
                waits.discard(address[1])
                deleted.discard(address[1])
                if words[-1] in moving:
                    moving.pop(words[-1]).update(ended=t, good=False)
            elif words[:1] == ["unlink"]:
                if address[1] in there:
                    there.pop(address[1])["end"] = t
                if address[1] in waits:
                    deleted.add(address[1])
        elif text.startswith("vine: worker ") and text.endswith(" removed") and PLACE.search(text)[1] in there:
            there.pop(PLACE.search(text)[1])["end"] = t
    return {"copies": copies, "transfers": transfers}
