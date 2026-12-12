"""End-to-end pipeline behaviour on real files (sidecar OCR)."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from snapsort import fileops
from snapsort.index import Index
from snapsort.ocr import get_engine
from snapsort.pipeline import (
    ST_NEEDS_PRO,
    ST_RENAMED,
    ST_UNCHANGED,
    Pipeline,
    undo_last,
)
from snapsort.watcher import FolderWatcher


def build(cfg):
    index = Index(cfg.db_path)
    pipeline = Pipeline(cfg, index, get_engine(cfg))
    return index, pipeline


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TestRename:
    def test_renames_from_heading(self, cfg_factory, make_screenshot):
        cfg = cfg_factory()
        index, pipeline = build(cfg)
        path = make_screenshot("payment_error")
        result = pipeline.process(path)
        assert result.status == ST_RENAMED
        assert result.new_path.name == "Payment-failed_2026-12-13_0015.png"
        assert result.new_path.exists() and not path.exists()
        assert index.find_by_path(result.new_path) is not None

    def test_filename_matches_spec_shape(self, cfg_factory, make_screenshot):
        cfg = cfg_factory()
        _, pipeline = build(cfg)
        result = pipeline.process(make_screenshot("leaderboard"))
        name = result.new_path.name
        assert name.startswith("Team-leaderboard-standings_2026-12-13_")
        assert name.endswith(".png")
        assert len(Path(name).stem.split("_")[0]) <= 60

    def test_no_text_gets_plain_dated_name(self, cfg_factory, make_screenshot):
        cfg = cfg_factory()
        _, pipeline = build(cfg)
        result = pipeline.process(make_screenshot("blank"))
        assert result.renamed
        assert result.new_path.name.startswith("Screenshot_2026-12-13_")

    def test_low_confidence_only_gets_fallback(self, cfg_factory, make_screenshot):
        cfg = cfg_factory()
        _, pipeline = build(cfg)
        path = make_screenshot("payment_error", confidence=0.2)
        result = pipeline.process(path)
        assert result.new_path.name.startswith("Screenshot_")

    def test_ui_chrome_only_gets_fallback(self, cfg_factory, make_screenshot):
        cfg = cfg_factory()
        _, pipeline = build(cfg)
        path = make_screenshot("settings", name="Screenshot 2026-12-13 at 00.15.10.png",
                              heading=None, body=["File   Edit   View", "Window   Help"])
        result = pipeline.process(path)
        assert result.new_path.name.startswith("Screenshot_")

    def test_date_suffix_uses_filename_timestamp(self, cfg_factory, make_screenshot):
        cfg = cfg_factory()
        _, pipeline = build(cfg)
        path = make_screenshot("revenue", name="Screenshot 2024-03-09 at 14.22.31.png")
        result = pipeline.process(path)
        assert result.new_path.name == "Quarterly-revenue-report_2024-03-09_1422.png"

    def test_extension_preserved(self, cfg_factory, make_screenshot, shots):
        cfg = cfg_factory()
        _, pipeline = build(cfg)
        path = make_screenshot("payment_error", name="Screenshot 2026-12-13 at 00.15.10.heic")
        result = pipeline.process(path)
        assert result.new_path.suffix == ".heic"

    def test_content_is_never_changed(self, cfg_factory, make_screenshot):
        cfg = cfg_factory()
        _, pipeline = build(cfg)
        path = make_screenshot("leaderboard")
        before = digest(path)
        result = pipeline.process(path)
        assert digest(result.new_path) == before

    def test_non_screenshot_is_untouched(self, cfg_factory, shots):
        from screenshots import make_plain_png

        cfg = cfg_factory()
        index, pipeline = build(cfg)
        photo = make_plain_png(shots / "holiday photo.png")
        before = (digest(photo), photo.stat().st_mtime_ns)
        result = pipeline.process(photo)
        assert result.status == "skipped"
        assert photo.exists() and digest(photo) == before[0]
        assert index.stats()["files"] == 0

    def test_indexed_by_content_hash(self, cfg_factory, make_screenshot):
        cfg = cfg_factory()
        index, pipeline = build(cfg)
        first = pipeline.process(make_screenshot("leaderboard"))
        second = pipeline.process(make_screenshot("leaderboard"))
        assert first.renamed and second.renamed
        # Identical pixels -> identical OCR text reused, still renamed separately.
        assert index.find_by_path(second.new_path).text == index.find_by_path(first.new_path).text


class TestCollisions:
    def test_two_identical_headings_do_not_overwrite(self, cfg_factory, make_screenshot):
        cfg = cfg_factory()
        _, pipeline = build(cfg)
        # Same minute, same heading -> same base name; only the -2 may differ.
        a = pipeline.process(make_screenshot("duplicate_a", name="Screenshot 2026-12-01 at 09.00.00.png"))
        b = pipeline.process(make_screenshot("duplicate_b", name="Screenshot 2026-12-01 at 09.00.30.png"))
        assert a.new_path != b.new_path
        assert a.new_path.exists() and b.new_path.exists()
        assert b.new_path.name.endswith("-2.png")

    def test_existing_unrelated_file_is_never_overwritten(self, cfg_factory, make_screenshot, shots):
        cfg = cfg_factory()
        _, pipeline = build(cfg)
        # A user file that already carries the name we would pick.
        clash = shots / "Payment-failed_2026-12-01_0900.png"
        clash.write_bytes(b"user data")
        path = make_screenshot("payment_error", name="Screenshot 2026-12-01 at 09.00.00.png")
        # The new file is processed *second*, so its target collides.
        result = pipeline.process(path)
        assert result.renamed
        assert clash.read_bytes() == b"user data"
        assert result.new_path != clash

    def test_three_way_collision(self, cfg_factory, make_screenshot):
        cfg = cfg_factory()
        _, pipeline = build(cfg)
        names = {pipeline.process(make_screenshot("duplicate_a", name=f"Screenshot 2026-12-0{n} at 10.00.00.png")).new_path.name
                 for n in (1, 2, 3)}
        assert len(names) == 3
        assert {"Invoice-December_2026-12-01_1000.png",
                "Invoice-December_2026-12-02_1000.png",
                "Invoice-December_2026-12-03_1000.png"} <= names

    def test_case_insensitive_collision_is_avoided(self, cfg_factory, make_screenshot, shots):
        cfg = cfg_factory()
        _, pipeline = build(cfg)
        # macOS volumes are case-insensitive; a differently-cased name is taken.
        # Same base name, different case: macOS would treat these as one file.
        (shots / "InvoiceDecember_2026-12-01_0900.png").write_bytes(b"existing")
        result = pipeline.process(make_screenshot("duplicate_a", name="Screenshot 2026-12-01 at 09.00.00.png"))
        assert result.new_path.name != "InvoiceDecember_2026-12-01_0900.png"
        assert (shots / "InvoiceDecember_2026-12-01_0900.png").read_bytes() == b"existing"


class TestIdempotency:
    def test_second_run_is_a_no_op(self, cfg_factory, make_screenshot):
        """SnapSort's own output is out of scope, so re-running changes nothing."""
        cfg = cfg_factory()
        _, pipeline = build(cfg)
        first = pipeline.process(make_screenshot("leaderboard"))
        assert first.renamed
        assert not fileops.is_screenshot_name(first.new_path.name)
        second = pipeline.process(first.new_path)
        assert second.status == "skipped"
        assert first.new_path.exists()

    def test_already_dated_screenshot_without_text_is_kept(self, cfg_factory, shots):
        """A screenshot that already carries our date suffix is not renamed again."""
        from screenshots import Fixture, render

        cfg = cfg_factory()
        _, pipeline = build(cfg)
        path = render(
            Fixture("blank", None, [], menu_bar=False),
            shots / "Screenshot_2026-12-01_0900.png",
            image=False,
        )
        before = path.name
        result = pipeline.process(path)
        assert result.status == "existing"
        assert path.exists() and path.name == before

    def test_falls_back_to_reporter_on_bad_input(self, cfg_factory):
        cfg = cfg_factory()
        _, pipeline = build(cfg)
        result = pipeline.process(Path("/nonexistent/Screenshot nope.png"))
        assert result.status == "skipped"


