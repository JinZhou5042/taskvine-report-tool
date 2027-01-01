"""Names of machines, and the steps of the colours in the pictures of machines, by the same rules as on the pages,
core/names.js, views/workers.js and views/data.js.
"""

MIB = 1024**2
SPEEDS = (0, 4 * MIB, 16 * MIB, 64 * MIB, 256 * MIB)  # the least speed of each step
# How much of the colour each has.  From files that are too small to tell a speed over the speeds to some and all of the
# transfers that failed every step is darker than the one before, so a grey print tells them apart
PARTS = (0.3, 0.4, 0.5, 0.6, 0.7)
SIZES = (0, 64 * MIB, 512 * MIB, 4096 * MIB, 32768 * MIB)  # and the least number of bytes of each step
SMALL, SOME_FAILED = "harmless@0.25", "failed@0.7"
STEPS = ("none", "up to 25%", "up to 50%", "up to 75%", "more", "all")
FILLED = (0, 0.28, 0.46, 0.64, 0.82, 1)  # how much of the colour each step has on top of the one of idle cores
RAMP = {"busy": "neutral", "lost": "failed"}
ROW, CELL = 7, 11  # letters of a name, beside the rows over time and beside the matrix


def shared_domain(names):
    """The end of the name that all machines share, such as .one.example.org"""
    names = [name for name in names if name is not None]  # the log does not name the machine of every transfer
    if len(names) < 2:
        return ""
    end = names[0]
    for name in names:
        while not name.endswith(end):
            end = end[1:]
    dot = end.find(".")
    return "" if dot < 0 else end[dot:]


def shorten(name, end):
    if name is None:
        return "unknown"
    return name[: -len(end)] if end and name.endswith(end) and len(name) > len(end) else name


def end_of_name(name, most):
    """The end of a name, which tells machines apart, for a place with little room."""
    if name is None:
        return "unknown"
    return f"…{name[1 - most :]}" if len(name) > most else name


def host_labels(names, most):
    """The words beside the rows."""
    names = ["unknown" if name is None else str(name) for name in names]
    end = shared_domain(names)
    return [end_of_name(shorten(name, end), most) for name in names]


def cell_colour(show, transfers, failed, moved, speed):
    """The colour of a pair of machines, by its speed or by the bytes that it moved."""
    step = lambda value, steps: f"transfer@{PARTS[max(n for n, least in enumerate(steps) if value >= least)]}"
    if failed == transfers:
        return "failed"
    if show == "bytes":
        return step(moved, SIZES)
    return SOME_FAILED if failed else SMALL if speed is None else step(speed, SPEEDS)


def ramp_step(part):
    """The step of a part between 0 and 1, where 0 is nothing at all and the last step is all of it."""
    last = len(STEPS) - 1
    return 0 if part is None or part <= 0 else last if part >= 0.995 else min(last - 1, 1 + int(part * (last - 1)))
