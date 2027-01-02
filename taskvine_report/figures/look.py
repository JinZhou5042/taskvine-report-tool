"""Colours, words and textures of the figures.  They stand in style.json, which the pages read too."""

from ..formatting import STYLE

TEXT, SMALL = 7.0, 6.5  # points in print.  Nothing is smaller
LINE, HAIR = 1.0, 0.5  # points
FONTS = ("Arial", "Liberation Sans", "DejaVu Sans")  # the first one that is there, DejaVu Sans comes with matplotlib
MORE_FONTS = (
    "Noto Sans CJK SC",
    "Noto Sans CJK JP",
    "Source Han Sans SC",
    "WenQuanYi Zen Hei",
    "Microsoft YaHei",
    "PingFang SC",
    "Arial Unicode MS",
    "Droid Sans Fallback",
    "Droid Sans",
)  # for letters that these do not have
FONT_FILES = ("arial", "liberationsans-", "droidsansfallback", "notosanscjk")
# The same split of the idle cores in two figures, with the same whole
IDLE = "Idle cores by the state at that time, as part of all idle core time"
STRIPES = 12  # stripes of a texture in each inch across


def rgb(name):
    """The colour of a meaning as three numbers up to 1.  With @ and a part it is mixed with white, for steps of one
    colour, and
    with the name of a colour behind it, as in failed@0.5/idle, with that one.
    The red of failures is a bit darker than on the page, since a grey print could not tell it from the blue.
    """
    name, _, part = name.partition("@")
    part, _, ground = part.partition("/")
    value, dark, part = STYLE["colour"][name]["light"], STYLE["print"]["darker"].get(name, 1), float(part or 1)
    return tuple(
        part * dark * int(value[n : n + 2], 16) / 255 + (1 - part) * under
        for n, under in zip((1, 3, 5), rgb(ground) if ground else (1, 1, 1))
    )


def lightness(colour):
    """How light a colour is when a printer has only black, as in most programs."""
    return 0.299 * colour[0] + 0.587 * colour[1] + 0.114 * colour[2]


def texture(name):
    """The texture that tells a colour from the others in a grey print, one of / \\ x - | and nothing."""
    return STYLE["print"]["texture"].get(name.partition("@")[0], "")


def stripe(name):
    """The colour of the stripes on a filled mark."""
    return tuple(STYLE["print"]["stripe"] * c + (1 - STYLE["print"]["stripe"]) for c in rgb(name))


def words_and_colour(metric, series, fallback="neutral"):
    """The words and the colour of a line, and whether it has stripes instead of a fill, which tells two kinds of one
    colour apart.
    """
    label, colour, *look = STYLE["names"].get(metric, {}).get(series) or (series, fallback)
    return label, colour, "hatched" in look
