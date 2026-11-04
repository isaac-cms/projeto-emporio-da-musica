import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:  # dotenv is optional
    pass

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
CONV_DIR = ROOT / "conversations"
TZ = ZoneInfo("America/Campo_Grande")  # store timezone (UTC-4)

MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini")
MAX_TOOL_ROUNDS = 6


def now() -> datetime:
    """Current time in the store's timezone; NOW_OVERRIDE freezes it for demos/tests."""
    override = os.getenv("NOW_OVERRIDE")
    if override:
        return datetime.fromisoformat(override).replace(tzinfo=TZ)
    return datetime.now(TZ)
