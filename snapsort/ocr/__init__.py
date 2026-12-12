"""OCR providers. All of them run entirely on the device."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from ..config import Config
from ..naming import OcrLine

log = logging.getLogger(__name__)


@dataclass
class OcrResult:
    """Text recovered from one image."""

    lines: list[OcrLine] = field(default_factory=list)
    engine: str = "none"
    duration: float = 0.0
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None

    @property
    def text(self) -> str:
        return "\n".join(line.text for line in self.lines if line.text.strip())


class OcrEngine:
    """Interface implemented by every provider."""

    name = "none"

    def available(self) -> bool:  # pragma: no cover - trivial
        return True

    def recognize(self, image_path: Path) -> OcrResult:  # pragma: no cover - interface
        raise NotImplementedError


class NullEngine(OcrEngine):
    """Used when no OCR backend can be loaded; files are left untouched."""

    name = "unavailable"

    def available(self) -> bool:
        return False

    def recognize(self, image_path: Path) -> OcrResult:
        return OcrResult(engine=self.name, error="no OCR engine available")


def get_engine(cfg: Config) -> OcrEngine:
    """Return the configured engine, falling back gracefully (never over the network)."""
    from .rapid import RapidOcrEngine
    from .text import TextSidecarEngine
    from .vision import VisionEngine

    choice = (cfg.ocr_engine or "auto").lower()
    if choice == "text":
        return TextSidecarEngine()
    if choice == "vision":
        engine = VisionEngine(cfg.vision_helper)
        return engine if engine.available() else NullEngine()
    if choice == "rapidocr":
        engine = RapidOcrEngine(cfg.ocr_max_dimension)
        return engine if engine.available() else NullEngine()

    # auto: Apple Vision on macOS, RapidOCR elsewhere / when Swift is missing.
    vision = VisionEngine(cfg.vision_helper)
    if vision.available():
        return vision
    rapid = RapidOcrEngine(cfg.ocr_max_dimension)
    if rapid.available():
        return rapid
    return NullEngine()
