"""Download development detector weights outside the repository and verify them."""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from _inputs import check_file, load_manifest

ENV_VAR = "TATIC_MODELS_DIR"
USER_AGENT = "taticanalytics-fetch-models"
SOCKET_TIMEOUT_SECONDS = 30
TOTAL_TIMEOUT_SECONDS = 600
SIZE_MARGIN = 1.1  # allowed bytes = expected size * margin


def default_models_dir() -> Path:
    return Path.home() / ".taticanalytics" / "models"


def resolve_models_dir(argument: str | None, environ=None) -> Path:
    """Argument wins, then TATIC_MODELS_DIR, then ~/.taticanalytics/models."""
    environ = os.environ if environ is None else environ
    chosen = argument or environ.get(ENV_VAR)
    return Path(chosen).expanduser() if chosen else default_models_dir()


class HttpsOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Follow redirects only to HTTPS URLs (the default handler also allows HTTP/FTP)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith("https://"):
            raise urllib.error.URLError(f"refusing non-HTTPS redirect to {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def max_download_bytes(size_bytes: int) -> int:
    return int(size_bytes * SIZE_MARGIN)


def urllib_download(
    url: str,
    destination: Path,
    max_bytes: int,
    *,
    opener=None,
    total_timeout: float = TOTAL_TIMEOUT_SECONDS,
    clock: Callable[[], float] = time.monotonic,
) -> None:
    """Stream url to destination over HTTPS with byte and total-time limits."""
    if not url.lower().startswith("https://"):
        raise ValueError(f"refusing non-HTTPS URL: {url}")
    opener = opener or urllib.request.build_opener(HttpsOnlyRedirectHandler)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    deadline = clock() + total_timeout
    received = 0
    with opener.open(request, timeout=SOCKET_TIMEOUT_SECONDS) as response:
        declared = response.headers.get("Content-Length")
        if declared is not None and declared.isdigit() and int(declared) > max_bytes:
            raise ValueError(f"declared size {declared} exceeds the limit of {max_bytes} bytes")
        with destination.open("wb") as out:
            while chunk := response.read(1024 * 1024):
                received += len(chunk)
                if received > max_bytes:
                    raise ValueError(f"download exceeded the limit of {max_bytes} bytes")
                if clock() > deadline:
                    raise ValueError(f"download exceeded the total time of {total_timeout:g} s")
                out.write(chunk)


def fetch_model(
    spec: dict,
    models_dir: Path,
    *,
    verify_only: bool = False,
    downloader: Callable[[str, Path, int], None] = urllib_download,
) -> tuple[Path, str]:
    """Ensure the weight is present with the expected hash.

    Returns (path, status) with status "present" or "downloaded". Raises ValueError on
    any mismatch; a file that fails verification is never left at the final path
    when it was produced by this call.
    """
    target = models_dir / spec["filename"]
    if target.is_file():
        problem = check_file(target, spec["sha256"], spec["size_bytes"])
        if problem is None:
            return target, "present"
        if verify_only:
            raise ValueError(problem)
        # Existing file is wrong: replace it only after a verified download succeeds.
    elif verify_only:
        raise ValueError(f"file not found: {target}")

    models_dir.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        handle, temporary_name = tempfile.mkstemp(
            dir=models_dir, prefix=".download-", suffix=".part"
        )
        temporary = Path(temporary_name)
        os.close(handle)
        downloader(spec["url"], temporary, max_download_bytes(spec["size_bytes"]))
        problem = check_file(temporary, spec["sha256"], spec["size_bytes"])
        if problem:
            raise ValueError(
                f"download of {spec['url']} rejected, nothing was installed: {problem}"
            )
        os.replace(temporary, target)
    finally:
        if temporary is not None:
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
