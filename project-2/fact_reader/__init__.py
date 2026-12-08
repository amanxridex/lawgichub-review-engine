"""Project 2: Fact reader and deterministic draft checker (Python 3.11 stdlib-first)."""
from __future__ import annotations

from .checker import check

__all__ = ["check", "read"]


def read(file):  # pragma: no cover - wired once Part 1 reader module is added
    from .reader import read as _read

    return _read(file)
