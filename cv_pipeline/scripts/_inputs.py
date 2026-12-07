"""Shared helpers for the development inputs manifest (docs/inputs.json)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

MANIFEST_PATH = Path(__file__).resolve().parents[1] / "docs" / "inputs.json"
CHUNK_BYTES = 1024 * 1024


def load_manifest(path: Path = MANIFEST_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256_file(path: Path, chunk_bytes: int = CHUNK_BYTES) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_bytes):
            digest.update(chunk)
    return digest.hexdigest()


def check_file(path: Path, sha256: str, size_bytes: int | None = None) -> str | None:
    """Return None when the file matches, otherwise a human-readable problem."""
    try:
        if not path.is_file():
            return f"file not found: {path}"
        if size_bytes is not None and path.stat().st_size != size_bytes:
            return f"size mismatch for {path}: expected {size_bytes}, found {path.stat().st_size}"
        actual = sha256_file(path)
    except OSError as error:
        return f"cannot read {path}: {error}"
    if actual != sha256:
        return f"SHA-256 mismatch for {path}: expected {sha256}, found {actual}"
    return None
