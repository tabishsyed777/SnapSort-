"""Apple Vision OCR through a tiny compiled Swift helper.

The helper (``tools/vision_helper.swift``) is compiled once on first use into
``~/Library/Application Support/SnapSort/bin/snapsort-vision`` with the system
Swift toolchain (Xcode Command Line Tools). It prints JSON lines:

    {"text": "Team leaderboard standings", "confidence": 0.98, "x": 120, "y": 96, "height": 21}

and exits. Because every call is a short-lived child process, the long-lived
Python process only needs its own bundle identifier for any future privacy
prompt, and there is no Swift/Python FFI to maintain.

Vision does the line grouping for us (``VNRecognizeTextRequest`` returns
observations per line), which is why this is the preferred engine.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from ..naming import OcrLine
from . import OcrEngine, OcrResult

log = logging.getLogger(__name__)

_HELPER_SOURCE = Path(__file__).resolve().parent.parent.parent / "tools" / "vision_helper.swift"
_COMPILE_TIMEOUT = 240
_RUN_TIMEOUT = 120


class VisionEngine(OcrEngine):
    name = "vision"

    def __init__(self, helper_path: Path, project_helper: Path | None = None) -> None:
        self.helper_path = helper_path
        self.project_helper = project_helper or _HELPER_SOURCE
        self._checked = False
        self._ready = False
        self._error: str | None = None

    # -- availability ----------------------------------------------------
    def _build(self) -> None:
        """Compile the helper if the toolchain is present (once)."""
        if sys.platform != "darwin":
            self._error = "Apple Vision is macOS only"
            return
        if not shutil.which("swiftc"):
            self._error = "swiftc not found (install Xcode Command Line Tools)"
            return
        if not self.project_helper.is_file():
            self._error = f"helper source missing: {self.project_helper}"
            return
        self.helper_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_target = self.helper_path.with_suffix(".building")
        try:
            completed = subprocess.run(
                [
                    "swiftc",
                    "-O",
                    "-o",
                    str(tmp_target),
                    str(self.project_helper),
                    "-framework",
                    "Vision",
                    "-framework",
                    "AppKit",
                ],
                capture_output=True,
                text=True,
                timeout=_COMPILE_TIMEOUT,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            self._error = f"swiftc failed: {exc}"
            return
        if completed.returncode != 0:
            self._error = "swiftc failed: " + (completed.stderr or "").strip()[:400]
            log.debug("Vision helper build failed: %s", self._error)
            return
        os.chmod(tmp_target, 0o755)
        os.replace(tmp_target, self.helper_path)  # replaces our own helper only

    def _ensure(self) -> bool:
        if self._checked:
            return self._ready
        self._checked = True
        if self.helper_path.is_file() and os.access(self.helper_path, os.X_OK):
            self._ready = True
            return True
        if os.environ.get("SNAPSORT_NO_BUILD") == "1":
            self._error = "helper not built (SNAPSORT_NO_BUILD=1)"
            return False
        self._build()
        self._ready = self.helper_path.is_file() and os.access(self.helper_path, os.X_OK)
        return self._ready

    def available(self) -> bool:
        return sys.platform == "darwin" and self._ensure()

    @property
    def error(self) -> str | None:
        return self._error

    # -- recognition -----------------------------------------------------
    def recognize(self, image_path: Path) -> OcrResult:
        if not self.available():
            return OcrResult(engine=self.name, error=self._error or "unavailable")
        started = time.monotonic()
        env = {
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
            "HOME": os.environ.get("HOME", ""),
            "LANG": os.environ.get("LANG", "en_US.UTF-8"),
        }
        try:
            completed = subprocess.run(
                [str(self.helper_path), "--json", str(image_path)],
                capture_output=True,
                text=True,
                timeout=_RUN_TIMEOUT,
                check=False,
                env=env,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return OcrResult(engine=self.name, error=f"vision helper failed: {exc}")
        if completed.returncode != 0:
            return OcrResult(
                engine=self.name,
                error=f"vision helper exit {completed.returncode}: {completed.stderr.strip()[:200]}",
            )
        lines: list[OcrLine] = []
        for row in completed.stdout.splitlines():
            row = row.strip()
            if not row:
                continue
            try:
                payload = json.loads(row)
            except json.JSONDecodeError:
                continue
            text = str(payload.get("text", "")).strip()
            if text:
                lines.append(
                    OcrLine(
                        text,
                        float(payload.get("confidence", 1.0)),
                        float(payload.get("height", 0.0) or 0.0),
                    )
                )
        return OcrResult(lines=lines, engine=self.name, duration=time.monotonic() - started)
