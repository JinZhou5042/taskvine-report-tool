"""The parts in C, held against the same work in Polars, numpy or Python."""

import numpy as np
import pytest

from taskvine_report import compiled, grammar
from taskvine_report.facts import copies, states
from taskvine_report.grammar import log_files, reference, scan
from tests.test_arrays import many_tasks

if compiled.native is None:
    pytest.skip("the part in C is not there", allow_module_level=True)


@pytest.mark.parametrize("seed", range(20))
def test_copies(seed):
    """Copies that come, are reported, and go, in any mix, and the times at which files have some."""
    chance = np.random.default_rng(seed)
    n = int(chance.choice([0, 3, 300]))
    line = np.arange(1, n + 1) * 2
    kind = chance.integers(0, 5, n)
    key = chance.integers(0, 1 + n // 12, n)
    brought, reported, gone = ((key[kind == k], line[kind == k], line[kind == k] * 10) for k in range(3))
    asked = [(key[kind == k], line[kind == k]) for k in (3, 4)]
    fast, slow = (
        copies.copies_in_c(brought, reported, gone, asked),
        copies.copies_in_polars(brought, reported, gone, asked),
    )
    assert fast is not None
    for a, b in zip(fast, slow):
        assert a.tolist() == b.tolist()


def everything(events):
    kinds = {
        kind: {name: column.tobytes() for name, column in events.arrays(kind).items()} for kind in grammar.RULES.kinds
    }
    return (
        kinds,
        events.strings.to_list(),
        events.sessions.tolist(),
        events.index.tolist(),
        events.lines,
        events.file_lines,
        events.rule_lines,
        [tuple(j) for j in events.jumps],
        events.processes.tolist(),
        [tuple(u) for u in events.unknown],
        events.unknown_lines,
        events.cut_lines,
    )


def test_scan_in_parts(tmp_path):
    """The number of threads and the size of the parts change nothing, not even the number of a word."""
    paths = log_files(many_tasks(tmp_path / "run", 60))
    from taskvine_report.grammar._scan import scan as native

    usual = everything(scan(paths, reference.scan))
    for threads in (1, 2, 5):
        for part in (1, 777, 50_000, 1 << 30):
            events = scan(paths, lambda *given: native(*given, threads, part))
            assert everything(events) == usual, (threads, part)


@pytest.mark.parametrize("seed", range(30))
def test_states(seed, monkeypatch):
    """How often there is each change of a state and its words, also with a number that is no state or has two words,
    and the order of the changes.
    """
    chance = np.random.default_rng(seed)
    n = int(chance.choice([1, 2, 500]))
    old, new = (chance.integers(0, len(states.STATES), n) for _ in range(2))
    said_old, said_new = ((x + 5).astype(np.int32) for x in (old, new))
    place = int(chance.integers(n))
    if seed % 3 == 1:
        old[place] = chance.choice([-1, len(states.STATES), 2**62])
    elif seed % 3 == 2:
        said_new[place] = 99
    task = np.sort(chance.integers(0, 40, n))

    def made():
        found = states.changes(old, new, said_old, said_new)
        return (found and [x.tolist() for x in found]), states.chain(task, old, new)

    fast = made()
    monkeypatch.setattr(states, "native", None)
    assert fast == made() and (fast[0] is None or seed % 3 != 1)
