"""Verify the canonical development clip against docs/inputs.json (SHA-256 in blocks)."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from _inputs import check_file, load_manifest

ENV_VAR = "TATIC_CLIP_PATH"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clip", default="teste_partida", help="Key in docs/inputs.json clips")
    parser.add_argument("--path", help=f"Clip file (env {ENV_VAR})")
    args = parser.parse_args(argv)

    clips = load_manifest()["clips"]
    if args.clip not in clips:
        print(f"Unknown clip {args.clip!r}; available: {', '.join(clips)}", file=sys.stderr)
        return 2
    spec = clips[args.clip]
    chosen = args.path or os.environ.get(ENV_VAR)
    if not chosen:
        print(f"Pass --path or set {ENV_VAR}; expected: {spec['filename']}", file=sys.stderr)
        return 2
    path = Path(chosen).expanduser()
    problem = check_file(path, spec["sha256"], spec["size_bytes"])
    if problem:
        print(f"FAILED: {problem}", file=sys.stderr)
        return 1
    print(f"OK: {path}\nSHA-256: {spec['sha256']}\nSize: {spec['size_bytes']} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
