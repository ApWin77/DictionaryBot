from __future__ import annotations

from datetime import datetime, UTC
from zoneinfo import ZoneInfo


def user_local_date(user_tz: str) -> str:
    """Return today's date (YYYY-MM-DD) in the user's timezone."""
    now = datetime.now(UTC)
    local = now.astimezone(ZoneInfo(user_tz))
    return local.date().isoformat()
