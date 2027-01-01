"""Scales, round marks for the axes, and how a moment is written.  web/core/scales.js and web/core/format.js do the same
for the pages.
"""

import math
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from ..formatting import count

UNITS = (("d", 86400), ("h", 3600), ("min", 60), ("s", 1))
STEPS = (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400, 172800, 604800)
SECONDS = (
    (0.01, 0.1, 1, 10, 60, 600, 3600, 36000, 86400, 864000, 8640000),
    (0.02, 0.05, 0.2, 0.5, 2, 5, 30, 120, 300, 1800, 7200, 18000, 172800, 432000),
    (0.03, 0.3, 3, 20, 40, 180, 1200, 10800),
)
BYTES = tuple(tuple(n * 1024**power for power in range(5)) for n in (1, 10, 100))


def time_text(t, step=1.0):
    """A moment of the run, exact enough for steps of the given length."""
    digits = 0 if step >= 1 else min(6, math.ceil(-math.log10(step) - 1e-9))
    rest, out = (
        float(Decimal(t).quantize(Decimal(1).scaleb(-digits), ROUND_HALF_UP)),
        [],
    )  # as toFixed of the pages does it
    for name, size in UNITS:
        if name == "s":
            text = f"{rest:.{digits}f}"
            if float(text) or not out:
                out.append(f"{text.rstrip('0').rstrip('.') if digits else text} s")
        elif rest >= size:
            out.append(f"{int(rest // size)} {name}")
            rest -= rest // size * size
    return " ".join(out)


@dataclass
class Scale:
    low: float
    high: float
    start: float  # place of low on the paper
    end: float

    def __call__(self, v):
        return self.start + (v - self.low) / ((self.high - self.low) or 1) * (self.end - self.start)


class LogScale(Scale):
    def __call__(self, v):
        return self.start + math.log(v / self.low) / (math.log(self.high / self.low) or 1) * (self.end - self.start)


def nice_step(least):
    """The first of 1, 2, 5, 10 and so on that is at least this large."""
    power = 10 ** math.floor(math.log10(least) + 1e-12)
    return next(n * power for n in (1, 2, 5, 10) if n * power >= least * 0.999)


def time_ticks(scale, measure):
    """Moments with round distances and their texts, as many as have room."""
    a, b, length = scale.low, scale.high, scale.end - scale.start
    write = lambda step: lambda t: "0" if t == 0 else time_text(t, step)
    every = lambda step: [n * step for n in range(math.ceil(a / step - 1e-9), math.floor(b / step + 1e-9) + 1)]
    least = (b - a) * 24 / length or 1.0
    steps = [n * 10 ** math.floor(math.log10(least)) for n in (1, 2, 5, 10, 20, 50)] if least < 0.5 else STEPS
    for step in [*steps, math.ceil(least * 2 / 604800) * 604800]:
        step = float(f"{step:.6g}")
        if step >= least and step / (b - a) * length >= 9 + max(
            (measure(write(step)(t)) for t in every(step)), default=0
        ):
            break
    return [(t, write(step)(t)) for t in every(step)]


# What the numbers of an axis are.  Each gives the size of one unit, the word for it, and what follows every number
def unit_of(kind, most):
    if kind in ("bytes", "bytes/s"):
        power = min(4, max(0, math.floor(math.log(most, 1024) + 1e-9))) if most > 0 else 0
        return 1024**power, ("B", "KiB", "MiB", "GiB", "TiB")[power] + kind[5:], ""
    if kind == "share":
        return 0.01, "", "%"
    if kind == "seconds":
        name, size = next(((n, s) for n, s in UNITS if most >= 2 * s), ("s", 1)) if most >= 1 else ("ms", 0.001)
        return size, name, ""
    return 1, "", ""


def number(v):
    return count(abs(v)) if float(v).is_integer() else f"{abs(v):.6g}"


def value_scale(up, down, top, bottom, kind="count", whole=False):
    """The scale from the largest value below the line at 0 to the largest one above it, its round marks, and the unit.
    Values below the line are counts too, so they carry no minus."""
    size, name, after = unit_of(kind, max(up, down))
    up, down = max(up, 0) / size, max(down, 0) / size
    most, height = up if up or down else 1.0, bottom - top
    # A low plot has at least one mark beside the 0
    step = min(
        nice_step((most + down) * (15 if height < 90 else 22) / height),
        nice_step(max(most, down) / 1.999) if max(most, down) >= 1 or not whole else 1.0,
    )
    less = min(most, down)  # the smaller side has a mark of its own too, when it is high enough for one
    if less and step > less and less * height / (most + down) >= 11:
        step = next((s for s in (10.0 ** math.floor(math.log10(less)) * n for n in (5, 2, 1)) if s <= less), step)
        step = step if step * height / (most + down) >= 8 else nice_step(less)
    if whole:
        step = max(1.0, step)
    scale = Scale(-down * size, most * size, bottom - (1.5 if down else 0), top + 1.5)
    marks = [n * step for n in range(-math.floor(down / step + 1e-9), math.floor(most / step + 1e-9) + 1)]
    return scale, [(v * size, number(float(f"{v:.6g}")) + after) for v in marks], name


def log_ticks(scale, write, measure, good=SECONDS):
    """Round values on a scale of equal ratios, the best ones first.  Texts that would touch each other are left out.
    A short scale has none of the round ones, or only one, so it gets marks in equal steps."""
    out, used = [], []
    step = nice_step((scale.high - scale.low) / 4)
    even = [n * step for n in range(1, 12)] if scale.high < 30 * scale.low else []
    for t in [t for group in good for t in group] + even:
        if scale.low * 0.999 <= t <= scale.high * 1.001:
            text, at = write(t), scale(t)
            half = measure(text) / 2 + 4
            if all(at + half <= a or at - half >= b for a, b in used):
                out.append((t, text))
                used.append((at - half, at + half))
    return sorted(out)
