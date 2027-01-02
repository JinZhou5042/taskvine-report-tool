"""A log that is read in parts gives the same as one that is read in one piece, also when it is damaged.

The parts are a few hundred bytes long here, so that borders fall into every message, into raw text, between a wrong
time and the right one after it, and between the start of a message and the line that shows that its end is missing.
Only the engine in C reads in parts.
"""

import random

import pytest

from tests import fuzz
from tests.test_grammar import HEAD, difference, native

if native is None:
    pytest.skip("the part in C is not there", allow_module_level=True)
SIZES = (1, 150, 700, 4000)
THREADS = (1, 3)


def in_parts(threads, size):
    return lambda *known: native(*known, threads, size)


def differences(files):
    return {
        (threads, size): found
        for threads in THREADS
        for size in SIZES
        if (found := difference([str(f) for f in files], in_parts(threads, size)))
    }


def write(folder, *messages, name="debug"):
    """A log in which every message is (seconds, text) or (seconds, text, subsystem, process)."""
    text = ""
    for seconds, said, *more in messages:
        system, pid = (*more, "vine", 77)[:2] if len(more) != 1 else (more[0], 77)
        text += HEAD.format(0, pid, system, said).replace(":00.00 ", f":{seconds:05.2f} ", 1)
    path = folder / name
    path.write_text(text)
    return path


W = "w.example.test (10.0.0.1:9000)"
FILL = [(5, f"Task {n} state change: INITIAL (0) to READY (1)") for n in range(12)]


@pytest.mark.parametrize("first", range(0, 300, 25))
def test_damaged_logs(first, tmp_path):
    for seed in range(first, first + 25):
        path = tmp_path / "debug"
        path.write_bytes(fuzz.case(seed)[3])
        assert differences([path]) == {}, fuzz.smallest(seed)


def test_damaged_logs_in_two_files(tmp_path):
    """A log that was rotated in the middle of a line, a message or a block."""
    for seed in range(300, 330):
        text = fuzz.case(seed)[3]
        at = random.Random(seed).randrange(len(text) + 1)
        (tmp_path / "debug.old").write_bytes(text[:at])
        (tmp_path / "debug").write_bytes(text[at:])
        assert differences([tmp_path / "debug.old", tmp_path / "debug"]) == {}, seed


def test_an_open_message_ends_in_a_later_part(tmp_path):
    """The loss belongs to the line where the message began, and is counted once."""
    start = [(5, f"tx to {W}: task 3"), (5, f"tx to {W}: cores 1.000")]
    noise = [(5, "accepted connection from 10.0.0.9 port 3333", "tcp")] * 8
    assert differences([write(tmp_path, *FILL, *start, *noise, *FILL)]) == {}
    assert differences([write(tmp_path, *FILL, *start, *noise, (5, f"tx to {W}: end"), *FILL)]) == {}
    assert differences([write(tmp_path, *FILL, *start, *noise)]) == {}
    assert differences([write(tmp_path, *FILL, *start, (5, f"tx to {W}: cores 2.000"), *noise, *FILL)]) == {}


@pytest.mark.parametrize("change", [-3, 0, 40, 10**6])
def test_raw_text_goes_over_borders(change, tmp_path):
    """Its length is right, too small, too large, or larger than the log."""
    command = "\n".join(
        HEAD.format(5, 77, "vine", f"Task {n} state change: READY (1) to RUNNING (2)").strip() for n in range(9)
    )
    whole = f"tx to {W}: task 3\ncmd {len(command) + change}\n{command}category default\ncores 1.000\nend"
    assert differences([write(tmp_path, *FILL, (5, whole), *FILL)]) == {}
    assert (
        differences(
            [
                write(
                    tmp_path,
                    *FILL,
                    (5, f"tx to {W}: task 3"),
                    (5, f"tx to {W}: cmd {len(command) + change}"),
                    (5, command),
                    (5, f"tx to {W}: end"),
                    *FILL,
                )
            ]
        )
        == {}
    )


@pytest.mark.parametrize(
    "times", [(5, 50, 5), (50, 5, 50), (5, 50, 50, 5), (5, 7, 5), (5, 6.5, 5, 6.5), (50, 5, 5, 5, 50), (5, 20, 35, 5)]
)
def test_a_wrong_time_at_a_border(times, tmp_path):
    """The two steps of the clock can lie in two parts, with many lines between them."""
    for repeat in (1, 7):
        log = [(at, f"Task {n} state change: INITIAL (0) to READY (1)") for at in times for n in range(repeat)]
        assert differences([write(tmp_path, *log)]) == {}


def test_what_is_kept_of_unknown_lines(tmp_path):
    """Only so many are kept, and more of those that begin like a known message.

    The limits hold for the whole log and not for a part.
    """
    log = (
        [(5, f"nobody knows {n}") for n in range(2050)]
        + [(5, f"Task {n} moved") for n in range(6)]
        + [(5, f"nobody knows {n}") for n in range(20)]
        + [(5, "worker x came in")] * 6
    )
    assert differences([write(tmp_path, *log)]) == {}
    broken = [(5, f"tx to {W}: task {n}") for n in range(2100)]
    assert differences([write(tmp_path, *broken)]) == {}
