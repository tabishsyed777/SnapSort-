"""Watch a folder for new screenshots.

Two complementary signal sources feed one FIFO queue:

1. **Polling scanner** (always on). Every ``scan_interval`` seconds the folder is
   listed with ``os.scandir`` and new screenshot names are queued. This is
   immune to the event-loss and network-filesystem issues that plague inotify /
   FSEvents, and it is what makes the "drop a file in while it runs" test pass
   deterministically.
2. **watchdog observer** (when the package is installed). It reduces latency to
   tens of milliseconds for normal Desktops. Events are only used as a *hint*:
   the queue de-duplicates, and the worker still waits for the file to settle
   before reading it, so a CREATE event on a half-written file is harmless.

The scanner also staggers the initial backlog: instead of firing 200 OCR jobs at
once it feeds them in one at a time, which keeps memory flat and the search
server responsive (the worker is a single thread by design).
"""

from __future__ import annotations

import logging
import os
import queue
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from . import fileops, times
from .config import Config, FREE_LIMIT
from .index import Index
from .pipeline import (
    ST_ERROR,
    ST_NEEDS_PRO,
    Pipeline,
    ProcessResult,
    undo_last,
)

log = logging.getLogger(__name__)


@dataclass
class WatchStats:
    queued: int = 0
    processed: int = 0
    renamed: int = 0
    errors: int = 0
    needs_pro: int = 0
    started_at: float = field(default_factory=time.time)

    def as_dict(self) -> dict[str, float | int]:
        return {
            "queued": self.queued,
            "processed": self.processed,
            "renamed": self.renamed,
            "errors": self.errors,
            "needs_pro": self.needs_pro,
            "uptime_seconds": round(time.time() - self.started_at, 1),
        }


