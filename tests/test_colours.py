"""The colours of style.json can be seen, can be read on, and are not mistaken for each other.

The distances are those of OKLab times 100.  Eyes that see red or green badly are simulated as Machado, Oliveira and
Fernandes describe it, at full strength.
"""

import itertools
import json

import pytest

from taskvine_report.colours import contrast, mix, parts, read_style, words_on
from taskvine_report.figures import look
from taskvine_report.formatting import STYLE
from taskvine_report.server.app import style_sheet
from tests.test_web import ROOT

MODES = ("light", "dark")
EYES = {
    "normal": ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
    "red weak": ((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216), (-0.003882, -0.048116, 1.051998)),
    "green weak": ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413), (-0.011820, 0.042940, 0.968881)),
}
CONES = (
    (0.4122214708, 0.5363325363, 0.0514459929),
    (0.2119034982, 0.6806995451, 0.1073969566),
    (0.0883024619, 0.2817188376, 0.6299787005),
)
LAB = (
    (0.2104542553, 0.7936177850, -0.0040720468),
    (1.9779984951, -2.4285922050, 0.4505937099),
    (0.0259040371, 0.7827717662, -0.8086757660),
)
# The metrics whose colours lie on each other or side by side in one picture
TOGETHER = ("core_use", "core_states", "attempts_ended", "last_steps", "joins_leaves", "load", "phases", "machine_map")


def times(matrix, vector):
    return [sum(a * b for a, b in zip(row, vector)) for row in matrix]


def place(colour, eye):
    light = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in (p / 255 for p in parts(colour))]
    seen = [min(1, max(0, c)) for c in times(EYES[eye], light)]
    return [100 * c for c in times(LAB, [c ** (1 / 3) for c in times(CONES, seen)])]


def distance(one, two, eye):
    return sum((a - b) ** 2 for a, b in zip(place(one, eye), place(two, eye))) ** 0.5


def neighbours():
    """Pairs of colours in one picture that no stripes tell apart.  The limit is a dashed line and never an area."""
    for metric in TOGETHER:
        plain = {colour for _, colour, *look_ in STYLE["names"][metric].values() if not look_}
        yield from itertools.combinations(sorted(plain - {"limit"}), 2)


@pytest.mark.parametrize("mode", MODES)
def test_colours_beside_each_other_are_told_apart(mode):
    colours = {name: value[mode] for name, value in STYLE["colour"].items()}
    for one, two in set(neighbours()):
        assert distance(colours[one], colours[two], "normal") >= 10, (one, two)
        for eye in ("red weak", "green weak"):
            assert distance(colours[one], colours[two], eye) >= 5.9, (one, two, eye)


@pytest.mark.parametrize("mode", MODES)
def test_the_blue_is_no_other_colour(mode):
    """Success is not recovery, not a transfer and not a link, for every eye."""
    colours = {name: value[mode] for name, value in STYLE["colour"].items()}
    for other, least in (("recovery", 15), ("transfer", 12), ("focus", 10)):
        assert distance(colours["success"], colours[other], "normal") >= least, other
        assert all(distance(colours["success"], colours[other], eye) >= 8 for eye in EYES), other


def test_how_much_of_a_colour_there_is_stands_in_one_place():
    """The pages, the painted timeline and the figures take the mixed colour, and none of them mixes by itself."""
    raw = json.loads((ROOT / "taskvine_report" / "style.json").read_text())
    assert raw["colour"]["success"]["light"] == "#4682b4" and 0.5 < raw["opacity"]["success"] < 1
    for mode in MODES:
        mixed = mix(raw["colour"]["success"][mode], raw["colour"]["card"][mode], raw["opacity"]["success"])
        assert STYLE["colour"]["success"][mode] == mixed != raw["colour"]["success"][mode]
        assert f"--success:{mixed};" in style_sheet(STYLE)
    assert look.STYLE is STYLE
    assert "opacity" not in STYLE


def test_words_on_a_colour_can_be_read():
    """Words stand on the steps of the last chain."""
    for _, colour, *_ in STYLE["names"]["last_steps"].values():
        for mode in MODES:
            seen = STYLE["colour"][colour][mode]
            assert contrast(words_on(seen), seen) >= 4.5, (colour, mode)
    assert words_on(STYLE["colour"]["success"]["light"]) != "#ffffff"


def test_one_colour_has_one_meaning():
    """Amber is only for what waits for the manager, and no result taken has a colour that nothing else has."""
    said = {}
    for names in STYLE["names"].values():
        for words, colour, *_ in names.values():
            said.setdefault(colour, set()).add(words)
    assert all("waiting" in words.lower() for words in said["waiting"]), said["waiting"]
    assert all("no result taken" in words for words in said["cancelled"]), said["cancelled"]
    assert not any("no result taken" in words for colour in set(said) - {"cancelled"} for words in said[colour])


def test_colours_are_mixed_with_the_card():
    style = read_style(
        '{"opacity": {"a": 0.5}, '
        '"colour": {"card": {"light": "#ffffff"}, "a": {"light": "#000000"}, "b": {"light": "#123456"}}}'
    )
    assert style["colour"]["a"] == {"light": "#808080"} and style["colour"]["b"] == {"light": "#123456"}
