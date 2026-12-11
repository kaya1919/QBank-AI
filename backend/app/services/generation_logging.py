import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

GENERATION_LOG_DIR = Path(__file__).resolve().parents[2] / "question_banks_cbse" / "logs"
GENERATION_LOG_FILE = GENERATION_LOG_DIR / "generation_logs.jsonl"


def write_generation_log(entry: dict) -> None:
    """Append one generation attempt as a JSON Lines record without credentials."""
    record = {
        "log_id": str(uuid4()),
        "timestamp": datetime.now(UTC).isoformat(),
        **entry,
    }
    GENERATION_LOG_DIR.mkdir(parents=True, exist_ok=True)
    with GENERATION_LOG_FILE.open("a", encoding="utf-8") as log_file:
        log_file.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
