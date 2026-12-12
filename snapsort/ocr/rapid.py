"""On-device OCR through RapidOCR (ONNX Runtime, CPU only).

RapidOCR returns individual text boxes with a confidence. For naming we want
*lines* — UI screenshots break a heading into several boxes ("Team ",
"leaderboard", "standings"). The boxes are grouped back into lines with a
baseline test, sorted top-to-bottom / left-to-right before grouping.

All models ship inside the pip wheel (no download at runtime), so this never
makes a network call.
"""

from __future__ import annotations

import io
import logging
import threading
import time
from pathlib import Path

from ..naming import OcrLine
from . import OcrEngine, OcrResult

log = logging.getLogger(__name__)

_MAX_IMAGE_BYTES = 60 * 1024 * 1024


def _group_into_lines(boxes: list[dict]) -> list[OcrLine]:
    """Group RapidOCR boxes into visual lines using vertical overlap."""
    if not boxes:
        return []
    enriched = []
    for box in boxes:
        ys = [point[1] for point in box["box"]]
        xs = [point[0] for point in box["box"]]
        top, bottom = min(ys), max(ys)
        height = max(1.0, bottom - top)
        enriched.append(
            {
                "text": box["text"],
                "conf": box["conf"],
                "top": top,
                "bottom": bottom,
                "height": height,
                "center": (top + bottom) / 2.0,
                "left": min(xs),
            }
        )
    enriched.sort(key=lambda b: (b["center"], b["left"]))

    lines: list[list[dict]] = []
    for box in enriched:
        placed = False
        for line in lines:
            ref = line[-1]
            # Same visual line when the vertical centres are close relative
            # to the text height.
            tolerance = 0.55 * max(box["height"], ref["height"])
            if abs(box["center"] - ref["center"]) <= tolerance:
                line.append(box)
                placed = True
                break
        if not placed:
            lines.append([box])

    lines.sort(key=lambda line: min(b["top"] for b in line))
    grouped: list[OcrLine] = []
    for line in lines:
        line.sort(key=lambda b: b["left"])
        parts: list[str] = []
        for box in line:
            text = box["text"].strip()
            if not text:
                continue
            if parts and not parts[-1].endswith((" ", "-", "/", "(")):
                parts.append(" ")
            parts.append(text)
        text = "".join(parts).strip()
        if text:
            weighted = sum(b["conf"] * len(b["text"]) for b in line) / max(
                1, sum(len(b["text"]) for b in line)
            )
            line_height = max(b["bottom"] for b in line) - min(b["top"] for b in line)
            grouped.append(OcrLine(text, float(weighted), float(line_height)))
    return grouped


class RapidOcrEngine(OcrEngine):
    name = "rapidocr"

    def __init__(self, max_dimension: int = 3000) -> None:
        self.max_dimension = max_dimension
        self._engine = None
        self._import_error: str | None = None
        self._load_lock = threading.Lock()

    def _load(self):
        with self._load_lock:
            if self._engine is not None or self._import_error is not None:
                return self._engine
            try:
                from rapidocr_onnxruntime import RapidOCR  # noqa: WPS433 (lazy import)

                # Suppress the library's chatty initialisation logs.
                logging.getLogger("RapidOCR").setLevel(logging.ERROR)
                self._engine = RapidOCR()
            except Exception as exc:  # pragma: no cover - depends on install
                self._import_error = f"{type(exc).__name__}: {exc}"
                log.debug("RapidOCR unavailable: %s", self._import_error)
            return self._engine

    def available(self) -> bool:
        return self._load() is not None

    def _prepare(self, image_path: Path) -> "Path | io.BytesIO":
        """Downscale huge Retina captures to keep latency low (in memory only)."""
        try:
            from PIL import Image
        except Exception:  # pragma: no cover - Pillow is a hard dependency
            return image_path
        try:
            with Image.open(image_path) as img:
                img.load()
                width, height = img.size
                longest = max(width, height)
                if longest <= self.max_dimension:
                    return image_path
                scale = self.max_dimension / float(longest)
                resized = img.resize(
                    (max(1, int(width * scale)), max(1, int(height * scale))),
                )
                if resized.mode not in ("RGB", "L"):
                    resized = resized.convert("RGB")
                buffer = io.BytesIO()
                resized.save(buffer, format="PNG")
                buffer.seek(0)
                return buffer
        except Exception:
            return image_path

    def recognize(self, image_path: Path) -> OcrResult:
        engine = self._load()
        if engine is None:
            return OcrResult(engine=self.name, error=self._import_error or "unavailable")
        started = time.monotonic()
        try:
            if image_path.stat().st_size > _MAX_IMAGE_BYTES:
                return OcrResult(engine=self.name, error="image too large")
            prepared = self._prepare(image_path)
            payload = prepared if isinstance(prepared, io.BytesIO) else str(prepared)
            raw_result, _elapsed = engine(payload)
        except Exception as exc:  # pragma: no cover - malformed image
            return OcrResult(
                engine=self.name,
                error=f"ocr failed: {type(exc).__name__}",
                duration=time.monotonic() - started,
            )
        boxes: list[dict] = []
        for item in raw_result or []:
            try:
                box, text, conf = item[0], item[1], float(item[2])
            except (TypeError, ValueError, IndexError):
                continue
            if text and text.strip():
                boxes.append({"box": box, "text": str(text), "conf": conf})
        return OcrResult(
            lines=_group_into_lines(boxes),
            engine=self.name,
            duration=time.monotonic() - started,
        )
