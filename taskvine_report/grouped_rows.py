"""Expressions for a table in which the rows of one group stand together, such as all changes of one task.

The row before is then the one before of the same group.  Polars would make a small group for each of the millions of
tasks and files with over(), which takes several times as long.
"""

import polars as pl


def is_same_group(key, n=1):
    """Whether the row n places before has the same key.

    The first rows have none before them, and there shift gives null.
    """
    equal = [pl.col(k).eq_missing(pl.col(k).shift(n)) for k in ([key] if isinstance(key, str) else key)]
    return pl.all_horizontal(equal) if len(equal) > 1 else equal[0]


def value_near(key, column, n=1):
    """The value of the row n places before in the same group, and null when it has none.

    It is shift(n).over(key) for rows that stand together.  A negative n gives the rows after.
    """
    value = pl.col(column) if isinstance(column, str) else column
    return pl.when(is_same_group(key, n)).then(value.shift(n))


def is_first_row(key):
    """True in the first row of each group, for rows that stand together."""
    return ~is_same_group(key) | (pl.int_range(pl.len()) == 0)


def is_last_row(key):
    """True in the last row of each group, for rows that stand together."""
    return ~is_same_group(key, -1) | (pl.int_range(pl.len()) == pl.len() - 1)


def running_sum(key, value):
    """The sum up to each row in its group, like cum_sum().over(key) for whole numbers in rows that stand together."""
    value = pl.col(value) if isinstance(value, str) else value
    total = value.cum_sum()
    return total - pl.when(is_first_row(key)).then(total - value).forward_fill()
