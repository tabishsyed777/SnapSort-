"""Configuration and on-disk locations.

The index lives in ``~/Library/Application Support/SnapSort`` on macOS
(``$XDG_DATA_HOME/SnapSort`` elsewhere) exactly as specified. Tests and
development runs always point ``SNAPSORT_DATA_DIR`` at a throw-away directory so
the real user folder and real index are never touched.

No configuration here ever requires a network connection.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

APP_DIR_NAME = "SnapSort"

# Files SnapSort is allowed to touch must start with one of these prefixes.
SCREENSHOT_PREFIXES: tuple[str, ...] = ("Screenshot", "Screen Shot", "CleanShot")

IMAGE_EXTENSIONS: tuple[str, ...] = (".png", ".jpg", ".jpeg", ".heic", ".tiff", ".tif", ".webp")

#: Free plan organises (renames/OCRs) this many most-recent screenshots.
FREE_LIMIT = 50

DEFAULT_CONFIG: dict[str, Any] = {
    "watch_dir": None,          # None -> auto-detect macOS screenshot folder
    "port": 8765,
    "free_limit": FREE_LIMIT,
    "pro": False,
    "min_confidence": 0.60,
    "heading_lines": 12,
    "rename_max_words": 5,
    "rename_max_chars": 60,
    "ocr_engine": "auto",       # auto | vision | rapidocr | text (offline fixture sidecar)
    "ocr_max_dimension": 3000,  # downscale huge Retina captures before OCR
    "quiet_writes_seconds": 1.0,
    "settle_poll_seconds": 0.2,
    "max_wait_seconds": 60.0,
}


def expand(path: str | os.PathLike[str]) -> Path:
    """Expand ``~`` and environment variables, returning an absolute path."""
    return Path(os.path.expandvars(os.path.expanduser(str(path)))).resolve()


def support_dir() -> Path:
    """Return ``~/Library/Application Support/SnapSort`` (or the platform equivalent).

    ``SNAPSORT_DATA_DIR`` overrides this for tests, QA runs and development.
    """
    override = os.environ.get("SNAPSORT_DATA_DIR")
    if override:
        return expand(override)
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        xdg = os.environ.get("XDG_DATA_HOME")
        base = expand(xdg) if xdg else Path.home() / ".local" / "share"
    return base / APP_DIR_NAME


@dataclass(frozen=True)
class Config:
    """Resolved configuration for one SnapSort process."""

    data_dir: Path
    config_path: Path
    watch_dir: Path | None = None
    port: int = 8765
    free_limit: int = FREE_LIMIT
    pro: bool = False
    min_confidence: float = 0.60
    heading_lines: int = 12
    rename_max_words: int = 5
    rename_max_chars: int = 60
    ocr_engine: str = "auto"
    ocr_max_dimension: int = 3000
    quiet_writes_seconds: float = 1.0
    settle_poll_seconds: float = 0.2
    max_wait_seconds: float = 60.0

    # ----- derived paths -------------------------------------------------
    @property
    def db_path(self) -> Path:
        return self.data_dir / "index.sqlite3"

    @property
    def log_path(self) -> Path:
        return self.data_dir / "snapsort.log"

    @property
    def pid_path(self) -> Path:
        return self.data_dir / "snapsort.pid"

    @property
    def vision_helper(self) -> Path:
        return self.data_dir / "bin" / "snapsort-vision"

    def with_overrides(self, **kwargs: Any) -> "Config":
        """Return a copy with a few fields replaced (``None`` values are ignored)."""
        clean = {k: v for k, v in kwargs.items() if v is not None}
        return replace(self, **clean)


def _default_watch_dir() -> Path:
    """Import lazily to keep ``config`` free of a circular import with ``folders``."""
    from .folders import detect_screenshot_dir

    return detect_screenshot_dir()


def load_config(data_dir: Path | None = None) -> Config:
    """Load ``config.json`` from the data directory, merged over defaults."""
    resolved_dir = (data_dir or support_dir()).resolve()
    cfg_path = resolved_dir / "config.json"
    merged = dict(DEFAULT_CONFIG)
    if cfg_path.exists():
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("config.json must contain a JSON object")
            merged.update({k: v for k, v in raw.items() if k in DEFAULT_CONFIG})
        except (OSError, ValueError, json.JSONDecodeError):
            # A broken config must never stop the app; fall back to defaults.
            merged = dict(DEFAULT_CONFIG)

    watch = merged.get("watch_dir")
    return Config(
        data_dir=resolved_dir,
        config_path=cfg_path,
        watch_dir=expand(watch) if watch else _default_watch_dir(),
        port=int(merged.get("port") or DEFAULT_CONFIG["port"]),
        free_limit=int(merged.get("free_limit") or DEFAULT_CONFIG["free_limit"]),
        pro=bool(merged.get("pro")),
        min_confidence=float(merged.get("min_confidence") or DEFAULT_CONFIG["min_confidence"]),
        heading_lines=int(merged.get("heading_lines") or DEFAULT_CONFIG["heading_lines"]),
        rename_max_words=int(merged.get("rename_max_words") or DEFAULT_CONFIG["rename_max_words"]),
        rename_max_chars=int(merged.get("rename_max_chars") or DEFAULT_CONFIG["rename_max_chars"]),
        ocr_engine=str(merged.get("ocr_engine") or "auto"),
        ocr_max_dimension=int(merged.get("ocr_max_dimension") or DEFAULT_CONFIG["ocr_max_dimension"]),
        quiet_writes_seconds=float(merged.get("quiet_writes_seconds") or DEFAULT_CONFIG["quiet_writes_seconds"]),
        settle_poll_seconds=float(merged.get("settle_poll_seconds") or DEFAULT_CONFIG["settle_poll_seconds"]),
        max_wait_seconds=float(merged.get("max_wait_seconds") or DEFAULT_CONFIG["max_wait_seconds"]),
    )


def save_config(cfg: Config) -> None:
    """Persist the user-editable settings (only the keys we understand)."""
    payload = {
        "watch_dir": str(cfg.watch_dir) if cfg.watch_dir else None,
        "port": cfg.port,
        "free_limit": cfg.free_limit,
        "pro": cfg.pro,
        "min_confidence": cfg.min_confidence,
        "heading_lines": cfg.heading_lines,
        "rename_max_words": cfg.rename_max_words,
        "rename_max_chars": cfg.rename_max_chars,
        "ocr_engine": cfg.ocr_engine,
        "ocr_max_dimension": cfg.ocr_max_dimension,
        "quiet_writes_seconds": cfg.quiet_writes_seconds,
    }
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    cfg.config_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
