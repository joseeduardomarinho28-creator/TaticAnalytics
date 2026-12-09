"""Run the end-to-end CV pipeline locally or on Kaggle GPU with batch checkpoints (TA-63).

Thin entrypoint over ``src/pipeline.py`` so notebooks and batch jobs invoke one
documented command that auto-selects GPU, checkpoints batches, supports
``--resume``, exports contract-v1 ``tracking.json``, and validates the output.
"""

from __future__ import annotations

import sys
from pathlib import Path

_SRC_DIR = str(Path(__file__).resolve().parents[1] / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from pipeline_cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
