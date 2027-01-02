"""What the command says in the terminal, and the logs at the paths that it was given."""

import difflib
import os
import shlex
import sys

from .store import LogError, each_once, find_logs, why_no_log


def say(text="", stream=None, end="\n"):
    """Prints words at once, and returns whether somebody reads them.

    When the reader is gone, as head is after its last line, all later words go nowhere and the work goes on.
    """
    stream = stream or sys.stdout
    try:
        print(text, file=stream, end=end, flush=True)
    except BrokenPipeError:
        nowhere = os.open(os.devnull, os.O_WRONLY)
        os.dup2(nowhere, stream.fileno())
        os.close(nowhere)
        return False
    return True


def complain(text):
    return say(text, sys.stderr)


def either(names):
    names = list(names)
    return " or ".join([", ".join(names[:-1]), names[-1]]) if len(names) > 1 else "".join(names)


def near(name, names, before=""):
    """The names that look like a wrong one, as they can be typed, which is with the words before them."""
    found = difflib.get_close_matches(name, list(names), 3, 0.6)
    return f".  Did you mean {either(shlex.quote(before + one) for one in found)}" if found else ""


def logs_at(paths):
    """All logs at some paths, and how many of the paths have none, each of which is named with the reason.

    A debug log to which several paths lead is there once.  A path that does not exist is an error
    before any work begins.
    """
    for path in paths:
        if not os.path.lexists(path):
            raise LogError(why_no_log(path))
    logs, empty = [], 0
    for path in paths:
        found = find_logs(path, slow=lambda path=path: complain(f"Still looking for logs below {path}"))
        logs += found
        if not found:
            complain(why_no_log(path))
            empty += 1
    return each_once(logs), empty
