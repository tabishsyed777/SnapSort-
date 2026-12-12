"""Real OCR on real images (RapidOCR, on-device ONNX models).

These tests are slow (~2 s per screenshot) so they cover the full path once:
image -> RapidOCR -> line grouping -> heading choice -> rename -> search -> undo.
Skipped automatically when RapidOCR is not installed (``pip install -e .[rapidocr]``).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from snapsort.index import Index
from snapsort.ocr import get_engine
from snapsort.ocr.rapid import RapidOcrEngine, _group_into_lines
from snapsort.pipeline import Pipeline, undo_last

rapid = pytest.importorskip("rapidocr_onnxruntime", reason="RapidOCR not installed")


@pytest.fixture(scope="module")
def engine():
    instance = RapidOcrEngine(max_dimension=1600)
    if not instance.available():
        pytest.skip("RapidOCR could not initialise its models")
    return instance


@pytest.fixture
def real_app(cfg_factory, engine):
    cfg = cfg_factory(ocr_engine="rapidocr", quiet_writes_seconds=0.2)
    index = Index(cfg.db_path)
    pipeline = Pipeline(cfg, index, engine)
    yield cfg, index, pipeline
    index.close()


class TestLineGrouping:
    def test_boxes_on_one_baseline_are_joined(self):
        boxes = [
            {"box": [[324, 51], [423, 52], [423, 74], [324, 73]], "text": "error", "conf": 0.99},
            {"box": [[19, 39], [321, 39], [321, 85], [19, 85]], "text": "Payment failed", "conf": 0.99},
        ]
        lines = _group_into_lines(boxes)
        assert len(lines) == 1
        assert lines[0].text == "Payment failed error"
        assert lines[0].height > 0

    def test_separate_rows_stay_separate(self):
        boxes = [
            {"box": [[10, 10], [300, 10], [300, 40], [10, 40]], "text": "Heading", "conf": 0.99},
            {"box": [[10, 100], [300, 100], [300, 130], [10, 130]], "text": "Body text", "conf": 0.99},
        ]
        lines = _group_into_lines(boxes)
        assert [line.text for line in lines] == ["Heading", "Body text"]

    def test_empty(self):
        assert _group_into_lines([]) == []


class TestRealImages:
    def test_payment_screenshot_is_renamed_from_its_text(self, real_app, make_screenshot):
        cfg, index, pipeline = real_app
        path = make_screenshot("payment_error", image=True)
        result = pipeline.process(path)
        assert result.renamed
        assert result.new_path.name.startswith("Payment-failed")
        assert result.new_path.name.endswith("_2026-12-13_0015.png")

    def test_leaderboard_is_searchable_by_prefix(self, real_app, make_screenshot):
        cfg, index, pipeline = real_app
        pipeline.process(make_screenshot("leaderboard", image=True))
        assert index.search("leaderb"), "prefix search failed on real OCR output"
        assert index.search("leaderboard")
        assert index.search("zzzznotthere") == []

    def test_blank_image_gets_plain_dated_name(self, real_app, make_screenshot):
        cfg, index, pipeline = real_app
        result = pipeline.process(make_screenshot("blank", image=True))
        assert result.renamed
        assert result.new_path.name.startswith("Screenshot_2026-12-13_")

    def test_ui_chrome_is_ignored(self, real_app, make_screenshot):
        cfg, index, pipeline = real_app
        result = pipeline.process(make_screenshot("settings", image=True))
        assert result.new_path.name.startswith("Notification-settings")

    def test_body_text_does_not_beat_heading(self, real_app, make_screenshot):
        cfg, index, pipeline = real_app
        result = pipeline.process(make_screenshot("revenue", image=True))
        assert result.new_path.name.startswith("Quarterly-revenue-report")

    def test_full_cycle_search_and_undo(self, real_app, make_screenshot):
        cfg, index, pipeline = real_app
        original = make_screenshot("payment_error", image=True)
        original_name = original.name
        result = pipeline.process(original)

        hits = index.search("declined")
        assert hits and hits[0].name == result.new_path.name

        outcome = undo_last(index, 1)
        assert outcome.undone
        restored = cfg.watch_dir / original_name
        assert restored.exists()
        assert not result.new_path.exists()

    def test_non_screenshot_is_untouched_with_real_ocr(self, real_app):
        from screenshots import make_plain_png

        cfg, index, pipeline = real_app
        photo = make_plain_png(cfg.watch_dir / "holiday photo.png")
        before = photo.read_bytes()
        result = pipeline.process(photo)
        assert result.status == "skipped"
        assert photo.read_bytes() == before
