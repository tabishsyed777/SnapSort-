"""Shared pytest fixtures.

Every test runs against a throw-away data directory and a throw-away screenshot
folder. ``SNAPSORT_DATA_DIR`` is redirected by an autouse fixture so a bug in a
test can never touch the developer's real ``~/Library/Application Support/SnapSort``
index or their real Desktop.

OCR: the default engine is ``text`` (deterministic sidecars) so naming, search,
undo and quota logic are tested quickly and precisely. The real OCR engines are
 tested separately in ``test_ocr_real.py`` (RapidOCR, ~2 s per screenshot).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from screenshots import FIXTURES, render, write_fixture_set  # noqa: E402


@pytest.fixture(autouse=True)
def _quiet_background_logging():
    """Watcher threads log while pytest swaps captured streams; keep the output clean."""
    import logging

    root = logging.getLogger()
    previous = root.level
    root.setLevel(logging.CRITICAL)
    yield
    root.setLevel(previous)


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path_factory, monkeypatch):
    """Force every test into its own app-support directory."""
    data = tmp_path_factory.mktemp("snapsort-data")
    monkeypatch.setenv("SNAPSORT_DATA_DIR", str(data))
    yield data


@pytest.fixture
def cfg_factory(tmp_path, monkeypatch):
    """Build a Config pointed at a temp watch folder."""
    from snapsort.config import load_config

    def make(*, watch: Path | None = None, **overrides):
        folder = watch or (tmp_path / "shots")
        folder.mkdir(parents=True, exist_ok=True)  # idempotent: the shots fixture may be first
        defaults = dict(
            watch_dir=folder,
            ocr_engine="text",
            quiet_writes_seconds=0.05,
            settle_poll_seconds=0.02,
            max_wait_seconds=5.0,
        )
        defaults.update(overrides)
        return load_config().with_overrides(**defaults)

    return make


@pytest.fixture
def shots(tmp_path):
    """The screenshot folder (same path ``cfg_factory`` watches)."""
    folder = tmp_path / "shots"
    folder.mkdir(exist_ok=True)
    return folder


UNSET = object()


@pytest.fixture
def make_screenshot(shots):
    """Render one fixture by key, with a macOS-style filename."""
    from datetime import datetime, timedelta

    from screenshots import Fixture

    counter = {"n": 0}

    def make(key: str = "payment_error", *, name: str | None = None, image: bool = False,
             heading: str | None = UNSET, body: list[str] | None = UNSET,
             confidence: float | None = None) -> Path:
        fixture = FIXTURES.get(key)
        if heading is not UNSET or body is not UNSET:
            fixture = Fixture(
                key,
                (fixture.heading if fixture else None) if heading is UNSET else heading,
                (list(fixture.body) if fixture else []) if body is UNSET else (body or []),
                menu_bar=fixture.menu_bar if fixture else True,
                confidence=confidence if confidence is not None else 0.98,
            )
        elif confidence is not None and fixture is not None:
            fixture = Fixture(key, fixture.heading, list(fixture.body), fixture.menu_bar, fixture.width,
                              fixture.height, confidence)
        assert fixture is not None
        when = datetime(2026, 12, 13, 0, 15, 0) + timedelta(minutes=counter["n"])
        counter["n"] += 1
        filename = name or f"Screenshot {when:%Y-%m-%d at %H.%M}.{counter['n']:02d}.png"
        return render(fixture, shots / filename, image=image)

    return make


@pytest.fixture
def app(cfg_factory):
    """A SnapSortApp with the sidecar engine (no watcher threads)."""
    from snapsort.services import SnapSortApp

    cfg = cfg_factory()
    app = SnapSortApp(cfg, start_watcher=False)
    yield app
    app.close()
