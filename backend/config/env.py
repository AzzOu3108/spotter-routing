"""Small, pure helpers for reading typed settings from environment variables.

Kept separate from settings.py so the parsing rules can be unit-tested.
"""

from collections.abc import Mapping

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}


def env_str(env: Mapping[str, str], name: str, default: str = "") -> str:
    """Return the trimmed value, or ``default`` when the variable is unset or blank."""
    value = env.get(name, "").strip()
    return value or default


def env_bool(env: Mapping[str, str], name: str, default: bool) -> bool:
    """Parse a boolean flag. Unknown values raise instead of silently becoming False."""
    raw = env.get(name, "").strip().lower()
    if not raw:
        return default
    if raw in _TRUE:
        return True
    if raw in _FALSE:
        return False
    raise ValueError(f"{name} must be one of {sorted(_TRUE | _FALSE)}, got {raw!r}")


def env_list(env: Mapping[str, str], name: str, default: list[str]) -> list[str]:
    """Parse a comma-separated list, trimming spaces and dropping empty items."""
    raw = env.get(name, "")
    items = [item.strip() for item in raw.split(",") if item.strip()]
    return items or list(default)


def env_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc
