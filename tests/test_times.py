"""Capture-time rules: filename timestamp -> creation time -> mtime (never ctime)."""

from __future__ import annotations

import os
import time
from datetime import datetime

import pytest

from snapsort import times


class TestFilenameTime:
    @pytest.mark.parametrize(
        "name",
        [
            "Screenshot 2026-12-13 at 00.15.10.png",
            "Screenshot 2026-12-13 at 00.15.10 (2).png",
            "Screen Shot 2026-12-13 at 00.15.10.png",
            "CleanShot 2026-12-13 at 00.15.10@2x.png",
            "Screenshot 2026-12-13 at 00.15.10 copy.png",
            "screenshot 2026-12-13 at 00.15.10.PNG",
        ],
    )
    def test_macos_names(self, name):
        assert times.filename_time(name) == datetime(2026, 12, 13, 0, 15, 10)

    def test_snapsort_output_name(self):
        assert times.filename_time("Payment-failed_2026-12-13_0015.png") == datetime(
            2026, 12, 13, 0, 15
        )

    def test_sequence_suffix_variant(self):
        assert times.filename_time("Invoice_2026-12-13_0015-2.png") == datetime(
            2026, 12, 13, 0, 15
        )

    @pytest.mark.parametrize(
        "name",
        ["holiday photo.png", "Screenshot.png", "Screenshot 2026-12-13.png", "IMG_4021.HEIC"],
    )
    def test_names_without_a_time(self, name):
        assert times.filename_time(name) is None


class TestCaptureTimeOrder:
    def test_filename_beats_creation_and_mtime(self, tmp_path):
        path = tmp_path / "Screenshot 2026-12-13 at 00.15.10.png"
        path.write_bytes(b"x")
        old = time.mktime((2020, 1, 1, 0, 0, 0, 0, 0, -1))
        os.utime(path, (old, old))
        assert times.capture_time(path) == datetime(2026, 12, 13, 0, 15, 10).timestamp()

    def test_creation_time_used_when_name_has_none(self, tmp_path):
        path = tmp_path / "Screenshot without a date.png"
        path.write_bytes(b"x")
        old = time.mktime((2021, 6, 1, 12, 0, 0, 0, 0, -1))
        os.utime(path, (old, old))
        stamp = times.capture_time(path)
        creation = times.creation_time(path)
        if creation is not None:
            # Birth time wins over the (older) mtime we just set.
            assert stamp == pytest.approx(creation, abs=1)
        else:
            assert stamp == pytest.approx(old, abs=1)

    def test_ctime_is_never_used(self, tmp_path):
        """A file whose ctime is 'now' but whose name says 2020 must sort as 2020."""
        path = tmp_path / "Screenshot 2020-01-01 at 09.00.00.png"
        path.write_bytes(b"x")
        assert times.capture_time(path) < datetime(2021, 1, 1).timestamp()
        # Touch metadata: ctime moves, capture_time must not.
        before = times.capture_time(path)
        os.utime(path, None)
        assert os.stat(path).st_ctime > datetime(2021, 1, 1).timestamp()
        assert times.capture_time(path) == before

    def test_sort_key_is_deterministic(self, tmp_path):
        a = tmp_path / "Screenshot 2026-12-13 at 00.15.10.png"
        b = tmp_path / "Screenshot 2026-12-13 at 00.15.10 (2).png"
        a.write_bytes(b"a")
        b.write_bytes(b"b")
        assert times.sort_key(a) != times.sort_key(b)
        assert times.sort_key(a) == times.sort_key(a)
        # Equal capture times fall back to the name, so ordering is stable.
        assert times.capture_time(a) == times.capture_time(b)
        first, second = sorted([b, a], key=times.sort_key)
        assert {first, second} == {a, b}
        assert first.name.endswith("(2).png")  # "(" sorts before the extension
