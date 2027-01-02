"""A sheet of paper with places in points from its upper left corner, on which the charts draw.

It keeps what was drawn until the sheet is complete, since the height of a figure is only known then.  matplotlib is
loaded here and only when a figure is made, because loading it takes a second.
"""

import contextlib
import functools
import io
import logging
import os
import warnings

import matplotlib
import numpy as np
from matplotlib import font_manager
from matplotlib.backends.backend_agg import FigureCanvasAgg, RendererAgg
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import PathPatch, Rectangle
from matplotlib.path import Path

from . import look

FINE = 8  # text is measured this much larger, so that a rounded width does no harm
KINDS = {"pdf": "application/pdf", "svg": "image/svg+xml", "png": "image/png"}


@functools.cache
def fonts():
    """The fonts of this machine that are used, the best one first.

    The list that matplotlib keeps can be older than the fonts.
    """
    known = lambda: set(font_manager.fontManager.get_font_names())
    if not known() & set(look.FONTS[:-1]):
        for path in font_manager.findSystemFonts():
            if os.path.basename(path).lower().startswith(look.FONT_FILES) and path.lower().endswith((".ttf", ".ttc")):
                with contextlib.suppress(Exception):  # a file that is no font
                    font_manager.fontManager.addfont(path)
    return [f for f in look.FONTS + look.MORE_FONTS if f in known()]


def settings():
    """Text stays text with its font in the file, never Type 3, and the same figure is always the same file."""
    return {
        **matplotlib.rcParamsDefault,
        "font.family": fonts(),
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "svg.fonttype": "none",
        "svg.hashsalt": "taskvine",
        "hatch.linewidth": look.STYLE["print"]["width"],
        "path.simplify": False,
        "axes.unicode_minus": False,
        "image.composite_image": False,
        "text.hinting": "none",
        "text.hinting_factor": 1,
    }


@contextlib.contextmanager
def ready():
    """The settings for everything that has to do with one figure, and a list of what matplotlib complains about."""
    said = []
    logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
    with warnings.catch_warnings(record=True) as found:
        warnings.simplefilter("always")
        old = {k: v for k, v in matplotlib.rcParams.items() if k != "backend"}
        try:
            matplotlib.rcParams.update({k: v for k, v in settings().items() if k in old})
            yield said
        finally:
            matplotlib.rcParams.update(old)
            missing = [w for w in found if "missing from font" in str(w.message)]
            if missing:
                said.append("This machine has no font for some letters in the figure, so it shows boxes for them")


