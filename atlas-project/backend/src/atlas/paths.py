"""Shared paths for repository data used by the API and exercises."""

import os
from pathlib import Path

_REPOSITORY_DATA_DIR = Path(__file__).resolve().parents[3] / "data"
DATA_DIR = Path(os.getenv("ATLAS_DATA_DIR", _REPOSITORY_DATA_DIR)).resolve()
