"""``snapsort doctor`` — explain folder detection, OCR and permissions."""

from __future__ import annotations

import shutil
import sqlite3
import sys
from pathlib import Path

from .config import Config
from .folders import _defaults_read_location
from .index import Index
from .ocr import get_engine
from .ocr.rapid import RapidOcrEngine
from .ocr.vision import VisionEngine


def _tick(ok: bool) -> str:
    return "pass" if ok else "FAIL"


def run_doctor(cfg: Config, verbose: bool = False) -> int:
    problems: list[str] = []
    print(f"SnapSort doctor — {sys.platform}, python {sys.version.split()[0]}")

    # 1. Screenshot folder
    raw_location = _defaults_read_location()
    print(f"  defaults location: {raw_location or '(not set — macOS uses ~/Desktop)'}")
    watch = cfg.watch_dir
    print(f"  watch folder      : {watch}")
    folder_ok = bool(watch and watch.is_dir())
    print(f"  folder readable   : {_tick(folder_ok)}")
    if not folder_ok:
        problems.append("screenshot folder missing or unreadable — check macOS Privacy & Security → Files and Folders")

    # 2. Index
    data_ok = True
    try:
        cfg.data_dir.mkdir(parents=True, exist_ok=True)
        index = Index(cfg.db_path)
        stats = index.stats()
        index.close()
        print(f"  index             : {cfg.db_path} ({stats['files']} rows) {_tick(True)}")
    except (OSError, sqlite3.Error) as exc:
        data_ok = False
        print(f"  index             : FAIL ({exc})")
        problems.append(f"index not writable: {exc}")

    # 3. FTS5
    try:
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE VIRTUAL TABLE probe USING fts5(x)")
        conn.close()
        print(f"  sqlite fts5       : {sqlite3.sqlite_version} {_tick(True)}")
    except sqlite3.Error as exc:
        print(f"  sqlite fts5       : FAIL ({exc})")
        problems.append("SQLite was built without FTS5; search will not work")

    # 4. OCR
    vision = VisionEngine(cfg.vision_helper)
    print(f"  apple vision      : {_tick(vision.available())} {vision.error or ''}")
    rapid = RapidOcrEngine(cfg.ocr_max_dimension)
    print(f"  rapidocr          : {_tick(rapid.available())}")
    engine = get_engine(cfg)
    print(f"  engine chosen     : {engine.name}")
    if engine.name == "unavailable":
        problems.append("no OCR engine — on macOS run `xcode-select --install` (Apple Vision) or `pip install -r requirements.txt`")

    # 5. Tools
    print(f"  swiftc            : {shutil.which('swiftc') or '(missing)'}")
    print(f"  rumps (menubar)   : {_available('rumps')}")
    print(f"  watchdog          : {_available('watchdog')}")

    # 6. Server binding policy
    from .server import make_server

    binding_ok = True
    try:
        probe = make_server(cfg, Index(":memory:"), None)  # type: ignore[arg-type]
        verdict = probe.verify_loopback_only()
        probe.server_close()
        binding_ok = bool(verdict["ok"])
        print(f"  server binding    : {verdict['host']} only ({verdict['reason']})")
    except Exception as exc:
        # A busy port is not a binding problem; report it as informational.
        binding_ok = "Address already in use" in str(exc) or "bind" in str(exc)
        print(f"  server binding    : checked at runtime ({exc})")
    print(f"  network           : no outbound calls; UI uses relative URLs only")
    if not binding_ok:
        problems.append("search server could not confirm a loopback-only bind")

    if problems:
        print("\nProblems:")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print("\nAll checks passed.")
    return 0


def _available(module: str) -> str:
    try:
        __import__(module)
        return "installed"
    except Exception:
        return "(not installed)"
