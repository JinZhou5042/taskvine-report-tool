"""Shows what stands out in a TaskVine run, from its debug log alone."""

import os

# Polars reads this when it is loaded.  Memory that a stage of a parse has given back is kept for a minute, since the
# next stage asks for as much
os.environ.setdefault("_RJEM_MALLOC_CONF", "dirty_decay_ms:60000,muzzy_decay_ms:-1")

__version__ = "2027.1.4"  # the only place with the version, pyproject.toml and the conda recipe read it here
