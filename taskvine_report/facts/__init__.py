"""From the debug log to fact tables."""

from ..grammar import log_files, scan
from .runs import find_runs
from .tables import build, without_checks

__all__ = ["build", "find_runs", "read_facts", "without_checks"]


def read_facts(path):
    """The fact tables of every run in a log, as a list of {table: frame}."""
    return [build(log) for log in find_runs(scan(log_files(path)))]
