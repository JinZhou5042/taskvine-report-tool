"""The table in messages.py in the form that both engines read, with a number for every word that it uses."""

import re
from typing import NamedTuple

import numpy as np

from . import messages

# These numbers are also in c/scan.h
PLACES = ("plain", "rx", "tx", "about", "dns")  # where the text of a rule stands
OPENS = ("", "worker", "block")
NO_BLOCK, ANY_BLOCK = -1, -2  # the block that a line is a part of, else the number of its kind
NO_RAW_TEXT, SKIP_RAW_TEXT = -1, -2  # where the raw text after a line goes, else the number of its column

BASE = (("line", "l"), ("time", "l"), ("pid", "p"), ("session", "w"))  # columns of every event
DTYPES = {"l": np.int64, "p": np.int32, "i": np.int64, "f": np.float64, "s": np.int32, "x": np.int32, "w": np.int32}
NO_INT = np.iinfo(np.int64).min


class EngineRule(NamedTuple):
    """One rule as the engines take it.  python.c reads these in this order."""

    where: int
    word: bytes  # the first word of the text, or None when a field is part of it
    texts: tuple  # in front of each field, and after the last one
    types: str  # a letter for each field
    columns: tuple  # where the value of each field goes, or -1
    kind: int  # the table for its messages
    stored: int  # 0 when nothing uses the message, so it is only known
    opens: int
    into: int
    closes: int
    follows: int


def split_pattern(pattern):
    """'a {b:i} c' as ['a ', ' c'] and [('b', 'i')]."""
    texts, fields = [""], []
    for piece in re.findall(r"\{\{|\}\}|\{\w+:\w\}|[^{}]+", pattern):
        if piece in ("{{", "}}"):
            texts[-1] += piece[0]
        elif piece[0] == "{":
            fields.append(tuple(piece[1:-1].split(":")))
            texts.append("")
        else:
            texts[-1] += piece
    return [t.encode() for t in texts], fields


def columns_of(rule, fields):
    """The columns that a rule fills, as (name, type)."""
    yield from BASE
    if rule.into == "*":
        yield "block", "l"  # the line where the block begins
    if rule.follows not in ("", "-"):
        yield rule.follows, "x"
    yield from (field for field in fields if field[1] != "_")


class Rules:
    """All rules, with a number for each kind of message and the columns that its rules fill."""

    def __init__(self, table=messages.RULES):
        self.kinds, self.columns = {}, []
        parsed = [(rule, *split_pattern(rule.pattern)) for rule in table]
        for rule, _, fields in parsed:
            number = self.kinds.setdefault(rule.kind, len(self.kinds))
            if number == len(self.columns):
                self.columns.append([])
            columns = self.columns[number]
            columns += [column for column in columns_of(rule, fields) if column not in columns]
        self.for_engine = [self.engine_rule(*one) for one in parsed]

    def engine_rule(self, rule, texts, fields):
        kind = self.kinds[rule.kind]
        columns = self.columns[kind]
        word, blank, _ = texts[0].partition(b" ")
        follows = {"": NO_RAW_TEXT, "-": SKIP_RAW_TEXT}.get(rule.follows)
        return EngineRule(
            where=PLACES.index(rule.where),
            word=word if blank or not fields else None,
            texts=tuple(texts),
            types="".join(kind_of for _, kind_of in fields),
            columns=tuple(-1 if field[1] == "_" else columns.index(field) for field in fields),
            kind=kind,
            stored=int(rule.opens != "" or any(use[:2] not in ("= ", "- ") for use in rule.use.values())),
            opens=OPENS.index(rule.opens),
            into={"": NO_BLOCK, "*": ANY_BLOCK}.get(rule.into, self.kinds.get(rule.into)),
            closes=int(rule.closes != ""),
            follows=columns.index((rule.follows, "x")) if follows is None else follows,
        )

    @property
    def types(self):
        """The letters of the types of the columns, for each kind."""
        return [[letter for _, letter in columns] for columns in self.columns]


RULES = Rules()
