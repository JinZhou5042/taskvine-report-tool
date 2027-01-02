"""The report says what the log says.  No text for people guesses, gives advice, or judges.

The words of the findings on all logs are in test_insights.py.  Here are the strings in the code, which are all texts of
the pages, the figures, the summary and the commands, also those that no test log brings up.
"""

import ast
import json
import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
CODE = ROOT / "taskvine_report"
WORDS = re.compile(
    r"\b(likely|unlikely|probabl[ey]|perhaps|maybe|might|could(?! not)|would|should|because|causes?|caused|causing"
    r"|therefore|hence|due to|thus|seems?|suggests?|expect\w*|estimate\w*|blame|fault|"
    r"wrong|problems?|bad|worse|worst|poor|too (?:many|few|much|little|large|big|small|slow|long|early|late)"
    r"|enough|wast\w*|slow|slower|slowest|slowly|slowness|(?<!how )fast|faster|quick\w*|healthy|"
    r"good|better|best|useful|useless|serious|severe|unusual|abnormal|strange|surpris\w*|why|kicked|hurts?|loss|losses|network|firewall)\b",
    re.I,
)
# once, in the explanation of the findings
WHY = "The log does not say why something happened, and this report does not say it either."
# Names of values, which style.json and names.js turn into words, and patterns for texts of the log
VALUES = {"too slow", "bad message", "temporarily unavailable|Too many open|Cannot allocate|[Ff]ork"}


def in_python(path):
    tree = ast.parse(path.read_text())
    notes = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef))
        and node.body
        and isinstance(node.body[0], ast.Expr)
    }
    # The first line of a rule is on the page
    if path.name == "rules.py":
        yield from (
            ast.get_docstring(node)
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.decorator_list
        )
    yield from (
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in notes
    )


def in_javascript(path):
    plain, code = re.compile(r'"((?:[^"\\]|\\.)*)"|`((?:[^`\\]|\\.)*)`'), re.compile(r"\$\{([^{}]*)\}")
    for line in path.read_text().splitlines():
        line = re.sub(r"(^|\s)//.*", "", line)
        # The code inside of a text is taken out from the inside to the outside, and the texts in it are read alone
        while inside := code.search(line):
            yield from (a or b for a, b in plain.findall(inside[1]))
            line = line[: inside.start()] + " " + line[inside.end() :]
        yield from (a or b for a, b in plain.findall(line))


FILES = [
    p
    for p in sorted(CODE.rglob("*"))
    if p.suffix in (".py", ".js") and not {"vendor", "grammar", "__pycache__"} & set(p.parts) and p.name != "schema.py"
]


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(CODE)))
def test_no_text_guesses_or_judges(path):
    texts = [
        text
        for text in (in_python if path.suffix == ".py" else in_javascript)(path)
        if " " in text.strip() and text not in VALUES and text != WHY
    ]
    found = [(m[0], text[max(0, m.start() - 60) : m.end() + 40]) for text in texts for m in WORDS.finditer(text)]
    # The name of a value and of a series, in the explanation of a table
    if path.name in ("load.py", "whole_run.py", "conclusions.py"):
        found = [f for f in found if not re.search(r"\buseful\b(?: for|, lost)|\bdoes not say why\b", f[1])]
    assert not found


def test_names_and_reasons_do_not_judge():
    from taskvine_report.facts.schema import REASONS

    names = json.loads((CODE / "style.json").read_text())["names"]
    texts = [
        *REASONS.values(),
        *(name for of in names.values() for name, *_ in of.values()),
        *(ROOT / "README.md").read_text().splitlines(),
    ]
    assert [text for text in texts if WORDS.search(text)] == []


def test_the_help_says_once_that_the_log_gives_no_reasons():
    pages = "".join(p.read_text() for p in (CODE / "web").rglob("*.js"))
    assert pages.count(WHY) == 1 and len(re.findall(r"does not say why", pages)) == 1


# Names that a thing had before, and the one from docs/pages.md that it has now
OLD_WORDS = {
    r"\bwithout success\b": "failed",
    r"\bno result taken\b": "result not retrieved",
    r"\bnot begun\b": "not started",
    r"\bwaiting for the manager\b": "waiting retrieval",
    r"\bgiven back by\b": "forsaken by",
    r"\bworker (?:was )?gone\b": "worker disconnected",
    r"\bno task asked for\b": "replication",
    r"\bstatus not 0\b": "nonzero exit code",
    r"\bchain of steps\b": "critical path",
    r"\bwindows?\b": "time range",
    r"\bchosen time\b(?! range)": "time range",
    r"\bbuckets?\b": "step",
    r"\btaken back\b": "result not retrieved",
    r"\b(?:had|has|have) no result\b(?! taken)": "result not retrieved",
    r"\bin the middle\b": "median",
    r"\bno end in the log\b": "not finished",
    r"\bjoined\b": "connected",
    r"\bwithout a task\b": "replication copy",
    r"\blost (?:core time|attempts?)\b": "failed",
}
# Names in the code and in the tables, which no page shows
KEYS = {"figure results notes window", "worker joined", "end in lost attempts"}


def old_words(text):
    return [f"{text[:80]!r} should say {new}" for old, new in OLD_WORDS.items() if re.search(old, text, re.I)]


PAGES = [p for p in FILES if p.parent.name in ("web", "views", "core", "marks", "figures", "insights")]
PAGES += [CODE / name for name in ("summary.py", "compare.py", "export.py")]


@pytest.mark.parametrize("path", dict.fromkeys(PAGES), ids=lambda p: str(p.relative_to(CODE)))
def test_one_thing_has_one_name(path):
    texts = (in_python if path.suffix == ".py" else in_javascript)(path)
    assert not [found for text in texts if " " in text.strip() and text not in KEYS for found in old_words(text)]


def test_names_of_values_have_one_name():
    names = json.loads((CODE / "style.json").read_text())["names"]
    labels = [look[0] for group in names.values() for look in group.values()]
    assert not [found for label in labels for found in old_words(label)]
