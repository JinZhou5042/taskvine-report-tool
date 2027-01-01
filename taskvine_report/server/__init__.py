"""The server of the pages.

It opens parsed logs and answers with plain values, and it draws nothing.  Figures for papers are made by a process of
their own.
"""

from .app import create_app, make_server

__all__ = ["create_app", "make_server"]
