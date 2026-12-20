"""增量游标编解码。复合游标避免相同 updated_at 丢数据。"""

from __future__ import annotations

from datetime import datetime


def encode_cursor(*, record_id: int, updated_at: datetime | None = None) -> str:
    if updated_at is None:
        return str(record_id)
    return f"{updated_at.isoformat()}|{record_id}"


def decode_cursor(value: str | None) -> tuple[datetime | None, int]:
    raw = (value or "0").strip()
    if not raw or raw == "0":
        return None, 0
    if "|" not in raw:
        try:
            return None, int(raw)
        except ValueError:
            return None, 0
    ts, rid = raw.rsplit("|", 1)
    try:
        record_id = int(rid)
    except ValueError:
        record_id = 0
    try:
        updated_at = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        updated_at = None
    return updated_at, record_id
