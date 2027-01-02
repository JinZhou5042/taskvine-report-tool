"""Makes one figure for the server in a process of its own, python -m taskvine_report.figures.

The question comes as JSON on the standard input, and the argument is a pipe that closes when the server is gone.  The
answer is one line of JSON and, when it worked, the bytes of the file.
"""

import json
import os
import pathlib
import signal
import sys
import threading


def follow(pipe):
    """Ends this process as soon as nobody holds the other end of the pipe any more."""
    os.read(pipe, 1)
    os._exit(1)


def main():
    if len(sys.argv) > 1:
        threading.Thread(target=follow, args=(int(sys.argv[1]),), daemon=True).start()
    asked = json.load(sys.stdin)
    out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)  # whatever a library prints does not get between the bytes
    if hasattr(signal, "alarm"):  # ends by itself also when the server hangs
        signal.alarm(int(asked["seconds"]) + 2)
    if hasattr(os, "nice"):
        os.nice(10)  # the pages come first
    from ..store import Tables
    from . import NothingToDraw, csv, data, make, part_shown

    facts, kind = Tables(pathlib.Path(asked["facts"]), asked["performance"]), asked["kind"]
    about = {"window": asked["window"], "where": asked["where"], "choice": asked["choice"]}
    try:
        if kind == "csv":
            frame, notes = data(facts, asked["name"], **about)
            notes = (
                [*notes, "The csv file has all lines, also those that are switched off."] if asked["hide"] else notes
            )
            content = csv(frame, part_shown(asked["name"], facts, asked["run"], asked["window"], asked["where"]))
        else:
            more = {"hide": asked["hide"], "run": asked["run"], "title": asked["title"]}
            content, notes = make(facts, asked["name"], kind, asked["width"], **more, **about)
        told = {"notes": notes}
    except NothingToDraw as error:
        told, content = {"error": "nothing", "message": str(error)}, b""
    except ValueError as error:
        told, content = {"error": "bad_request", "message": str(error)}, b""
    out.write(json.dumps(told).encode() + b"\n" + content)
    out.close()


if __name__ == "__main__":
    main()
