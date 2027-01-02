"""Which known messages the unknown lines are like."""

import difflib
import re

HEADER = re.compile(r"^\d{4}/\S+ [\d:.]+ [^\n]*?\[\d+\][^:\n]*: ( *(tx to|rx from) [^(\n]*\([^)\n]*\): )?")
FIELD = re.compile(r"\{\w+:\w\}")


def messages_like(events):
    """The unknown lines that begin with the word of a known message, as (message, number of lines, the first one).

    A word can begin several messages, and then it is the one that is most alike.  The most frequent ones come first.
    """
    if not any(events.suspects):
        return []
    texts = [(line, HEADER.sub("", events.text(line)[0]).strip()) for line, _, _ in events.unknown]
    found = [like(events.rules, rule, lines, texts) for rule, lines in zip(events.rules, events.suspects) if lines]
    return sorted(found, key=lambda each: -each[1])


def like(rules, rule, lines, texts):
    """The message for the lines that begin like this rule, of all rules with the same first word."""
    word = first_word(rule.pattern)
    mine = [(line, text) for line, text in texts if first_word(text) == word or f") {word}" in text]
    forms = [other.pattern for other in rules if other.where == rule.where and first_word(other.pattern) == word]
    first, best = None, forms[0]
    if mine:  # events.unknown has only the first unknown lines
        first, text = mine[0]
        best = max(forms, key=lambda form: difflib.SequenceMatcher(None, shape(form), shape(text[:300])).ratio())
    return FIELD.sub("...", best).replace("{{", "{").replace("}}", "}"), lines, first


def first_word(text):
    return text.partition(" ")[0]


def shape(text):
    """A text without what differs between two messages of one kind."""
    return re.sub(r"\{\w+:\w\}|\d+", "0", text)
