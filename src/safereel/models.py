"""Typed response models for the SafeReel API.

All models are immutable dataclasses. Parsing is forward-compatible: unknown
response fields are ignored, and missing optional fields fall back to
``None``/defaults, so new server-side fields never break this SDK.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

__all__ = ["CheckResult", "VideoSubmission", "VideoJob", "ServiceStatus"]


def _opt_str(data: Dict[str, Any], key: str) -> Optional[str]:
    value = data.get(key)
    return value if isinstance(value, str) else None


def _opt_float(data: Dict[str, Any], key: str) -> Optional[float]:
    value = data.get(key)
    return float(value) if isinstance(value, (int, float)) else None


@dataclass(frozen=True)
class CheckResult:
    """Result of a synchronous image check (``POST /v1/check``)."""

    id: str
    verdict: str  # "clean" | "nsfw"
    confidence: float
    model: str
    cached: bool
    processing_ms: int

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CheckResult":
        return cls(
            id=str(data.get("id", "")),
            verdict=str(data.get("verdict", "")),
            confidence=float(data.get("confidence", 0.0)),
            model=str(data.get("model", "")),
            cached=bool(data.get("cached", False)),
            processing_ms=int(data.get("processing_ms", 0)),
        )


@dataclass(frozen=True)
class VideoSubmission:
    """Acceptance of an async video scan (``POST /v1/videos``, HTTP 202).

    ``webhook_secret`` is only present when a ``webhook_url`` was supplied;
    store it — it is needed to verify webhook signatures and is shown once.
    """

    id: str
    status: str
    webhook_secret: Optional[str]

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "VideoSubmission":
        return cls(
            id=str(data.get("id", "")),
            status=str(data.get("status", "")),
            webhook_secret=_opt_str(data, "webhook_secret"),
        )


@dataclass(frozen=True)
class VideoJob:
    """State of a video scan job (``GET /v1/videos/{id}`` and webhook payloads).

    ``status`` is one of ``"queued"``, ``"processing"``, ``"done"``,
    ``"failed"``. ``verdict`` is ``None`` until the job is done; ``error`` is
    set only when the job failed.
    """

    id: str
    status: str
    verdict: Optional[str]
    frames: int
    flagged: int
    duration_s: Optional[float]
    error: Optional[str]

    @property
    def done(self) -> bool:
        """Whether the job reached a terminal state (``done`` or ``failed``)."""
        return self.status in ("done", "failed")

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "VideoJob":
        return cls(
            id=str(data.get("id", "")),
            status=str(data.get("status", "")),
            verdict=_opt_str(data, "verdict"),
            frames=int(data.get("frames", 0)),
            flagged=int(data.get("flagged", 0)),
            duration_s=_opt_float(data, "duration_s"),
            error=_opt_str(data, "error"),
        )


@dataclass(frozen=True)
class ServiceStatus:
    """Public service status (``GET /v1/status``, no auth required)."""

    status: str
    load: str  # "normal" | "elevated" | "unavailable" | "starting"
    version: str
    uptime_s: float

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ServiceStatus":
        return cls(
            status=str(data.get("status", "")),
            load=str(data.get("load", "")),
            version=str(data.get("version", "")),
            uptime_s=float(data.get("uptime_s", 0.0)),
        )
