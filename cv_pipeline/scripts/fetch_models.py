"""Download development detector weights outside the repository and verify them."""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
import urllib.request
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from _inputs import check_file, load_manifest, sha256_file

ENV_VAR = "TATIC_MODELS_DIR"
USER_AGENT = "taticanalytics-fetch-models"


def default_models_dir() -> Path:
    return Path.home() / ".taticanalytics" / "models"


def resolve_models_dir(argument: str | None, environ=None) -> Path:
    """Argument wins, then TATIC_MODELS_DIR, then ~/.taticanalytics/models."""
    environ = os.environ if environ is None else environ
    chosen = argument or environ.get(ENV_VAR)
    return Path(chosen).expanduser() if chosen else default_models_dir()


def urllib_download(url: str, destination: Path) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response, destination.open("wb") as out:
        while chunk := response.read(1024 * 1024):
            out.write(chunk)


def fetch_model(
    spec: dict,
    models_dir: Path,
    *,
    verify_only: bool = False,
    downloader: Callable[[str, Path], None] = urllib_download,
) -> tuple[Path, str]:
    """Ensure the weight is present with the expected hash.

    Returns (path, status) with status "present" or "downloaded". Raises ValueError on
    any mismatch; a file that fails verification is never left at the final path
    when it was produced by this call.
    """
    target = models_dir / spec["filename"]
    if target.is_file():
        problem = check_file(target, spec["sha256"])
        if problem is None:
            return target, "present"
        if verify_only:
            raise ValueError(problem)
        # Existing file is wrong: replace it only after a verified download succeeds.
    elif verify_only:
        raise ValueError(f"file not found: {target}")

    models_dir.mkdir(parents=True, exist_ok=True)
    handle, temporary_name = tempfile.mkstemp(dir=models_dir, prefix=".download-", suffix=".part")
    os.close(handle)
    temporary = Path(temporary_name)
    try:
        downloader(spec["url"], temporary)
        actual = sha256_file(temporary)
        if actual != spec["sha256"]:
            raise ValueError(
                f"SHA-256 mismatch for download of {spec['url']}: "
                f"expected {spec['sha256']}, found {actual}; nothing was installed"
            )
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return target, "downloaded"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--models-dir",
        help=f"Destination folder (env {ENV_VAR}; default ~/.taticanalytics/models)",
    )
    parser.add_argument("--model", default="yolo26n", help="Key in docs/inputs.json weights")
    parser.add_argument("--verify-only", action="store_true", help="Check hash; never download")
    args = parser.parse_args(argv)

    weights = load_manifest()["weights"]
    if args.model not in weights:
        print(f"Unknown model {args.model!r}; available: {', '.join(weights)}", file=sys.stderr)
        return 2
    models_dir = resolve_models_dir(args.models_dir)
    try:
        path, status = fetch_model(weights[args.model], models_dir, verify_only=args.verify_only)
    except (ValueError, OSError) as error:
        print(f"FAILED: {error}", file=sys.stderr)
        return 1
    print(f"OK ({status}): {path}\nSHA-256: {weights[args.model]['sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
