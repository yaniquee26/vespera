"""Times as people read them. The database keeps ISO times in UTC."""

from datetime import UTC, datetime


def readable_time(stamp: str, *, with_offset: bool = False) -> str:
    """A stored ISO time (UTC) as this computer's local time: 2026-12-04 16:55.

    With the offset, for files read elsewhere: 2026-12-04 16:55 (UTC+02:00).
    """
    try:
        moment = datetime.fromisoformat(stamp)
    except ValueError:
        return stamp[:16].replace("T", " ")
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    local = moment.astimezone()
    text = local.strftime("%Y-%m-%d %H:%M")
    if not with_offset:
        return text
    offset = local.strftime("%z")  # +0200
    return f"{text} (UTC{offset[:3]}:{offset[3:]})"
