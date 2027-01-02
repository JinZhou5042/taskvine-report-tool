"""The loops in C, for work in which a row needs the result of the row before it.

native is None without a compiler, and whoever uses it does the same work in another way then.
"""

try:
    from . import _rows as native
except ImportError:
    native = None

__all__ = ["native"]
