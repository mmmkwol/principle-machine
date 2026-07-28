"""进程内结构化诊断记录，避免异常被静默吞掉。"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any

_MAX_DIAGNOSTICS = 200
_DIAGNOSTICS: list[dict[str, Any]] = []


def record_diagnostic(stage: str, error: BaseException, *, context: dict | None = None, fallback: str = "") -> dict:
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "stage": stage,
        "error_type": type(error).__name__,
        "message": str(error),
        "context": deepcopy(context or {}),
        "fallback": fallback,
    }
    _DIAGNOSTICS.append(entry)
    if len(_DIAGNOSTICS) > _MAX_DIAGNOSTICS:
        del _DIAGNOSTICS[:-100]
    return deepcopy(entry)


def get_diagnostics() -> list[dict[str, Any]]:
    return deepcopy(_DIAGNOSTICS)


def clear_diagnostics() -> None:
    _DIAGNOSTICS.clear()
