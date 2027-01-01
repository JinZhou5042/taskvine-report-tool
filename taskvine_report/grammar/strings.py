"""The words that the scanner found, as a column of text."""

import numpy as np
import polars as pl

from ..compiled import native


def text_column(data, stops):
    """The words that stand one after the other in data, up to these places, as a column of text."""
    stops = np.asarray(stops, np.int64)
    if native is None:
        starts = np.append(0, stops[:-1]).tolist()
        return pl.Series(
            [data[start:stop].decode("utf-8", "replace") for start, stop in zip(starts, stops.tolist())],
            dtype=pl.String,
        )
    odd = np.flatnonzero(np.frombuffer(data, np.uint8) >= 128) if not data.isascii() else ()
    if len(odd):  # only these words can hold bytes that are no text
        parts, at, more = [], 0, np.zeros(len(stops), np.int64)
        for n in np.unique(np.searchsorted(stops, odd, side="right")).tolist():
            start, stop = int(stops[n - 1]) if n else 0, int(stops[n])
            word = data[start:stop].decode("utf-8", "replace").encode()
            parts += [data[at:start], word]
            at, more[n] = stop, len(word) - (stop - start)
        data, stops = b"".join([*parts, data[at:]]), stops + np.cumsum(more)
    return pl.Series(native.Texts(data, np.append(0, stops)))
