"""The processing pipeline: settle -> OCR -> choose name -> exclusive rename -> index.

Invariants:

* Only files matching the screenshot prefixes are ever considered.
* A file is only read after :func:`fileops.wait_until_settled` says it is done.
* The rename is exclusive (no overwrite) and collisions get ``-2``, ``-3`` …
* If OCR finds nothing worth using, the file keeps a plain dated name — we never
  invent a name and never leave it without a date suffix.
* Any filesystem error leaves the file exactly where it was (status ``error``)
  and the index still has its OCR text, so search keeps working.
* The free plan organises at most ``FREE_LIMIT`` screenshots (the 50 most recent).
  Beyond that OCR still runs, the file is searchable, and it keeps its original
  name until the user upgrades. This is a *limit*, never a delete.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable

from . import fileops, times
from .config import Config
from .index import FileRecord, Index
from .naming import (
    NameDecision,
    OcrLine,
    choose_heading,
    dated_filename,
    normalize_text,
)
from .ocr import OcrEngine, OcrResult

log = logging.getLogger(__name__)

# Statuses stored in ``files.rename_status``.
ST_PENDING = "pending"
ST_RENAMED = "renamed"
ST_UNCHANGED = "unchanged"
ST_NEEDS_PRO = "needs_pro"
ST_SKIPPED = "skipped"
ST_ERROR = "error"
ST_EXISTING = "existing"
ST_MOVED = "moved_away"


@dataclass
class ProcessResult:
    status: str
    file_id: int | None = None
    original_path: Path | None = None
    new_path: Path | None = None
    reason: str = ""
    ocr: OcrResult | None = None
    decision: NameDecision | None = None
    duration: float = 0.0

    @property
    def renamed(self) -> bool:
        return self.status == ST_RENAMED


class Pipeline:
    """Processes screenshots into the index. One instance per process is fine."""

    def __init__(self, cfg: Config, index: Index, engine: OcrEngine, *, lock=None) -> None:
        self.cfg = cfg
        self.index = index
        self.engine = engine
        self._lock = lock  # optional threading.Lock shared with the watcher
        # Paths the watcher reserved against the free-plan quota before any
        # processing started (see FolderWatcher.seed_free_plan).
        self.reserved_paths: set[str] = set()

    # ------------------------------------------------------------------
    # public API
    # ------------------------------------------------------------------
    def process(self, path: Path, *, original_path: Path | None = None) -> ProcessResult:
        """OCR (if needed), rename (if allowed) and index one screenshot."""
        if self._lock is not None:
            with self._lock:
                return self._process_locked(path, original_path=original_path)
        return self._process_locked(path, original_path=original_path)

    def _process_locked(self, path: Path, *, original_path: Path | None = None) -> ProcessResult:
        started = time.monotonic()
        path = Path(path)
        if not fileops.is_screenshot_name(path.name):
            return ProcessResult(ST_SKIPPED, original_path=path, reason="not a screenshot name")
        if not path.is_file():
            return ProcessResult(ST_SKIPPED, original_path=path, reason="not a regular file")

        # 1. Wait for the writer (Finder/Finder share, screen capture) to finish.
        settled = fileops.wait_until_settled(
            path,
            quiet_seconds=self.cfg.quiet_writes_seconds,
            poll_seconds=self.cfg.settle_poll_seconds,
            timeout_seconds=self.cfg.max_wait_seconds,
        )
        if not settled.ok:
            return ProcessResult(
                ST_SKIPPED,
                original_path=path,
                reason=f"not settled: {settled.reason}",
                duration=time.monotonic() - started,
            )

        # 2. Read once; hash gives us duplicate detection and torn-read safety.
        try:
            blob = fileops.read_regular_file(path)
        except fileops.FileMissing as exc:
            return ProcessResult(ST_SKIPPED, original_path=path, reason=str(exc))
        except OSError as exc:
            log.warning("read failed for %s: %s", path, exc)
            return ProcessResult(ST_ERROR, original_path=path, reason=f"read failed: {exc}")
        digest = fileops.sha256_of(blob)

        try:
            st = path.stat()
        except OSError:
            return ProcessResult(ST_SKIPPED, original_path=path, reason="vanished")
        size, mtime = st.st_size, st.st_mtime

        existing = self.index.find_by_path(path)
        record = self.index.upsert_pending(
            path,
            original_path=original_path or (Path(existing.original_path) if existing and existing.original_path else path),
            size=size,
            mtime=mtime,
        )
        assert record is not None

        # 3. Skip work for content we already OCR'd (e.g. Finder "duplicate").
        duplicate = self.index.find_by_hash(digest)
        if duplicate is not None and duplicate.id != record.id and duplicate.text:
            self.index.save_ocr(
                record.id,
                text=duplicate.text,
                heading=duplicate.heading,
                confidence=duplicate.confidence,
                engine=duplicate.engine,
                content_hash=digest,
            )
            return self._finalize(
                record,
                path,
                Decision(duplicate.heading or "", duplicate.text, duplicate.confidence, "duplicate"),
                started=started,
            )

        # 4. OCR on device.
        ocr = self.engine.recognize(path)
        if not ocr.ok:
            log.info("OCR unavailable for %s: %s", path, ocr.error)
            return ProcessResult(
                ST_ERROR,
                file_id=record.id,
                original_path=path,
                reason=f"ocr failed: {ocr.error}",
                ocr=ocr,
                duration=time.monotonic() - started,
            )
        text = _join_lines(ocr.lines)
        decision = self._decide(ocr.lines, ocr)
        self.index.save_ocr(
            record.id,
            text=text,
            heading=decision.words or None,
            confidence=_avg_conf(ocr.lines),
            engine=ocr.engine,
            content_hash=digest,
        )
        return self._finalize(
            record,
            path,
            decision,
            ocr=ocr,
            started=started,
        )

    def rescan(self, path: Path) -> ProcessResult:
        """Process a file that is already indexed (e.g. interrupted earlier)."""
        return self.process(path)

    # ------------------------------------------------------------------
    # internals
    # ------------------------------------------------------------------
    def _decide(self, lines: list[OcrLine], ocr: OcrResult) -> "Decision":
        if not lines:
            return Decision("", "", None, "empty_ocr")
        heading = choose_heading(
            lines,
            max_lines=self.cfg.heading_lines,
            min_confidence=self.cfg.min_confidence,
        )
        if heading.is_fallback:
            return Decision("", normalize_text(" ".join(line.text for line in lines)), None, "fallback")
        return Decision(heading.words, heading.token, _avg_conf(lines), heading.kind)

    def _finalize(
        self,
        record: FileRecord,
        path: Path,
        decision: "Decision",
        *,
        ocr: OcrResult | None = None,
        started: float | None = None,
    ) -> ProcessResult:
        started = started if started is not None else time.monotonic()

        # Re-read the record: duplicate path may have updated the heading.
        current = self.index.get_file(record.id) or record

        # 4b. Already organised (dated suffix from a previous run)? Keep the
        #     name, skip the quota entirely, but keep the OCR text in the index.
        extension = fileops.extension_of(path.name)
        if fileops.has_snapsort_date_suffix(path.stem) and not decision.words:
            self.index.finish_file(current.id, path=path, status=ST_EXISTING)
            return ProcessResult(
                ST_EXISTING, file_id=current.id, original_path=path, new_path=path,
                reason="already organised", ocr=ocr, duration=time.monotonic() - started,
            )

        # 5. Free plan quota: organise the 50 most recent screenshots.
        #
        #    Who counts as "most recent" is decided once, by capture time
        #    (filename timestamp -> creation time -> mtime, never ctime), and
        #    the watcher reserves those slots before processing anything
        #    (see FolderWatcher.seed_free_plan). Processing order therefore
        #    cannot change *which* 50 get organised. Files that arrive later
        #    are planned live, newest-first.
        #
        #    Everything beyond the quota is still OCR'd, indexed and
        #    searchable; it simply keeps its original name.
        slot = self.index.plan_slot_of(current.id)
        if slot is None:
            reserved = self._consume_reservation(path)
            if not reserved:
                # Slots promised to reserved screenshots still count, so a file
                # arriving while the backlog is being worked cannot steal them.
                available = (
                    self.cfg.free_limit
                    - self.index.organised_count()
                    - len(self.reserved_paths)
                )
                if not self.cfg.pro and available <= 0:
                    self.index.set_status(current.id, ST_NEEDS_PRO)
                    return ProcessResult(
                        ST_NEEDS_PRO,
                        file_id=current.id,
                        original_path=path,
                        new_path=path,
                        reason=(
                            f"free plan: {self.index.organised_count()}"
                            f"/{self.cfg.free_limit} organised"
                        ),
                        ocr=ocr,
                        duration=time.monotonic() - started,
                    )
                # Reserve now (idempotent) so a concurrent worker cannot consume
                # the same slot twice.
                slot = self.index.grant_plan_slot(current.id)
            else:
                slot = self.index.grant_plan_slot(current.id)

        # 6. Choose the target name.
        when = _screenshot_time(path)
        words = decision.words

        target_name = dated_filename(words, when, extension, counter=1)
        target = fileops.unique_destination(
            path.parent,
            Path(target_name).stem,
            extension,
            reserved=self._reserved_for(decision.words),
        )
        if target == path:
            self.index.finish_file(current.id, path=path, status=ST_UNCHANGED)
            return ProcessResult(
                ST_UNCHANGED, file_id=current.id, original_path=path, new_path=path,
                reason="name already optimal", ocr=ocr, duration=time.monotonic() - started,
            )

        # 7. Exclusive rename; on race, pick the next free suffix.
        original = original_path_of(current, path)
        final_target: Path | None = None
        last_error: OSError | None = None
        for _attempt in range(50):
            try:
                fileops.rename_no_clobber(path, target)
                final_target = target
                break
            except FileExistsError:
                target = fileops.unique_destination(
                    path.parent,
                    Path(target_name).stem,
                    extension,
                    reserved=self._reserved_for(decision.words) | {target.name},
                )
                continue
            except OSError as exc:
                last_error = exc
                break

        if final_target is None:
            self.index.set_status(current.id, ST_ERROR)
            reason = "rename failed" + (f": {last_error}" if last_error else "")
            log.warning("%s for %s", reason, path)
            return ProcessResult(
                ST_ERROR, file_id=current.id, original_path=path, new_path=path,
                reason=reason, ocr=ocr, duration=time.monotonic() - started,
            )

        self.index.finish_file(
            current.id,
            path=final_target,
            status=ST_RENAMED,
            original_path=original,
        )
        self.index.record_rename(
            file_id=current.id,
            original_path=path,
            new_path=final_target,
            reason="auto" if not decision.kind == "duplicate" else "duplicate",
        )
        log.info("renamed %s -> %s", path.name, final_target.name)
        return ProcessResult(
            ST_RENAMED,
            file_id=current.id,
            original_path=path,
            new_path=final_target,
            reason=decision.kind,
            ocr=ocr,
            duration=time.monotonic() - started,
        )

    def reserve_for_free_plan(self, paths: Iterable[Path]) -> int:
        """Promise free-plan slots to *paths* (decided before any OCR runs)."""
        added = 0
        for path in paths:
            key = str(path)
            if key not in self.reserved_paths:
                self.reserved_paths.add(key)
                added += 1
        return added

    def _consume_reservation(self, path: Path) -> bool:
        """True when *path* had a reserved slot; the reservation is then spent."""
        key = str(path)
        if key in self.reserved_paths:
            self.reserved_paths.discard(key)
            return True
        return False

    def _reserved_for(self, _words: str = "") -> set[str]:
        """Names already indexed in the same folder (case-insensitive)."""
        folder_names: set[str] = set()
        # Cheap guard: the DB is the source of truth for names we gave out.
        for hit in self.index.recent(limit=5000):
            folder_names.add(Path(hit.path).name.casefold())
        return folder_names


@dataclass
class Decision:
    words: str
    text: str
    confidence: float | None
    kind: str  # heading | fallback | duplicate | empty_ocr


def _join_lines(lines: Iterable[OcrLine]) -> str:
    return "\n".join(line.text.strip() for line in lines if line.text.strip())


def _avg_conf(lines: list[OcrLine]) -> float | None:
    if not lines:
        return None
    return sum(line.confidence for line in lines) / len(lines)


def _screenshot_time(path: Path) -> datetime:
    """Date suffix = when the screenshot was taken (filename ts, then birth time)."""
    return times.capture_datetime(path)


def original_path_of(record: FileRecord, current: Path) -> Path:
    if record.original_path:
        return Path(record.original_path)
    return current


def build_engine(cfg: Config) -> OcrEngine:
    from .ocr import get_engine

    return get_engine(cfg)


class UndoError(Exception):
    pass


@dataclass
class UndoOutcome:
    requested: int
    undone: list[tuple[str, str]]        # (new name, restored original name)
    skipped: list[tuple[str, str]]       # (new path, reason)


def undo_last(index: Index, count: int = 1, *, lock: threading.Lock | None = None) -> UndoOutcome:
    if lock is not None:
        with lock:
            return _undo_locked(index, count)
    return _undo_locked(index, count)


def _undo_locked(index: Index, count: int) -> UndoOutcome:
    """Undo the last *count* renames, restoring the original name.

    Safety:
      * If the original name has been taken in the meantime, a ``-2`` suffix is
        used; the existing file is never overwritten.
      * If the renamed file is gone, that entry is skipped (and reported).
      * Every successful undo is marked so it is not offered twice.
    """
    records = index.undoable_renames(limit=count)
    outcome = UndoOutcome(requested=count, undone=[], skipped=[])
    for record in records:
        new_path = Path(record.new_path)
        if not new_path.exists():
            outcome.skipped.append((record.new_path, "file is no longer at the renamed path"))
            continue
        original = Path(record.original_path)
        target_name = original.name
        target = fileops.unique_destination(original.parent, Path(target_name).stem,
                                            fileops.extension_of(target_name))
        try:
            fileops.rename_no_clobber(new_path, target)
        except FileExistsError:
            outcome.skipped.append((record.new_path, "original name is taken"))
            continue
        except OSError as exc:
            outcome.skipped.append((record.new_path, f"rename failed: {exc}"))
            continue
        index.mark_undone(record.id, restored_path=target)
        if record.file_id is not None:
            index.update_path(record.file_id, target, ST_UNCHANGED)
        outcome.undone.append((record.new_name, target.name))
    return outcome
