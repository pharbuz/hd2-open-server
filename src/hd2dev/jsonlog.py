"""Structured (JSON lines) logging for the dev harness."""

from __future__ import annotations

import logging
from typing import TextIO

from hd2server import jsonlog
from hd2server.jsonlog import JsonFormatter

__all__ = ["JsonFormatter", "configure"]


def configure(level: int = logging.INFO, stream: TextIO | None = None) -> None:
    """Route the ``hd2dev`` logger tree to ``stream`` (stderr) as JSON lines."""
    jsonlog.configure("hd2dev", level, stream)
