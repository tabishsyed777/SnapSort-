"""Filesystem safety: exclusive renames, collision suffixes, settled writes."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import pytest

from snapsort import fileops


class TestNamingRules:
    @pytest.mark.parametrize(
        "name",
        [
            "Screenshot 2026-12-13 at 00.15.10.png",
            "Screen Shot 2026-12-13 at 00.15.10.png",
            "CleanShot 2026-12-13 at 00.15.10@2x.png",
            "Screenshot 1.PNG",
            "CleanShot 2026-01-01 at 10.00.00.heic",
        ],
    )
    def test_screenshots(self, name):
        assert fileops.is_screenshot_name(name)

    @pytest.mark.parametrize(
        "name",
        [
            "holiday photo.png",
            "IMG_4021.PNG",
            "Screenshot.docx",
            "Screenshot",
            ".Screenshot hidden.png",
            "screen shot lowercase.png",
            "holiday-photo-screenshot.png",
            "Untitled Screenshot.png",
            "ScreenShot no space.png",
        ],
    )
    def test_non_screenshots_are_left_alone(self, name):
        assert not fileops.is_screenshot_name(name)

    def test_accepts_paths_too(self):
        assert fileops.is_screenshot_name("/tmp/x/Screenshot 2026-01-01 at 10.00.00.png")


class TestRenameNoClobber:
    def test_renames(self, tmp_path):
        src = tmp_path / "Screenshot a.png"
        dst = tmp_path / "nice name.png"
        src.write_bytes(b"data")
        fileops.rename_no_clobber(src, dst)
        assert not src.exists()
        assert dst.read_bytes() == b"data"

    def test_refuses_to_overwrite(self, tmp_path):
        src = tmp_path / "a.png"
        dst = tmp_path / "b.png"
        src.write_bytes(b"NEW")
        dst.write_bytes(b"EXISTING")
        with pytest.raises(FileExistsError):
            fileops.rename_no_clobber(src, dst)
        assert dst.read_bytes() == b"EXISTING"
        assert src.read_bytes() == b"NEW"

    def test_missing_source(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            fileops.rename_no_clobber(tmp_path / "nope.png", tmp_path / "b.png")

    def test_source_is_a_symlink(self, tmp_path):
        target = tmp_path / "real.png"
        target.write_bytes(b"x")
        link = tmp_path / "link.png"
        link.symlink_to(target)
        # Renaming the link itself is fine (the payload is not touched).
        fileops.rename_no_clobber(link, tmp_path / "moved.png")
        assert (tmp_path / "moved.png").is_symlink()
        assert target.read_bytes() == b"x"

    def test_race_is_reported_not_ignored(self, tmp_path):
        """Two writers targeting one name: exactly one may win."""
        src_a = tmp_path / "a.png"
        src_b = tmp_path / "b.png"
        dst = tmp_path / "same.png"
        src_a.write_bytes(b"A")
        src_b.write_bytes(b"B")
        fileops.rename_no_clobber(src_a, dst)
        with pytest.raises(FileExistsError):
            fileops.rename_no_clobber(src_b, dst)
        assert dst.read_bytes() == b"A"

    def test_link_fallback_also_refuses_overwrite(self, tmp_path):
        src = tmp_path / "a.png"
        dst = tmp_path / "b.png"
        src.write_bytes(b"NEW")
        dst.write_bytes(b"OLD")
        with pytest.raises(FileExistsError):
            fileops._rename_link_fallback(src, dst)
        assert dst.read_bytes() == b"OLD"
        assert src.exists()


class TestUniqueDestination:
    def test_first_free_name(self, tmp_path):
        assert fileops.unique_destination(tmp_path, "x", ".png") == tmp_path / "x.png"

    def test_suffixes_start_at_two(self, tmp_path):
        (tmp_path / "x.png").write_text("1")
        assert fileops.unique_destination(tmp_path, "x", ".png") == tmp_path / "x-2.png"
        (tmp_path / "x-2.png").write_text("2")
        assert fileops.unique_destination(tmp_path, "x", ".png") == tmp_path / "x-3.png"

    def test_reserved_names_are_respected(self, tmp_path):
        reserved = {"x.png", "x-2.png"}
        assert fileops.unique_destination(tmp_path, "x", ".png", reserved) == tmp_path / "x-3.png"

    def test_reservation_is_case_insensitive(self, tmp_path):
        assert fileops.unique_destination(tmp_path, "X", ".png", {"x.png"}) == tmp_path / "X-2.png"

    def test_extension_without_dot(self, tmp_path):
        assert fileops.unique_destination(tmp_path, "y", "png").name == "y.png"


class TestWaitUntilSettled:
    def test_already_finished_file(self, tmp_path):
        path = tmp_path / "done.png"
        path.write_bytes(b"x" * 100)
        result = fileops.wait_until_settled(path, quiet_seconds=0.05, poll_seconds=0.01,
                                            timeout_seconds=2)
        assert result.ok
        assert result.size == 100

    def test_half_written_file_is_waited_for(self, tmp_path):
        path = tmp_path / "writing.png"
        done = threading.Event()

        def writer():
            with open(path, "wb") as handle:
                handle.write(b"header")
                handle.flush()
                # A real capture write takes a moment: keep streaming so the
                # file never looks quiet for a full second.
                for _ in range(10):
                    time.sleep(0.1)
                    handle.write(b"body" * 200)
                    handle.flush()
            done.set()

        thread = threading.Thread(target=writer)
        # Create the file before the settle check starts, so this test isolates
        # "growing file" from "file not created yet" (covered separately).
        path.write_bytes(b"")
        thread.start()
        try:
            result = fileops.wait_until_settled(
                path, quiet_seconds=0.3, poll_seconds=0.02, timeout_seconds=10
            )
        finally:
            thread.join()
        assert done.is_set()
        assert result.ok
        assert result.size == 6 + 10 * 800
        assert result.waited >= 0.9  # it waited for the writer, not the header

    def test_zero_byte_file_times_out(self, tmp_path):
        path = tmp_path / "empty.png"
        path.write_bytes(b"")
        result = fileops.wait_until_settled(
            path, quiet_seconds=0.05, poll_seconds=0.01, timeout_seconds=0.4
        )
        assert not result.ok

    def test_missing_file_waits_then_times_out(self, tmp_path):
        """A file announced before it exists is waited for, not skipped."""
        result = fileops.wait_until_settled(
            tmp_path / "gone.png", poll_seconds=0.01, timeout_seconds=0.3
        )
        assert (not result.ok) and result.reason == "timeout"

    def test_file_created_late_is_still_processed(self, tmp_path):
        path = tmp_path / "late.png"
        done = threading.Event()

        def writer():
            time.sleep(0.25)
            path.write_bytes(b"payload")
            done.set()

        thread = threading.Thread(target=writer)
        thread.start()
        try:
            result = fileops.wait_until_settled(
                path, quiet_seconds=0.05, poll_seconds=0.01, timeout_seconds=5
            )
        finally:
            thread.join()
        assert done.is_set()
        assert result.ok and result.size == 7

    def test_directory_is_rejected(self, tmp_path):
        folder = tmp_path / "dir.png"
        folder.mkdir()
        result = fileops.wait_until_settled(folder, timeout_seconds=0.2)
        assert (not result.ok) and result.reason == "not_regular"


class TestSafeRead:
    def test_reads_whole_file(self, tmp_path):
        path = tmp_path / "a.png"
        path.write_bytes(b"hello" * 1000)
        assert fileops.read_regular_file(path) == b"hello" * 1000

    def test_refuses_symlink(self, tmp_path):
        target = tmp_path / "secret.png"
        target.write_bytes(b"secret")
        link = tmp_path / "link.png"
        link.symlink_to(target)
        with pytest.raises(fileops.FileMissing):
            fileops.read_regular_file(link)

    def test_refuses_fifo(self, tmp_path):
        fifo = tmp_path / "pipe.png"
        os.mkfifo(fifo)
        with pytest.raises(fileops.FileMissing):
            fileops.read_regular_file(fifo)

    def test_missing(self, tmp_path):
        with pytest.raises(fileops.FileMissing):
            fileops.read_regular_file(tmp_path / "nope.png")


class TestNoDestructiveHelpers:
    def test_module_has_no_delete_api(self):
        names = {n for n in dir(fileops) if not n.startswith("__")}
        lowered = {n.lower() for n in names}
        for forbidden in ("delete", "remove", "rmtree", "trash", "unlink_file"):
            assert forbidden not in lowered

    def test_only_one_unlink_and_it_completes_a_rename(self):
        """The single os.unlink in fileops must be the rename fallback's tail."""
        source = (Path(fileops.__file__)).read_text(encoding="utf-8")
        # Ignore comments/docstrings: only count executable lines.
        occurrences = [
            line.strip()
            for line in source.splitlines()
            if "os.unlink" in line and not line.strip().startswith(("#", "`", "*"))
            and not line.strip().startswith('"')
        ]
        occurrences = [line for line in occurrences if "os.unlink(src)" in line or "os.unlink(" in line]
        assert len(occurrences) == 1, occurrences
        assert "os.unlink(src)" in occurrences[0]


