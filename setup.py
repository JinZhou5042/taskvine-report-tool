"""Only the parts in C stand here, everything else is in pyproject.toml.

They are optional.  Without a C compiler the package is installed all the same, and Python reads the logs and does the
rest.
"""

import hashlib
from glob import glob
from pathlib import Path

from setuptools import Extension, setup

SCANNER = "taskvine_report/grammar/c"
ROWS = "taskvine_report/_rows.c"
TEXT = b"".join(Path(path).read_bytes() for path in [*sorted(glob(f"{SCANNER}/*.[ch]")), ROWS])
PARTS = [
    Extension("taskvine_report.grammar._scan", sorted(glob(f"{SCANNER}/*.c")), depends=sorted(glob(f"{SCANNER}/*.h"))),
    Extension("taskvine_report._rows", [ROWS]),
]
for part in PARTS:
    part.optional = True
    part.extra_compile_args = ["-O3"]
    # store.py asks for this, so that a log is parsed again after a change in C
    part.define_macros = [("SOURCE_HASH", f'"{hashlib.sha256(TEXT).hexdigest()[:12]}"')]

setup(ext_modules=PARTS)
