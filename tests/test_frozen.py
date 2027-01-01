"""The comparison with a saved reference finds what is different."""

import polars as pl

from tests.frozen import different_answers, different_rows

TABLE = pl.DataFrame({"a": [1, 2, None], "b": [0.5, None, 1.5]})


def test_rows():
    assert different_rows(TABLE, TABLE) == []
    changed = TABLE.with_columns(b=pl.Series([0.5, None, 1.6]))
    assert different_rows(TABLE, changed) == ["column b differs, first in row 2, where 1.5 became 1.6"]
    assert different_rows(TABLE, TABLE[:2]) == ["3 rows became 2"]
    assert different_rows(TABLE, TABLE.drop("b").with_columns(c=1)) == ["column b is gone", "column c is new"]
    assert different_rows(TABLE, TABLE.with_columns(pl.col("a").cast(pl.Int32))) == ["column a was Int64 and is Int32"]


def test_rows_in_another_order():
    assert different_rows(TABLE, TABLE.reverse())
    assert different_rows(TABLE, TABLE.reverse(), any_order=True) == []


def test_answers():
    assert different_answers({"x": "1", "y": "2"}, {"x": "1", "y": "2"}) == []
    assert different_answers({"x": "1", "y": "2"}, {"x": "3", "z": "2"}) == [
        "answer y is gone",
        "answer z is new",
        "answer x differs, '1' became '3'",
    ]