class FolderWatcher:
    """Watch ``cfg.watch_dir`` and run the pipeline for each new screenshot."""

    def __init__(
        self,
        cfg: Config,
        index: Index,
        pipeline: Pipeline,
        *,
        scan_interval: float = 2.0,
        on_event: Callable[[ProcessResult], None] | None = None,
    ) -> None:
        self.cfg = cfg
        self.index = index
        self.pipeline = pipeline
        self.scan_interval = scan_interval
        self.on_event = on_event
        self.watch_dir: Path = Path(cfg.watch_dir or ".")
        self.stats = WatchStats()
        self._queue: queue.Queue[Path] = queue.Queue()
        self._known: dict[str, tuple[int, int]] = {}
        self._enqueued: set[str] = set()
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._threads: list[threading.Thread] = []
        self._observer = None
        self._pro_notified = False

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------
    def start(self) -> None:
        self.watch_dir.mkdir(parents=True, exist_ok=True)
        self.index.set_meta("watch_dir", str(self.watch_dir))
        self._seed_known()
        self._threads = [
            threading.Thread(target=self._scan_loop, name="snapsort-scanner", daemon=True),
            threading.Thread(target=self._work_loop, name="snapsort-worker", daemon=True),
        ]
        for thread in self._threads:
            thread.start()
        self._start_observer()
        log.info("watching %s (scan every %.1fs)", self.watch_dir, self.scan_interval)

    def stop(self, timeout: float = 10.0) -> None:
        self._stop.set()
        if self._observer is not None:
            try:
                self._observer.stop()
                self._observer.join(timeout=timeout)
            except Exception:  # pragma: no cover - defensive
                pass
        self._queue.put(Path("/__snapsort_stop__"))
        for thread in self._threads:
            thread.join(timeout=timeout)

    def health(self) -> dict[str, object]:
        return {
            **self.stats.as_dict(),
            "watch_dir": str(self.watch_dir),
            "queue_size": self._queue.qsize(),
            "watchdog": self._observer is not None,
            "alive": not self._stop.is_set(),
        }

    # ------------------------------------------------------------------
    # discovery
    # ------------------------------------------------------------------
    def _seed_known(self) -> None:
        """Remember what is already on disk so a restart does not re-queue history."""
        try:
            for entry in os.scandir(self.watch_dir):
                try:
                    if entry.is_file(follow_symlinks=False):
                        st = entry.stat(follow_symlinks=False)
                        self._known[entry.path] = (st.st_size, st.st_mtime_ns)
                except OSError:
                    continue
        except FileNotFoundError:
            pass

    def backlog(self) -> list[Path]:
        """Unindexed screenshots, newest first.

        Newest first is what the free plan needs: the 50 screenshots that get
        organised are exactly the 50 most recent ones. Use
        ``queue_backlog()`` to enqueue them oldest-first so the last 50 are the
        ones that keep their free slot when the quota runs out.
        """
        candidates = [
            path
            for path in fileops.list_screenshot_candidates(self.watch_dir)
            if str(path) not in self.index.all_paths()
            and not fileops.has_snapsort_date_suffix(path.stem)
        ]
        # Newest first, ties broken by name; ``sort_key`` never uses ctime.
        candidates.sort(key=times.sort_key, reverse=True)
        return candidates

    def queue_backlog(self) -> int:
        """Reserve the free-plan slots, then enqueue every backlog file.

        Order does not change the outcome: whichever 50 screenshots are reserved
        get organised. Newest-first is used so the 50 appear first in the UI.
        """
        backlog = self.backlog()  # newest first; computed once
        self.seed_free_plan(backlog)
        queued = 0
        for path in backlog:
            if self.enqueue(path):
                queued += 1
        return queued

    def seed_free_plan(self, backlog: list[Path]) -> list[Path]:
        """Decide *once* which backlog files may consume a free-plan slot.

        The free plan organises the 50 most recent screenshots. "Most recent" is
        the capture time from :mod:`snapsort.times` (filename timestamp, then
        creation time, then mtime — never ctime). The decision is made here,
        before any OCR, and recorded on the pipeline so the order in which
        files happen to be processed cannot change which ones are organised.
        """
        if self.cfg.pro:
            return []
        remaining = self.cfg.free_limit - self.index.organised_count()
        if remaining <= 0:
            return []
        # ``backlog`` is already newest-first by capture time.
        chosen = backlog[:remaining]
        added = self.pipeline.reserve_for_free_plan(chosen)
        if chosen:
            log.info(
                "free plan: reserved %s slot(s) for the %s most recent screenshots "
                "(newest: %s, oldest: %s)",
                added, len(chosen), chosen[0].name, chosen[-1].name,
            )
        return chosen

    def enqueue(self, path: Path) -> bool:
        """Queue a path once (idempotent; safe to call from any thread)."""
        key = str(path)
        with self._lock:
            if key in self._enqueued:
                return False
            self._enqueued.add(key)
        self.stats.queued += 1
        self._queue.put(path)
        return True

    # ------------------------------------------------------------------
    # worker
    # ------------------------------------------------------------------
    def _work_loop(self) -> None:
        while not self._stop.is_set():
            try:
                path = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if path.name == "__snapsort_stop__":
                break
            try:
                result = self.pipeline.process(path)
            except Exception as exc:  # pragma: no cover - never kill the worker
                log.exception("processing crashed for %s", path)
                self.stats.errors += 1
                result = ProcessResult(ST_ERROR, original_path=path, reason=str(exc))
            finally:
                key = str(path)
                with self._lock:
                    self._enqueued.discard(key)
            self.stats.processed += 1
            if result.status == "renamed":
                self.stats.renamed += 1
            elif result.status == ST_ERROR:
                self.stats.errors += 1
            elif result.status == ST_NEEDS_PRO:
                self.stats.needs_pro += 1
                if not self._pro_notified:
                    self._pro_notified = True
                    log.info(
                        "Free plan organised its first %s screenshots. "
                        "New screenshots are still OCR'd and searchable; "
                        "SnapSort Pro ($4.99–$9.99, one-time) raises the limit.",
                        self.cfg.free_limit,
                    )
            if self.on_event is not None:
                try:
                    self.on_event(result)
                except Exception:  # pragma: no cover - listener must not break us
                    log.exception("on_event listener failed")

    # ------------------------------------------------------------------
    # scanner
    # ------------------------------------------------------------------
    def _scan_once(self) -> int:
        """Queue newly appeared / modified screenshot-named files. Returns count."""
        found = 0
        try:
            entries = list(os.scandir(self.watch_dir))
        except FileNotFoundError:
            return 0
        for entry in entries:
            try:
                if not entry.is_file(follow_symlinks=False):
                    continue
                if not fileops.is_screenshot_name(entry.name):
                    continue
                st = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            signature = (st.st_size, st.st_mtime_ns)
            if self._known.get(entry.path) == signature:
                continue
            # A temp/partial name (.crdownload, .download) is never a screenshot
            # anyway thanks to the extension check; anything else is queued and
            # the worker waits for it to settle before reading.
            self._known[entry.path] = signature
            if self.enqueue(Path(entry.path)):
                found += 1
        return found

    def _scan_loop(self) -> None:
        while not self._stop.is_set():
            try:
                self._scan_once()
            except Exception:  # pragma: no cover - keep scanning forever
                log.exception("scan failed")
            self._stop.wait(self.scan_interval)

    # ------------------------------------------------------------------
    # watchdog observer (optional acceleration)
    # ------------------------------------------------------------------
    def _start_observer(self) -> None:
        try:
            from watchdog.events import FileSystemEventHandler
            from watchdog.observers import Observer
        except Exception:  # pragma: no cover - watchdog is optional
            log.debug("watchdog not available; polling only")
            return

        watcher = self

        class _Handler(FileSystemEventHandler):  # type: ignore[misc]
            def on_created(self, event):  # noqa: D401,ANN001
                watcher._observe(event)

            def on_moved(self, event):  # noqa: ANN001
                watcher._observe(event, moved=True)

            def on_modified(self, event):  # noqa: ANN001
                watcher._observe(event)

        try:
            observer = Observer()
            observer.schedule(_Handler(), str(self.watch_dir), recursive=False)
            observer.daemon = True
            observer.start()
            self._observer = observer
        except Exception:  # pragma: no cover - sandboxed/FSEvents denied
            log.debug("watchdog observer could not start; polling only", exc_info=True)

    def _observe(self, event, moved: bool = False) -> None:  # noqa: ANN001
        if getattr(event, "is_directory", False):
            return
        candidates = []
        if moved:
            candidates.append(getattr(event, "dest_path", ""))
        candidates.append(getattr(event, "src_path", ""))
        for raw in candidates:
            if not raw:
                continue
            path = Path(raw)
            if fileops.is_screenshot_name(path.name):
                self.enqueue(path)


def process_folder(
    cfg: Config,
    index: Index,
    pipeline: Pipeline,
    *,
    folder: Path | None = None,
    limit: int | None = None,
    newest_first: bool = True,
    on_result: Callable[[ProcessResult], None] | None = None,
) -> list[ProcessResult]:
    """One-shot backlog processing (used by ``snapsort reindex`` and tests)."""
    target = Path(folder or cfg.watch_dir or ".")
    paths = [p for p in fileops.list_screenshot_candidates(target) if not fileops.has_snapsort_date_suffix(p.stem)]
    paths.sort(key=times.sort_key, reverse=newest_first)
    if limit is not None:
        paths = paths[:limit]
    results: list[ProcessResult] = []
    for path in reversed(paths):  # process oldest first so plan slots follow upload order
        result = pipeline.process(path)
        results.append(result)
        if on_result is not None:
            on_result(result)
    return results


def default_free_limit(cfg: Config) -> int:
    return cfg.free_limit if not cfg.pro else FREE_LIMIT