class TestUndo:
    def test_single_undo_restores_original_name(self, cfg_factory, make_screenshot):
        cfg = cfg_factory()
        index, pipeline = build(cfg)
        original = make_screenshot("payment_error")
        original_name = original.name
        result = pipeline.process(original)
        assert result.renamed

        outcome = undo_last(index, 1)
        assert len(outcome.undone) == 1
        assert (original.parent / original_name).exists()
        assert not result.new_path.exists()
        assert digest(original.parent / original_name)  # content intact

    def test_undo_n(self, cfg_factory, make_screenshot):
        cfg = cfg_factory()
        index, pipeline = build(cfg)
        originals = []
        for key in ("payment_error", "leaderboard", "revenue"):
            path = make_screenshot(key)
            originals.append(path.name)
            pipeline.process(path)
        outcome = undo_last(index, 5)
        assert len(outcome.undone) == 3
        for name in originals:
            assert (cfg.watch_dir / name).exists()

    def test_nothing_to_undo(self, cfg_factory):
        cfg = cfg_factory()
        index, _ = build(cfg)
        outcome = undo_last(index, 3)
        assert outcome.undone == [] and outcome.skipped == []

    def test_undo_does_not_overwrite_a_recreated_name(self, cfg_factory, make_screenshot):
        """If the user re-took a screenshot with the original name, undo must not clobber it."""
        cfg = cfg_factory()
        index, pipeline = build(cfg)
        original = make_screenshot("duplicate_a", name="Screenshot 2026-12-01 at 09.00.00.png")
        result = pipeline.process(original)
        # A brand-new capture lands with the same name as the original.
        newcomer = cfg.watch_dir / original.name
        newcomer.write_bytes(b"brand new capture")
        outcome = undo_last(index, 1)
        assert outcome.undone and outcome.undone[0][1] == "Screenshot 2026-12-01 at 09.00.00-2.png"
        assert newcomer.read_bytes() == b"brand new capture"

    def test_undo_twice_does_not_double_restore(self, cfg_factory, make_screenshot):
        cfg = cfg_factory()
        index, pipeline = build(cfg)
        pipeline.process(make_screenshot("payment_error"))
        first = undo_last(index, 1)
        second = undo_last(index, 1)
        assert len(first.undone) == 1
        assert second.undone == []

    def test_undo_skips_when_renamed_file_is_gone(self, cfg_factory, make_screenshot):
        cfg = cfg_factory()
        index, pipeline = build(cfg)
        result = pipeline.process(make_screenshot("payment_error"))
        os.unlink(result.new_path)  # simulate the user moving it to the Trash
        outcome = undo_last(index, 1)
        assert outcome.undone == []
        assert outcome.skipped and "no longer at" in outcome.skipped[0][1]

    def test_undo_survives_index_restart(self, cfg_factory, make_screenshot):
        cfg = cfg_factory()
        index, pipeline = build(cfg)
        original = make_screenshot("revenue")
        pipeline.process(original)
        index.close()
        reopened = Index(cfg.db_path)
        outcome = undo_last(reopened, 1)
        assert len(outcome.undone) == 1
        assert (cfg.watch_dir / original.name).exists()
        reopened.close()


