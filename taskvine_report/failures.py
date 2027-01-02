"""Keeps the failure of one part away from the others.

A list named failed has a pair of the part and the error for each failure, and the checks tell about it.
"""

import polars as pl

BROKEN = (Exception, pl.exceptions.PanicException)  # Polars panics with something that is no Exception


def is_out_of_resources(error):
    """Whether there was not enough memory or disk or no thread left, for which Polars has names of its own.

    It may work the next time, so such an error ends the parse and nothing is kept.
    """
    return isinstance(error, (MemoryError, OSError)) or "(os error" in str(error) or "could not spawn" in str(error)


def error_text(error):
    return " ".join(f"{type(error).__name__} {error}".split())[:200]


def guarded(failed, part, make, otherwise=lambda: None):
    """What make() returns, or the result of otherwise() with the failure of this part written down."""
    try:
        return make()
    except BROKEN as error:
        if is_out_of_resources(error):
            raise
        failed.append((part, error_text(error)))
        return otherwise()


def failure_text(failed):
    """The first failure of each part.  The later ones mostly come from it."""
    first = dict(reversed(failed))
    parts = list(dict.fromkeys(part for part, _ in failed))[:5]
    return ", ".join(f"{part} failed with {first[part]}" for part in parts)
