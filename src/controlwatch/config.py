"""Central configuration. Every value can be overridden with an environment variable."""
from __future__ import annotations

import os
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.getenv("CW_DATA_DIR", ROOT / "data"))
DB_PATH = Path(os.getenv("CW_DB_PATH", DATA_DIR / "controlwatch.duckdb"))
EXPORT_DIR = Path(os.getenv("CW_EXPORT_DIR", DATA_DIR / "exports"))
EVIDENCE_DIR = Path(os.getenv("CW_EVIDENCE_DIR", ROOT / "evidence"))

# The "business date" the controls are tested as of. Fixed by default so results are reproducible.
AS_OF = date.fromisoformat(os.getenv("CW_AS_OF", "2026-11-30"))
SEED = int(os.getenv("CW_SEED", "42"))

# Optional LLM drafting of audit issues. Without ANTHROPIC_API_KEY a deterministic template is used.
LLM_MODEL = os.getenv("CW_LLM_MODEL", "claude-sonnet-5-6")
USE_LLM = os.getenv("CW_USE_LLM", "1") == "1"