class TestFreePlanQuota:
    def test_limit_is_enforced(self, cfg_factory, make_screenshot):
        cfg = cfg_factory(free_limit=3)
        index, pipeline = build(cfg)
        statuses = [
            pipeline.process(make_screenshot("payment_error", name=f"Screenshot 2026-12-0{n} at 10.00.00.png")).status
            for n in (1, 2, 3)
        ]
        overflow = pipeline.process(make_screenshot("leaderboard", name="Screenshot 2026-12-04 at 10.00.00.png"))
        assert statuses == [ST_RENAMED] * 3
        assert overflow.status == ST_NEEDS_PRO
        # The overflow file keeps its name but is still searchable.
        assert overflow.new_path.name == "Screenshot 2026-12-04 at 10.00.00.png"
        hits = index.search("leaderboard")
        assert any(h.name == overflow.new_path.name for h in hits)

    def test_pro_is_unlimited(self, cfg_factory, make_screenshot):
        cfg = cfg_factory(free_limit=2, pro=True)
        _, pipeline = build(cfg)
        for n in range(5):
            result = pipeline.process(make_screenshot("payment_error", name=f"Screenshot 2026-12-0{n+1} at 10.00.00.png"))
            assert result.status == ST_RENAMED

    def test_newest_50_win_regardless_of_order(self, cfg_factory, shots):
        """The quota decision is made up-front: order of processing must not matter."""
        from datetime import datetime, timedelta

        from screenshots import Fixture, render

        cfg = cfg_factory(free_limit=5)
        base = datetime(2026, 11, 1, 8, 0, 0)
        paths = []
        for i in range(12):
            when = base + timedelta(minutes=17 * i)
            path = render(
                Fixture("f", f"Topic number {i}", ["body"]),
                shots / f"Screenshot {when:%Y-%m-%d at %H.%M.%S}.png",
                image=False,
            )
            paths.append(path)
        index, pipeline = build(cfg)
        watcher = FolderWatcher(cfg, index, pipeline)
        watcher.watch_dir = shots
        backlog = watcher.backlog()
        watcher.seed_free_plan(backlog)
        # Deliberately process OLDEST first: the reserved five must still win.
        for path in reversed(backlog):
            pipeline.process(path)
        renamed = sorted(
            h.name for h in index.recent(limit=100) if h.rename_status == "renamed"
        )
        assert len(renamed) == 5
        assert all(name.startswith("Topic") for name in renamed)
        # i = 7..11 are the newest five (17 min apart from 2026-11-01 08:00).
        for index_value in range(7, 12):
            assert any(f"Topic-number-{index_value}_" in name for name in renamed), renamed
