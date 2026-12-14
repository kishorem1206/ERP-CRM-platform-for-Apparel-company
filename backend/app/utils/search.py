"""Helpers for user-typed search text."""


def like_contains(text: str) -> str:
    """An ILIKE pattern matching `text` anywhere, with the user's own % and _
    taken literally (use with escape="\\\\")."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"
