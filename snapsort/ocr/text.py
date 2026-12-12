"""Deterministic OCR provider that reads a ``.txt`` sidecar next to the image.

This exists so the *rest* of SnapSort (naming, indexing, search, undo, watching)
can be tested hermetically and fast, exactly the way the real OCR output looks.
It is also handy on machines without Vision or ONNX: a user can drop a sidecar
file if they have their own OCR step. It never invents text: no sidecar -> empty
result, which makes the pipeline fall back to a plain dated name.

Sidecar location: ``<image>.txt`` (e.g. ``Screenshot 1.png.txt``) or
``<stem>.txt`` (``Screenshot 1.txt``). Format is one line of text per line of
the file; an optional trailing ``\\t0.98`` sets the confidence.
"""

from __future__ import annotations

from pathlib import Path

from ..naming import OcrLine
from . import OcrEngine, OcrResult


class TextSidecarEngine(OcrEngine):
    name = "text"

    def sidecar_for(self, image_path: Path) -> Path | None:
        candidates = (
            image_path.with_name(image_path.name + ".txt"),
            image_path.with_suffix(".txt"),
        )
        for candidate in candidates:
            if candidate.is_file():
                return candidate
        return None

    def recognize(self, image_path: Path) -> OcrResult:
        sidecar = self.sidecar_for(image_path)
        if sidecar is None:
            return OcrResult(engine=self.name)
        try:
            raw = sidecar.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            return OcrResult(engine=self.name, error=str(exc))
        lines: list[OcrLine] = []
        for row in raw.splitlines():
            text, _, conf = row.rpartition("\t")
            confidence = 1.0
            if text and conf.strip():
                try:
                    confidence = float(conf.strip())
                except ValueError:
                    text = row
                    confidence = 1.0
            else:
                text = row
            if text.strip():
                lines.append(OcrLine(text.strip(), confidence))
        return OcrResult(lines=lines, engine=self.name)
