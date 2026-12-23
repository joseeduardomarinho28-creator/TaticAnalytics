"""Simulate another run replacing a camera report right after it is read for the first time."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest import mock


@contextmanager
def replaced_after_first_read(report: Path, text: str) -> Iterator[None]:
    read_bytes, read_text = Path.read_bytes, Path.read_text
    pending = [text]

    def swapping(read):
        def wrapper(path, *args, **kwargs):
            content = read(path, *args, **kwargs)
            if path.name == report.name and pending:
                report.write_text(pending.pop(), encoding="utf-8")
            return content

        return wrapper

    with (
        mock.patch.object(Path, "read_bytes", swapping(read_bytes)),
        mock.patch.object(Path, "read_text", swapping(read_text)),
    ):
        yield
