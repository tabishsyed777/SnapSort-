"""Watcher behaviour: live drops, half-written files, ignored files, backlog."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from snapsort.index import Index
from snapsort.ocr import get_engine
from snapsort.pipeline import Pipeline
from snapsort.watcher import FolderWatcher, process_folder


def wait_for(predicate, timeout=15.0, interval=0.05):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    return None


@pytest.fixture
def running(cfg_factory):
    """A started watcher (real threads) that is always stopped."""
    watchers = []

    def start(scan_interval=0.2, **overrides):
        cfg = cfg_factory(**overrides)
        index = Index(cfg.db_path)
        pipeline = Pipeline(cfg, index, get_engine(cfg))
        watcher = FolderWatcher(cfg, index, pipeline, scan_interval=scan_interval)
        watcher.watch_dir = cfg.watch_dir
        watcher.start()
        watchers.append((watcher, index))
        return cfg, index, watcher

    yield start
    for watcher, index in watchers:
        watcher.stop()
        index.close()


class TestLiveDrops:
    def test_dropped_screenshot_is_processed_quickly(self, running, make_screenshot):
        cfg, index, watcher = running(scan_interval=0.1)
        start = time.time()
        path = make_screenshot("leaderboard", name="Screenshot 2026-12-13 at 00.15.10.png")
        hit = wait_for(lambda: index.search("leaderb"))
        elapsed = time.time() - start
        assert hit, "screenshot was not indexed"
        assert elapsed < 5, f"took {elapsed:.1f}s"
        assert not path.exists()
        renamed = Path(hit[0].path)
        assert renamed.exists() and renamed.name.startswith("Team-leaderboard")

    def test_half_written_file_is_not_read_early(self, running, make_screenshot, shots):
        """A file that appears empty and grows must only be read once it is done."""
        cfg, index, watcher = running(scan_interval=0.1)
        target = shots / "Screenshot 2026-12-13 at 00.15.10.png"
        sidecar = Path(str(target) + ".txt")
        sidecar.write_text("Half written heading\t0.99\n", encoding="utf-8")

        stop = {"flag": False}

        def writer():
            with open(target, "wb") as handle:
                handle.write(b"\x89PNG\r\n\x1a\n")  # look like a partial PNG
                handle.flush()
                for _ in range(12):
                    time.sleep(0.05)
                    handle.write(b"A" * 4096)
                    handle.flush()
            stop["flag"] = True

        import threading

        thread = threading.Thread(target=writer)
        thread.start()
        try:
            # Wait for the watcher to finish, then assert it never renamed a
            # truncated file.
            def done():
                return index.stats()["files"] >= 1 and not target.exists()

            hit = wait_for(lambda: done() and index.search("half"), timeout=15)
        finally:
            thread.join()
        assert stop["flag"]
        assert hit, "half-written screenshot never reached the index"
        renamed = Path(index.recent(1)[0].path)
        assert renamed.stat().st_size > 8, "a truncated file was processed"

    def test_non_screenshot_dropped_live_is_ignored(self, running, shots):
        from screenshots import make_plain_png

        cfg, index, watcher = running(scan_interval=0.1)
        photo = make_plain_png(shots / "holiday photo.png")
        before = (photo.stat().st_size, photo.stat().st_mtime_ns, photo.name)
        make_plain_png(shots / "Screenshot 2026-12-13 at 00.20.00.png")  # trigger a scan
        wait_for(lambda: index.stats()["files"] >= 1)
        time.sleep(0.5)
        assert photo.exists()
        assert (photo.stat().st_size, photo.stat().st_mtime_ns, photo.name) == before

    def test_symlink_is_not_followed(self, running, shots, tmp_path):
        cfg, index, watcher = running(scan_interval=0.1)
        secret = tmp_path / "outside.png"
        secret.write_bytes(b"not ours")
        link = shots / "Screenshot 2026-12-13 at 00.30.00.png"
        link.symlink_to(secret)
        time.sleep(1.0)
        assert link.is_symlink() and secret.read_bytes() == b"not ours"

    def test_watcher_reports_health(self, running):
        cfg, index, watcher = running()
        health = watcher.health()
        assert health["alive"] is True
        assert health["watch_dir"] == str(cfg.watch_dir)
        assert "watchdog" in health


class TestBacklog:
    def test_backlog_is_newest_first_by_filename(self, cfg_factory, shots, make_screenshot):
        cfg = cfg_factory()
        index = Index(cfg.db_path)
        pipeline = Pipeline(cfg, index, get_engine(cfg))
        watcher = FolderWatcher(cfg, index, pipeline)
        watcher.watch_dir = shots
        make_screenshot("payment_error", name="Screenshot 2026-01-01 at 10.00.00.png")
        make_screenshot("leaderboard", name="Screenshot 2026-06-01 at 10.00.00.png")
        make_screenshot("revenue", name="Screenshot 2026-03-01 at 10.00.00.png")
        order = [p.name for p in watcher.backlog()]
        assert order == [
            "Screenshot 2026-06-01 at 10.00.00.png",
            "Screenshot 2026-03-01 at 10.00.00.png",
            "Screenshot 2026-01-01 at 10.00.00.png",
        ]

    def test_already_indexed_files_are_not_backlog(self, cfg_factory, shots, make_screenshot):
        cfg = cfg_factory()
        index = Index(cfg.db_path)
        pipeline = Pipeline(cfg, index, get_engine(cfg))
        path = make_screenshot("payment_error")
        pipeline.process(path)
        watcher = FolderWatcher(cfg, index, pipeline)
        watcher.watch_dir = shots
        assert watcher.backlog() == []

    def test_managed_names_are_not_backlog(self, cfg_factory, shots, make_screenshot):
        cfg = cfg_factory()
        index = Index(cfg.db_path)
        pipeline = Pipeline(cfg, index, get_engine(cfg))
        make_screenshot("payment_error", name="Screenshot_2026-01-01_0900.png")
        make_screenshot("revenue", name="Screenshot_2026-01-02_0900-2.png")
        watcher = FolderWatcher(cfg, index, pipeline)
        watcher.watch_dir = shots
        assert watcher.backlog() == []

    def test_process_folder_oldest_first(self, cfg_factory, shots, make_screenshot):
        cfg = cfg_factory()
        index = Index(cfg.db_path)
        pipeline = Pipeline(cfg, index, get_engine(cfg))
        make_screenshot("payment_error", name="Screenshot 2026-01-01 at 10.00.00.png")
        make_screenshot("leaderboard", name="Screenshot 2026-06-01 at 10.00.00.png")
        results = process_folder(cfg, index, pipeline, folder=shots)
        assert len(results) == 2
        assert results[0].original_path.name.startswith("Screenshot 2026-01")


class TestResilience:
    def test_worker_survives_a_pipeline_crash(self, cfg_factory, shots, make_screenshot):
        cfg = cfg_factory()
        index = Index(cfg.db_path)
        pipeline = Pipeline(cfg, index, get_engine(cfg))
        original = pipeline.process
        calls = {"n": 0}

        def flaky(path, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("boom")
            return original(path, **kwargs)

        pipeline.process = flaky  # type: ignore[assignment]
        watcher = FolderWatcher(cfg, index, pipeline, scan_interval=0.1)
        watcher.watch_dir = cfg.watch_dir if hasattr(cfg, "watch_dir") else shots
        watcher.watch_dir = shots
        watcher.start()
        try:
            make_screenshot("payment_error")
            time.sleep(1.0)
            make_screenshot("leaderboard")
            assert wait_for(lambda: index.search("leaderb"), timeout=10)
        finally:
            watcher.stop()
            index.close()
        assert watcher.stats.errors >= 1

    def test_stop_terminates_threads(self, cfg_factory):
        cfg = cfg_factory()
        index = Index(cfg.db_path)
        pipeline = Pipeline(cfg, index, get_engine(cfg))
        watcher = FolderWatcher(cfg, index, pipeline, scan_interval=0.1)
        watcher.watch_dir = cfg.watch_dir
        watcher.start()
        watcher.stop(timeout=5)
        assert not any(thread.is_alive() for thread in watcher._threads)
        index.close()
