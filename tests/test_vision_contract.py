"""The Apple Vision helper contract, tested without macOS.

`tools/vision_helper.swift` prints one JSON object per recognised line. The
Python side parses that output. Swift cannot be compiled on Linux, so these
tests pin the *contract*: given the exact JSON the helper is documented to emit,
the parser must produce correct lines, confidences and heights (height matters —
it is what makes headings beat body text).
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from snapsort.naming import choose_heading
from snapsort.ocr import OcrResult
from snapsort.ocr.vision import VisionEngine

HELPER_JSON = "\n".join(
    json.dumps(payload)
    for payload in (
        {"text": "Safari   File   Edit   View", "confidence": 0.97, "x": 16, "y": 8, "width": 320, "height": 15, "image": "a.png"},
        {"text": "Team leaderboard standings", "confidence": 0.98, "x": 70, "y": 96, "width": 640, "height": 40, "image": "a.png"},
        {"text": "Rank   Player   Score", "confidence": 0.95, "x": 70, "y": 174, "width": 400, "height": 22, "image": "a.png"},
        {"text": "1      Ada Lovelace   9,820", "confidence": 0.94, "x": 70, "y": 216, "width": 400, "height": 22, "image": "a.png"},
    )
)

#: What the helper prints for an image with no text.
HELPER_EMPTY = ""


class FakeVision(VisionEngine):
    """A VisionEngine whose subprocess is replaced by canned helper output."""

    def __init__(self, stdout: str, returncode: int = 0, stderr: str = ""):
        super().__init__(Path("/nonexistent/helper"))
        self._stdout = stdout
        self._returncode = returncode
        self._stderr = stderr
        self._checked = True
        self._ready = True

    def available(self) -> bool:  # bypass the macOS check
        return True

    def _run(self, *args, **kwargs):  # pragma: no cover - patched below
        raise NotImplementedError


def run_with(monkeypatch, stdout: str, returncode: int = 0, stderr: str = ""):
    engine = FakeVision(stdout, returncode, stderr)
    completed = subprocess.CompletedProcess(
        args=["snapsort-vision"], returncode=returncode, stdout=stdout, stderr=stderr
    )
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: completed)
    return engine.recognize(Path("a.png"))


class TestVisionContract:
    def test_parses_json_lines(self, monkeypatch):
        result = run_with(monkeypatch, HELPER_JSON)
        assert isinstance(result, OcrResult)
        assert result.ok
        assert result.engine == "vision"
        assert [line.text for line in result.lines][1] == "Team leaderboard standings"
        assert result.lines[1].confidence == pytest.approx(0.98)

    def test_heights_are_carried_through(self, monkeypatch):
        """Bounding-box height is the heading signal; it must survive parsing."""
        result = run_with(monkeypatch, HELPER_JSON)
        heights = [line.height for line in result.lines]
        assert heights[1] == pytest.approx(40)   # the heading
        assert heights[2] == pytest.approx(22)   # body

    def test_heading_wins_using_real_vision_output(self, monkeypatch):
        result = run_with(monkeypatch, HELPER_JSON)
        decision = choose_heading(result.lines)
        assert decision.words == "Team-leaderboard-standings"

    def test_empty_output_is_not_an_error(self, monkeypatch):
        result = run_with(monkeypatch, HELPER_EMPTY)
        assert result.ok and result.lines == []
        assert choose_heading(result.lines).is_fallback

    def test_helper_failure_is_reported_not_raised(self, monkeypatch):
        result = run_with(monkeypatch, "", returncode=4, stderr="vision error")
        assert not result.ok
        assert "exit 4" in (result.error or "")

    def test_malformed_lines_are_skipped(self, monkeypatch):
        payload = 'not json\n{"text": "Good heading", "confidence": 0.9}\n{"text": ""}\n'
        result = run_with(monkeypatch, payload)
        assert [line.text for line in result.lines] == ["Good heading"]

    def test_unicode_and_escapes(self, monkeypatch):
        payload = json.dumps({"text": 'Café — "quoted" \\ backslash', "confidence": 0.9}) + "\n"
        result = run_with(monkeypatch, payload)
        assert result.lines[0].text == 'Café — "quoted" \\ backslash'


class TestSwiftSourceContract:
    """Static checks on the helper source so the contract cannot silently drift."""

    SOURCE = (Path(__file__).resolve().parents[1] / "tools" / "vision_helper.swift")

    def test_helper_exists(self):
        assert self.SOURCE.is_file()

    def test_emits_the_fields_python_reads(self):
        source = self.SOURCE.read_text(encoding="utf-8")
        for field in ("text", "confidence", "height"):
            assert f'\\"{field}\\"' in source, field

    def test_is_json_mode_capable(self):
        source = self.SOURCE.read_text(encoding="utf-8")
        assert '"--json"' in source and "wantsJSON" in source

    def test_escapes_json_strings(self):
        source = self.SOURCE.read_text(encoding="utf-8")
        assert "func jsonEscape" in source
        assert "\\\\\"" in source

    def test_uses_accurate_vision_requests(self):
        source = self.SOURCE.read_text(encoding="utf-8")
        assert "VNRecognizeTextRequest" in source
        assert ".accurate" in source

    def test_never_touches_the_network(self):
        source = self.SOURCE.read_text(encoding="utf-8").lower()
        for marker in ("urlsession", "nsurlconnection", "http", "socket"):
            assert marker not in source, marker
