#!/usr/bin/env python3
"""Makes a large debug log for speed tests by repeating a real one.

Every copy follows the one before in time and has its own task numbers, file names, and transfer ids.
    python scripts/make_big_log.py RUN/vine-logs/debug OUT/vine-logs/debug GIGABYTES
"""

import datetime
import pathlib
import re
import sys

TOKEN = re.compile(
    rb"(?m)(?P<stamp>^\d{4}/\d\d/\d\d \d\d:\d\d:\d\d\.\d\d)|\b(?P<epoch>1[789]\d{14})\b"
    rb"|(?:temp-rnd-|rnd-)(?P<name>[a-z]{15})\b"
    rb"|(?:\b[Tt]ask |: kill |: send_stdout |: stdout |library-update |^tag |^complete [\d -]+ )(?P<task>\d+)"
    rb"|complete (?:\d+ ){4}(?P<began>\d+) (?P<ended>\d+) \d+ (?P<done>\d+)$"
    rb"|(?P<uuid>\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b)"
)


def letters(number, digits, count):
    out = b""
    for _ in range(count):
        number, rest = divmod(number, len(digits))
        out = digits[rest : rest + 1] + out
    return out


def main(source, target, gigabytes):
    data = pathlib.Path(source).read_bytes()
    pieces, places, at = [], [], 0
    for match in TOKEN.finditer(data):
        for name, kind in (
            {"began": "epoch", "ended": "epoch", "done": "task"}.items()
            if match["done"]
            else {match.lastgroup: match.lastgroup}.items()
        ):
            begin, end = match.span(name)
            pieces += [data[at:begin], None]
            places.append((len(pieces) - 1, kind, match[name]))
            at = end
    pieces.append(data[at:])
    stamps = sorted({text for _, kind, text in places if kind == "stamp"})
    read = lambda text: datetime.datetime.strptime(text.decode() + "0000", "%Y/%m/%d %H:%M:%S.%f")
    length = read(stamps[-1]) - read(stamps[0]) + datetime.timedelta(seconds=10)
    tasks = max(int(text) for _, kind, text in places if kind == "task")
    copies = max(1, round(gigabytes * 1e9 / len(data)))
    words = {(kind, text) for _, kind, text in places}
    begin, end = data.find(b": manager start"), data.rfind(b": manager end")
    size = 0
    with open(target, "wb") as out:
        for copy in range(copies):
            shift = length * copy
            new = {}
            for kind, text in words:
                if kind == "stamp":
                    new[kind, text] = (read(text) + shift).strftime("%Y/%m/%d %H:%M:%S.%f")[:-4].encode()
                elif kind == "epoch":
                    new[kind, text] = b"%d" % (int(text) + round(shift.total_seconds() * 1e6) if int(text) else 0)
                elif kind == "task":
                    new[kind, text] = b"%d" % (int(text) + copy * tasks if int(text) else 0)
                elif kind == "name":
                    new[kind, text] = letters(copy, b"abcdefghijklmnopqrstuvwxyz", 3) + text[3:]
                else:
                    new[kind, text] = letters(copy, b"0123456789abcdef", 4) + text[4:]
            for place, kind, text in places:
                pieces[place] = new[kind, text]
            whole = b"".join(pieces)
            if copy and begin >= 0:
                whole = whole.replace(b": manager start", b": deleting start", 1)
            if copy < copies - 1 and end >= 0:
                head, _, tail = whole.rpartition(b": manager end")
                whole = head + b": deleting end" + tail
            size += out.write(whole)
    print(f"{copies} copies, {size / 1e9:.2f} GB")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], float(sys.argv[3]))
