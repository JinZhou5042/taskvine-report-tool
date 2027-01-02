"""Counts important lines a second time, without the table of messages.

The table says what a line means, so a mistake in it, or in what the scanner does with open messages, cannot be seen
with its own numbers.  These counts look only for fixed bytes at the beginning of the text of a line, and at every line
that begins with a digit, also when the scanner took it as a part of something else.  A check compares them with the
tables.
"""

from typing import NamedTuple

TEXT, FROM_WORKER, TO_WORKER = range(3)
WORD, END = range(2)


class Witness(NamedTuple):
    name: str  # what the check calls it
    where: int  # the text of the line, or what follows "rx from HOST (ADDRESS): " or "tx to HOST (ADDRESS): "
    first: bytes  # it begins with this
    place: int  # then comes one word and the next bytes, or these are the end of the line
    then: bytes
    kinds: tuple  # the messages that these lines are


WITNESSES = (
    Witness("submitted tasks", TEXT, b"Task ", WORD, b" state change: INITIAL ", ("state",)),
    Witness("changes of a state", TEXT, b"Task ", WORD, b" state change: ", ("state",)),
    Witness("connections", TEXT, b"worker ", END, b" connected", ("connected",)),
    Witness("removed workers", TEXT, b"worker ", END, b" removed", ("removed",)),
    Witness("workers that say what they are", FROM_WORKER, b"taskvine ", END, b"", ("hello",)),
    Witness("results of tasks", FROM_WORKER, b"complete ", END, b"", ("complete",)),
    Witness("files in the cache of a worker", FROM_WORKER, b"cache-update ", END, b"", ("cache_update",)),
    Witness("reports of the size of a worker", FROM_WORKER, b"resources", END, b"", ("resources",)),
    Witness("tasks sent to a worker", TO_WORKER, b"task ", END, b"", ("task",)),
    Witness("files sent to a worker", TO_WORKER, b"put ", END, b"", ("put",)),
    Witness("files that a worker has to fetch", TO_WORKER, b"puturl", END, b"", ("puturl", "puturl_now")),
)


def seen(line, at=None):
    """The witnesses of one line, by number.

    Its text begins at this place when its header is a good one.  The C scanner has the same in witness().
    """
    if len(line) < 24 or line[4:5] != b"/" or not line[:1].isdigit():
        return []
    if at is None:
        at = line.find(b"]", 23)
        at = line.find(b": ", at) + 2 if at >= 0 else 1
        if at < 2:
            return []
    text = line[at:]
    where = TEXT
    for number, start in ((FROM_WORKER, b"rx from "), (TO_WORKER, b"tx to ")):
        if text.startswith(start):
            at = text.find(b"): ")
            if at < 0:
                return []
            where, text = number, text[at + 3 :]
    out = []
    for number, (_, place_in, first, place, then, _) in enumerate(WITNESSES):
        if place_in != where or not text.startswith(first):
            continue
        rest = text[len(first) :]
        if place == WORD:
            blank = rest.find(b" ")
            if blank < 0 or not rest.startswith(then, blank):
                continue
        elif not rest.endswith(then):
            continue
        out.append(number)
    return out