class Canvas:
    def __init__(self, width, dpi):
        self.width, self.dpi, self.height = width * 72, dpi, 0.0  # points
        self.marks, self.texts = [], []
        self.renderer = RendererAgg(10, 10, 72 * FINE)

    def measure(self, text, size=look.TEXT, bold=False):
        """The width of a text in points."""
        font = font_manager.FontProperties(size=size, weight="bold" if bold else "normal")
        return self.renderer.get_text_width_height_descent(text, font, False)[0] / FINE

    def cuts_words(self):
        """Whether some words go over the edge of the sheet."""
        return any(left < -0.5 or right > self.width + 0.5 for left, _, right, *_ in self.texts)

    # ------------------------------------------------------------------------------------------------------- marks

    def text(self, x, y, text, anchor="start", size=look.TEXT, bold=False, colour="text", halo=False):
        """A line of text with its base at y.  halo puts it on white, for a text above marks."""
        wide = self.measure(text, size, bold)
        left = x - {"start": 0, "middle": wide / 2, "end": wide}[anchor]
        self.texts.append((left, y - 0.74 * size, left + wide, y + 0.2 * size, size, text))
        if halo:
            self.rects([(left - 1, y - 0.8 * size, wide + 2, size * 1.05)], "card")
        self.marks.append(("text", left, y, text, size, bold, colour))
        return wide

    def shape(self, points, codes, colour, hatched=False, texture=None, clip=None, opacity=1):
        """A filled outline.  hatched has stripes in its colour instead of a fill."""
        self.marks.append(
            (
                "shape",
                points,
                codes,
                colour,
                hatched,
                look.texture(colour) if texture is None else texture,
                clip,
                opacity,
            )
        )

    def rects(self, all_, colour, hatched=False, texture=None, clip=None):
        """Rectangles as (x, y, width, height), all as one shape."""
        if len(all_):
            points = np.array(
                [[(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)] for x, y, w, h in all_], float
            ).reshape(-1, 2)
            self.shape(
                points,
                np.tile([Path.MOVETO, Path.LINETO, Path.LINETO, Path.LINETO, Path.CLOSEPOLY], len(all_)),
                colour,
                hatched,
                texture,
                clip,
            )

    def polygon(self, points, colour, texture=None, clip=None, hatched=False, opacity=1):
        self.shape(
            np.array([*points, points[0]], float),
            [Path.MOVETO] + [Path.LINETO] * (len(points) - 1) + [Path.CLOSEPOLY],
            colour,
            hatched,
            texture,
            clip,
            opacity,
        )

    def line(self, points, colour="text", width=look.LINE, dash=None, clip=None):
        self.marks.append(("line", np.array(points, float), colour, width, dash, clip))

    def curve(self, points, colour, width):
        """A band along points of cubic curves."""
        self.marks.append(("curve", np.array(points, float), colour, width))

    def dots(self, x, y, colour, marker, size, hollow=False, clip=None):
        """Many small marks.  When there are thousands they are a picture, else the file would be large and slow."""
        self.marks.append(("dots", np.asarray(x), np.asarray(y), colour, marker, size, hollow, clip))

    def image(self, colours, x, y, width, height):
        """Pixels with a colour for each, the first line at the top.

        Every program shows them as they are, without smoothing.
        """
        self.marks.append(("image", colours, x, y, width, height))

    def pixels(self, points):
        """How many pixels a length has in a picture."""
        return max(1, round(points * self.dpi / 72))

    # -------------------------------------------------------------------------------------------------------- file

    def save(self, kind, title, about=""):
        """The bytes of the file.  about says in the file itself which run and which part of it the figure shows."""
        height = np.ceil(self.height * self.dpi / 72) * 72 / self.dpi
        figure = Figure(figsize=(self.width / 72, height / 72), facecolor="white")
        FigureCanvasAgg(figure)
        axes = figure.add_axes((0, 0, 1, 1), xlim=(0, self.width), ylim=(height, 0))
        axes.set_axis_off()
        for order, (what, *values) in enumerate(self.marks):
            for artist in getattr(self, f"make_{what}")(axes, *values):
                artist.set_zorder(order)
        out, more = (
            io.BytesIO(),
            {
                "pdf": {"Subject": about, "Creator": "TaskVine Report Tool", "Producer": None, "CreationDate": None},
                "svg": {"Description": about, "Date": None},
                "png": {"Description": about, "Software": None},
            }[kind],
        )
        figure.savefig(
            out,
            format=kind,
            dpi=self.dpi,
            metadata={"Title": title, **{name: text for name, text in more.items() if text != ""}},
        )
        return out.getvalue()

    def clipped(self, axes, artist, clip):
        if clip:
            artist.set_clip_path(Rectangle(clip[:2], *clip[2:], transform=axes.transData))
        else:
            artist.set_clip_on(False)
        return [artist]

    def make_text(self, axes, x, y, text, size, bold, colour):
        return [
            axes.text(
                x,
                y,
                text,
                size=size,
                weight="bold" if bold else "normal",
                color=look.rgb(colour),
                va="baseline",
                ha="left",
                parse_math=False,
                clip_on=False,
            )
        ]

    def make_shape(self, axes, points, codes, colour, hatched, texture, clip, opacity):
        ink, path = look.rgb(colour), Path(points, codes)
        if hatched:  # stripes in the colour, which no filled mark has
            patch = PathPatch(
                path, facecolor="white", edgecolor=ink, hatch="/" * (look.STRIPES // 3), linewidth=0
            )  # closer, since a small mark would look empty
            frame = PathPatch(path, facecolor="none", edgecolor=ink, linewidth=look.HAIR)
            axes.add_patch(patch), axes.add_patch(frame)
            return self.clipped(axes, patch, clip) + self.clipped(axes, frame, clip)
        patch = PathPatch(
            path,
            facecolor=ink,
            edgecolor=look.stripe(colour) if texture else "none",
            hatch=texture * (look.STRIPES // 6) if texture else None,
            linewidth=0,
            alpha=opacity,
        )
        axes.add_patch(patch)
        return self.clipped(axes, patch, clip)

    def make_line(self, axes, points, colour, width, dash, clip):
        line = Line2D(
            *points.T,
            color=look.rgb(colour),
            linewidth=width,
            linestyle=(0, dash) if dash else "-",
            solid_joinstyle="miter",
            solid_capstyle="butt",
            dash_capstyle="butt",
        )
        axes.add_line(line)
        return self.clipped(axes, line, clip)

    def make_curve(self, axes, points, colour, width):
        patch = PathPatch(
            Path(points, [Path.MOVETO] + [Path.CURVE4] * (len(points) - 1)),
            facecolor="none",
            edgecolor=look.rgb(colour),
            linewidth=width,
            capstyle="butt",
        )
        axes.add_patch(patch)
        return self.clipped(axes, patch, None)

    def make_dots(self, axes, x, y, colour, marker, size, hollow, clip):
        ink = look.rgb(colour)
        dots = Line2D(
            x,
            y,
            linestyle="none",
            marker=marker,
            markersize=size,
            markerfacecolor="none" if hollow else ink,
            markeredgecolor=ink,
            markeredgewidth=0.5 if hollow or marker in "x+" else 0,
            rasterized=len(x) > 5000,
        )
        axes.add_line(dots)
        return self.clipped(axes, dots, clip)

    def make_image(self, axes, colours, x, y, width, height):
        # The limits of the plot are set again, since a picture changes them
        found = axes.imshow(
            colours, extent=(x, x + width, y + height, y), interpolation="none", aspect="auto", origin="upper"
        )
        axes.set(xlim=(0, self.width), ylim=(axes.figure.get_figheight() * 72, 0))
        return self.clipped(axes, found, None)
