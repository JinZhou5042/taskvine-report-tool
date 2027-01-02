"""The colours of style.json as they are seen.

style.json says for some of them how much of the colour there is, and the rest is the card behind it.  They are mixed
here once, for the pages, the painted timeline and the figures.  So all of them show the same colour, and no line of a
grid shines through it.
"""

import json

WORDS = ("#ffffff", "#0f1113")  # for words on a filled mark


def read_style(text):
    """What style.json has, with its colours as they are seen."""
    style = json.loads(text)
    for name, part in style.pop("opacity", {}).items():
        style["colour"][name] = {
            mode: mix(colour, style["colour"]["card"][mode], part) for mode, colour in style["colour"][name].items()
        }
    return style


def parts(colour):
    return [int(colour[n : n + 2], 16) for n in (1, 3, 5)]


def mix(colour, ground, part):
    return "#" + "".join(f"{round(part * c + (1 - part) * g):02x}" for c, g in zip(parts(colour), parts(ground)))


def contrast(one, two):
    """How far two colours are apart in lightness, from 1 to 21, as the WCAG says."""
    light = lambda c: c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    dark, bright = sorted(
        sum(w * light(c / 255) for w, c in zip((0.2126, 0.7152, 0.0722), parts(colour))) for colour in (one, two)
    )
    return (bright + 0.05) / (dark + 0.05)


def words_on(colour):
    """White or nearly black, the one that is easier to read on this colour."""
    return max(WORDS, key=lambda words: contrast(words, colour))
