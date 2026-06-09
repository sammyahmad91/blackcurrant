"""Time helpers."""

from __future__ import annotations

from datetime import datetime, timezone


def now_utc() -> datetime:
    """Timezone-aware current UTC time."""
    return datetime.now(timezone.utc)