class TestPrimitiveFallbacks:
    """The exclusive rename must degrade to the safe fallback, never to os.rename."""

    def test_missing_symbol_falls_back_to_link(self, tmp_path, monkeypatch):
        from snapsort import fileops as ops

        # Pretend this libc has no renameat2/renamex_np at all.
        monkeypatch.setattr(ops, "_symbol", lambda name: None)
        src = tmp_path / "a.png"
        dst = tmp_path / "b.png"
        src.write_bytes(b"payload")
        ops.rename_no_clobber(src, dst)
        assert dst.read_bytes() == b"payload"
        assert not src.exists()

    def test_fallback_still_refuses_overwrite(self, tmp_path, monkeypatch):
        from snapsort import fileops as ops

        monkeypatch.setattr(ops, "_symbol", lambda name: None)
        src = tmp_path / "a.png"
        dst = tmp_path / "b.png"
        src.write_bytes(b"NEW")
        dst.write_bytes(b"OLD")
        with pytest.raises(FileExistsError):
            ops.rename_no_clobber(src, dst)
        assert dst.read_bytes() == b"OLD"
        assert src.exists()

    def test_exdev_falls_back(self, tmp_path, monkeypatch):
        from snapsort import fileops as ops

        calls = {"n": 0}

        def fake_symbol(name):
            def fn(*args):
                calls["n"] += 1
                import ctypes
                ctypes.set_errno(18)  # EXDEV
                return -1
            return fn

        monkeypatch.setattr(ops, "_symbol", fake_symbol)
        src = tmp_path / "a.png"
        dst = tmp_path / "b.png"
        src.write_bytes(b"data")
        ops.rename_no_clobber(src, dst)
        assert calls["n"] == 1
        assert dst.read_bytes() == b"data"

    def test_darwin_branch_is_selected_on_macos(self, tmp_path, monkeypatch):
        """Simulate sys.platform == 'darwin' and prove renamex_np(RENAME_EXCL) is called."""
        import ctypes
        import sys as _sys

        from snapsort import fileops as ops

        seen = {}

        def fake_symbol(name):
            def fn(src, dst, flags):
                seen["name"] = name
                seen["flags"] = flags
                # Real exclusive rename so the test also checks the result.
                return 0 if _real(src, dst) else -1
            return fn

        def _real(src, dst):
            import os as _os
            try:
                _os.link(src, dst)
            except FileExistsError:
                ctypes.set_errno(17)
                return False
            _os.unlink(src)
            return True

        monkeypatch.setattr(ops, "_symbol", fake_symbol)
        monkeypatch.setattr(_sys, "platform", "darwin")
        src = tmp_path / "a.png"
        dst = tmp_path / "b.png"
        src.write_bytes(b"mac path")
        ops.rename_no_clobber(src, dst)
        assert seen["name"] == "renamex_np"
        assert seen["flags"] == 4  # RENAME_EXCL
        assert dst.read_bytes() == b"mac path"

    def test_darwin_branch_reports_eexist(self, tmp_path, monkeypatch):
        import ctypes
        import sys as _sys

        from snapsort import fileops as ops

        def fake_symbol(name):
            def fn(src, dst, flags):
                ctypes.set_errno(17)  # EEXIST
                return -1
            return fn

        monkeypatch.setattr(ops, "_symbol", fake_symbol)
        monkeypatch.setattr(_sys, "platform", "darwin")
        src = tmp_path / "a.png"
        dst = tmp_path / "b.png"
        src.write_bytes(b"A")
        dst.write_bytes(b"B")
        with pytest.raises(FileExistsError):
            ops.rename_no_clobber(src, dst)
        assert dst.read_bytes() == b"B"
