#!/usr/bin/env python3
"""Proof that the free plan organises exactly the 50 *newest* screenshots.

    python scripts/check_free_limit.py            # 200 files, newest 50 renamed
    python scripts/check_free_limit.py --count 80 --limit 20

"Newest" is the capture time from ``snapsort.times``: the timestamp in the
filename first, then the file's creation time, then mtime. ``ctime`` is never
used. To prove the filename really wins, this script deliberately sets the
filesystem clocks *against* the filenames:

* even-indexed files have OLD names but brand-new mtime/ctime,
* odd-indexed files have NEW names but a 2020 mtime.

A ctime- or mtime-based implementation would therefore rename the wrong set.
Only the filenames' own timestamps produce the expected answer.

Everything runs on freshly rendered copies in a temporary directory; the real
Desktop and the real SnapSort index are never touched.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--count", type=int, default=200)
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--engine", default="text", choices=["text", "rapidocr"])
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args(argv)

    workspace = Path(tempfile.mkdtemp(prefix="snapsort-freeplan-"))
    os.environ["SNAPSORT_DATA_DIR"] = str(workspace / "data")

    from screenshots import Fixture, render
    from snapsort import times
    from snapsort.config import load_config
    from snapsort.index import Index
    from snapsort.ocr import get_engine
    from snapsort.pipeline import Pipeline
    from snapsort.watcher import FolderWatcher

    shots = workspace / "shots"
    shots.mkdir(parents=True)
    base = datetime(2026, 11, 1, 8, 0, 0)
    expected: dict[str, int] = {}
    paths: list[Path] = []
    for i in range(args.count):
        when = base + timedelta(minutes=17 * i)
        name = f"Screenshot {when:%Y-%m-%d at %H.%M.%S}.png"
        expected[name] = i
        paths.append(render(Fixture("f", f"Topic number {i}", ["Body copy here"]),
                            shots / name, image=(args.engine != "text")))

    ancient = datetime(2020, 1, 1).timestamp()
    fresh = time.time() - 60
    for i, path in enumerate(paths):
        fake = fresh if i % 2 == 0 else ancient
        for candidate in (path, Path(str(path) + ".txt")):
            if candidate.exists():
                os.utime(candidate, (fake, fake))

    cfg = load_config().with_overrides(
        watch_dir=shots, ocr_engine=args.engine, free_limit=args.limit,
        quiet_writes_seconds=0.02, settle_poll_seconds=0.01,
    )
    index = Index(cfg.db_path)
    pipeline = Pipeline(cfg, index, get_engine(cfg))
    watcher = FolderWatcher(cfg, index, pipeline)
    watcher.watch_dir = shots
    backlog = watcher.backlog()
    watcher.seed_free_plan(backlog)
    print(f"count={args.count} limit={args.limit} engine={args.engine}")
    print(f"reserved slots: {len(pipeline.reserved_paths)}")

    started = time.time()
    processed = 0
    for path in reversed(backlog):  # oldest first: order must not matter
        pipeline.process(path)
        processed += 1
    elapsed = time.time() - started

    rows = [
        (Path(row[0]).name, row[1])
        for row in _query(cfg.db_path, "SELECT original_path, rename_status FROM files")
    ]
    renamed = sorted(expected[name] for name, status in rows if status == "renamed")
    kept = sorted(expected[name] for name, status in rows if status == "needs_pro")
    want = list(range(args.count - args.limit, args.count))

    print(f"processed {processed} files in {elapsed:.1f}s")
    print(f"renamed:   {len(renamed)} (indices {renamed[0]}..{renamed[-1]})" if renamed else "renamed: 0")
    print(f"kept name: {len(kept)} (indices {kept[0]}..{kept[-1]})" if kept else "kept name: 0")

    checks = {
        f"exactly {args.limit} renamed": len(renamed) == args.limit,
        f"renamed set is the newest {args.limit}": renamed == want,
        f"the other {args.count - args.limit} keep their names": kept == list(range(args.count - args.limit)),
        "indexed every file": len(rows) == args.count,
    }
    print()
    for label, ok in checks.items():
        print(f"  [{'PASS' if ok else 'FAIL'}] {label}")

    # Show that the filename, not ctime, decided it.
    sample_old_name = paths[10]
    sample_new_name = paths[-5]
    print()
    print("clock-vs-name evidence:")
    for path in (sample_old_name, sample_new_name):
        print(f"  {path.name}")
        print(f"    filename timestamp : {times.filename_time(path.name)}")
        print(f"    capture_time()     : {datetime.fromtimestamp(times.capture_time(path))}")
        stat = os.stat(path) if path.exists() else None
        print(f"    mtime              : {datetime.fromtimestamp(stat.st_mtime) if stat else 'renamed away'}")
        print(f"    (ctime ignored)       {datetime.fromtimestamp(stat.st_ctime) if stat else '-'}")

    if not args.keep:
        shutil.rmtree(workspace, ignore_errors=True)
    else:
        print(f"\nworkspace kept: {workspace}")
    return 0 if all(checks.values()) else 1


def _query(db: Path, sql: str):
    import sqlite3

    conn = sqlite3.connect(db)
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
