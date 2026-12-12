"""SQLite index for SnapSort — one file in the app-support directory.

Tables
------
``files``      one row per indexed screenshot: current path, original path,
               hash, size, mtime, OCR text, chosen heading, confidence, engine,
               plan slot.
``files_fts``  FTS5 virtual table (contentless-ish: we manage the text
               ourselves) with an ``external content`` layout so we keep a
               single source of truth.
``renames``    every rename ever made: original path/name, new path/name,
               timestamp and whether it can still be undone. This is what
               powers "Undo last rename" / "Undo last N".
``meta``       schema version and other small key/value pairs.

Undo semantics: nothing is ever deleted from ``renames``; undo simply performs
the reverse exclusive rename and marks the row undone. Original names therefore
survive even if the index is restored from a backup.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterator, Sequence

SCHEMA_VERSION = 1

_SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS files (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    path          TEXT NOT NULL UNIQUE,
    original_path TEXT,
    name          TEXT NOT NULL,
    folder        TEXT NOT NULL,
    hash          TEXT,
    size          INTEGER NOT NULL DEFAULT 0,
    mtime         REAL NOT NULL DEFAULT 0,
    text          TEXT NOT NULL DEFAULT '',
    heading       TEXT,
    confidence    REAL,
    engine        TEXT,
    rename_status TEXT NOT NULL DEFAULT 'pending',
    plan_slot     INTEGER,
    first_seen    REAL NOT NULL,
    indexed_at    REAL NOT NULL,
    ocr_at        REAL
);

CREATE INDEX IF NOT EXISTS idx_files_plan ON files(plan_slot);
CREATE INDEX IF NOT EXISTS idx_files_hash ON files(hash);
CREATE INDEX IF NOT EXISTS idx_files_folder ON files(folder);

CREATE VIRTUAL TABLE IF NOT EXISTS files_fts USING fts5(
    text,
    name,
    heading,
    content='files',
    content_rowid='id',
    tokenize='unicode61 remove_diacritics 2',
    prefix='2 3'
);

CREATE TRIGGER IF NOT EXISTS files_ai AFTER INSERT ON files BEGIN
    INSERT INTO files_fts(rowid, text, name, heading)
    VALUES (new.id, new.text, new.name, COALESCE(new.heading, ''));
END;

CREATE TRIGGER IF NOT EXISTS files_ad AFTER DELETE ON files BEGIN
    INSERT INTO files_fts(files_fts, rowid, text, name, heading)
    VALUES ('delete', old.id, old.text, old.name, COALESCE(old.heading, ''));
END;

CREATE TRIGGER IF NOT EXISTS files_au AFTER UPDATE ON files BEGIN
    INSERT INTO files_fts(files_fts, rowid, text, name, heading)
    VALUES ('delete', old.id, old.text, old.name, COALESCE(old.heading, ''));
    INSERT INTO files_fts(rowid, text, name, heading)
    VALUES (new.id, new.text, new.name, COALESCE(new.heading, ''));
END;

CREATE TABLE IF NOT EXISTS renames (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    file_id        INTEGER REFERENCES files(id) ON DELETE SET NULL,
    original_name  TEXT NOT NULL,
    original_path  TEXT NOT NULL,
    new_name       TEXT NOT NULL,
    new_path       TEXT NOT NULL,
    renamed_at     REAL NOT NULL,
    undone_at      REAL,
    undo_target    TEXT,
    reason         TEXT
);

CREATE INDEX IF NOT EXISTS idx_renames_time ON renames(renamed_at);
CREATE INDEX IF NOT EXISTS idx_renames_undone ON renames(undone_at);
"""


@dataclass
class FileRecord:
    id: int
    path: str
    name: str
    original_path: str | None
    text: str
    heading: str | None
    confidence: float | None
    engine: str | None
    rename_status: str
    plan_slot: int | None
    size: int
    mtime: float


@dataclass
class RenameRecord:
    id: int
    file_id: int | None
    original_name: str
    original_path: str
    new_name: str
    new_path: str
    renamed_at: float
    undone_at: float | None

    @property
    def renamed_at_dt(self) -> datetime:
        return datetime.fromtimestamp(self.renamed_at)


@dataclass
class SearchHit:
    id: int
    path: str
    name: str
    heading: str | None
    snippet: str
    score: float
    rename_status: str
    #: Same text with \x01/\x02 around the matched span (FTS5 markers).
    snippet_marked: str = ""


class Index:
    """Thread-safe-ish SQLite wrapper (one connection guarded by a lock)."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False, timeout=30)
        self._conn.row_factory = sqlite3.Row
        with self._lock, self._conn:
            self._conn.executescript(_SCHEMA)
            self._conn.execute(
                "INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )
            self._conn.execute(
                "INSERT OR IGNORE INTO meta(key, value) VALUES ('created_at', ?)",
                (str(time.time()),),
            )
            # Baseline for the free-plan slot assignment.
            self._conn.execute(
                "INSERT OR IGNORE INTO meta(key, value) VALUES ('baseline_ready', '0')"
            )

    # -- lifecycle -------------------------------------------------------
    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def __enter__(self) -> "Index":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            with self._conn:
                yield self._conn

    # -- meta ------------------------------------------------------------
    def get_meta(self, key: str, default: str | None = None) -> str | None:
        with self._lock:
            row = self._conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def set_meta(self, key: str, value: str) -> None:
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO meta(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )

    # -- plan quota (free tier) ------------------------------------------
    # ``plan_slot`` is the 1-based position of an *organised* screenshot within
    # this install. The free plan allows at most ``FREE_LIMIT`` of them: the
    # first N screenshots SnapSort organises are the N most recent ones, because
    # the backlog is queued newest-first. Files beyond the quota are still
    # OCR'd, indexed and searchable — they simply keep their original name.
    def organised_count(self) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS c FROM files WHERE plan_slot IS NOT NULL"
            ).fetchone()
        return int(row["c"])

    def plan_slot_of(self, file_id: int) -> int | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT plan_slot FROM files WHERE id = ?", (file_id,)
            ).fetchone()
        return None if row is None else row["plan_slot"]

    def grant_plan_slot(self, file_id: int) -> int:
        """Reserve the next quota slot for *file_id* (idempotent)."""
        with self.transaction() as conn:
            row = conn.execute("SELECT plan_slot FROM files WHERE id = ?", (file_id,)).fetchone()
            if row is None:
                raise KeyError(file_id)
            if row["plan_slot"] is not None:
                return int(row["plan_slot"])
            max_row = conn.execute(
                "SELECT COALESCE(MAX(plan_slot), 0) AS m FROM files WHERE plan_slot IS NOT NULL"
            ).fetchone()
            slot = int(max_row["m"]) + 1
            conn.execute("UPDATE files SET plan_slot = ? WHERE id = ?", (slot, file_id))
        return slot

    def count_planned(self) -> int:
        return self.organised_count()

    # -- files -----------------------------------------------------------
    def upsert_pending(
        self,
        path: Path,
        *,
        original_path: Path | None = None,
        size: int = 0,
        mtime: float = 0.0,
    ) -> FileRecord:
        """Insert or refresh the *pending* record for a file we are about to OCR."""
        now = time.time()
        with self.transaction() as conn:
            row = conn.execute("SELECT id FROM files WHERE path = ?", (str(path),)).fetchone()
            if row:
                conn.execute(
                    "UPDATE files SET name = ?, folder = ?, size = ?, mtime = ?, "
                    "original_path = COALESCE(original_path, ?) WHERE id = ?",
                    (path.name, str(path.parent), size, mtime, str(original_path) if original_path else None, row["id"]),
                )
                file_id = int(row["id"])
            else:
                cursor = conn.execute(
                    "INSERT INTO files(path, original_path, name, folder, size, mtime, "
                    "first_seen, indexed_at, rename_status) VALUES (?,?,?,?,?,?,?,?,'pending')",
                    (
                        str(path),
                        str(original_path) if original_path else None,
                        path.name,
                        str(path.parent),
                        size,
                        mtime,
                        now,
                        now,
                    ),
                )
                file_id = int(cursor.lastrowid)
        return self.get_file(file_id)  # type: ignore[return-value]

    def save_ocr(
        self,
        file_id: int,
        *,
        text: str,
        heading: str | None,
        confidence: float | None,
        engine: str | None,
        content_hash: str | None,
    ) -> None:
        with self.transaction() as conn:
            conn.execute(
                "UPDATE files SET text = ?, heading = ?, confidence = ?, engine = ?, "
                "hash = ?, indexed_at = ?, ocr_at = ? WHERE id = ?",
                (text, heading, confidence, engine, content_hash, time.time(), time.time(), file_id),
            )

    def finish_file(
        self,
        file_id: int,
        *,
        path: Path,
        status: str,
        original_path: Path | None = None,
    ) -> None:
        with self.transaction() as conn:
            conn.execute(
                "UPDATE files SET path = ?, name = ?, folder = ?, rename_status = ?, "
                "indexed_at = ? WHERE id = ?",
                (
                    str(path),
                    path.name,
                    str(path.parent),
                    status,
                    time.time(),
                    file_id,
                ),
            )
            if original_path is not None:
                conn.execute(
                    "UPDATE files SET original_path = ? WHERE id = ?",
                    (str(original_path), file_id),
                )

    def set_status(self, file_id: int, status: str) -> None:
        with self.transaction() as conn:
            conn.execute(
                "UPDATE files SET rename_status = ?, indexed_at = ? WHERE id = ?",
                (status, time.time(), file_id),
            )

    def get_file(self, file_id: int) -> FileRecord | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
        return self._row_to_file(row) if row else None

    def find_by_path(self, path: Path | str) -> FileRecord | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM files WHERE path = ?", (str(path),)).fetchone()
        return self._row_to_file(row) if row else None

    def find_by_hash(self, digest: str) -> FileRecord | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM files WHERE hash = ? ORDER BY indexed_at DESC LIMIT 1", (digest,)
            ).fetchone()
        return self._row_to_file(row) if row else None

    def all_paths(self) -> set[str]:
        with self._lock:
            rows = self._conn.execute("SELECT path FROM files").fetchall()
        return {row["path"] for row in rows}

    def indexable_records(self, folder: Path) -> list[FileRecord]:
        """Rows whose current path is still inside *folder* (for repair/rescan)."""
        prefix = str(folder).rstrip("/") + "/"
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM files WHERE path LIKE ? ORDER BY id", (prefix + "%",)
            ).fetchall()
        return [self._row_to_file(row) for row in rows]

    def update_path(self, file_id: int, new_path: Path, status: str) -> None:
        with self.transaction() as conn:
            conn.execute(
                "UPDATE files SET path = ?, name = ?, folder = ?, rename_status = ?, indexed_at = ? WHERE id = ?",
                (str(new_path), new_path.name, str(new_path.parent), status, time.time(), file_id),
            )

    def rebind_path(self, old_path: Path | str, new_path: Path) -> FileRecord | None:
        record = self.find_by_path(old_path)
        if record is not None:
            with self.transaction() as conn:
                conn.execute(
                    "UPDATE files SET path = ?, name = ?, folder = ?, indexed_at = ? WHERE id = ?",
                    (str(new_path), new_path.name, str(new_path.parent), time.time(), record.id),
                )
        record = self.find_by_path(new_path)
        return record

    def delete_file_row(self, file_id: int) -> None:
        """Drop an index row whose file no longer exists (the file itself is never touched)."""
        with self.transaction() as conn:
            conn.execute("DELETE FROM files WHERE id = ?", (file_id,))

    # -- renames ---------------------------------------------------------
    def record_rename(
        self,
        *,
        file_id: int | None,
        original_path: Path,
        new_path: Path,
        reason: str = "auto",
    ) -> int:
        with self.transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO renames(file_id, original_name, original_path, new_name, "
                "new_path, renamed_at, reason) VALUES (?,?,?,?,?,?,?)",
                (
                    file_id,
                    original_path.name,
                    str(original_path),
                    new_path.name,
                    str(new_path),
                    time.time(),
                    reason,
                ),
            )
            return int(cursor.lastrowid)

    def undoable_renames(self, limit: int = 1, folder: Path | None = None) -> list[RenameRecord]:
        query = (
            "SELECT * FROM renames WHERE undone_at IS NULL AND undo_target IS NULL "
            "AND original_path != new_path"
        )
        params: list[object] = []
        if folder is not None:
            query += " AND original_path LIKE ?"
            params.append(str(folder).rstrip("/") + "/%")
        query += " ORDER BY renamed_at DESC, id DESC LIMIT ?"
        params.append(int(limit))
        with self._lock:
            rows = self._conn.execute(query, params).fetchall()
        return [self._row_to_rename(row) for row in rows]

    def undoable_count(self, folder: Path | None = None) -> int:
        query = (
            "SELECT COUNT(*) AS c FROM renames WHERE undone_at IS NULL AND undo_target IS NULL "
            "AND original_path != new_path"
        )
        params: list[object] = []
        if folder is not None:
            query += " AND original_path LIKE ?"
            params.append(str(folder).rstrip("/") + "/%")
        with self._lock:
            row = self._conn.execute(query, params).fetchone()
        return int(row["c"])

    def mark_undone(self, rename_id: int, *, restored_path: Path | None = None) -> None:
        with self.transaction() as conn:
            conn.execute(
                "UPDATE renames SET undone_at = ? WHERE id = ?",
                (time.time(), rename_id),
            )
            if restored_path is not None:
                conn.execute(
                    "UPDATE renames SET undo_target = ? WHERE id = ?",
                    (str(restored_path), rename_id),
                )

    def rename_history(self, limit: int = 50) -> list[RenameRecord]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM renames ORDER BY renamed_at DESC, id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._row_to_rename(row) for row in rows]

    # -- search ----------------------------------------------------------
    def search(self, query: str, limit: int = 100) -> list[SearchHit]:
        """FTS5 prefix search. ``leaderb`` matches ``leaderboard``."""
        terms = _fts_terms(query)
        if not terms:
            return self.recent(limit)
        match = " AND ".join(f'"{term}"*' for term in terms)
        sql = """
            SELECT f.id, f.path, f.name, f.heading, f.rename_status,
                   snippet(files_fts, 0, char(1), char(2), ' … ', 18) AS snip,
                   bm25(files_fts, 5.0, 2.0, 3.0) AS score
            FROM files_fts
            JOIN files f ON f.id = files_fts.rowid
            WHERE files_fts MATCH ?
            ORDER BY score ASC, f.indexed_at DESC
            LIMIT ?
        """
        try:
            with self._lock:
                rows = self._conn.execute(sql, (match, limit)).fetchall()
        except sqlite3.OperationalError:
            # A query that cannot be parsed as FTS falls back to LIKE.
            return self._like_search(terms[0], limit)
        # \x01/\x02 are private markers for the matched span. ``snippet`` and
        # ``snippet_raw`` are the same text; the raw one has no markup so the
        # HTTP layer can escape-then-render it safely.
        return [
            SearchHit(
                id=row["id"],
                path=row["path"],
                name=row["name"],
                heading=row["heading"],
                snippet=(row["snip"] or "").replace("\x01", "").replace("\x02", ""),
                score=float(row["score"]),
                rename_status=row["rename_status"],
                snippet_marked=row["snip"] or "",
            )
            for row in rows
        ]

    def _like_search(self, term: str, limit: int) -> list[SearchHit]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, path, name, heading, rename_status, text FROM files "
                "WHERE text LIKE ? OR name LIKE ? ORDER BY indexed_at DESC LIMIT ?",
                (f"%{term}%", f"%{term}%", limit),
            ).fetchall()
        hits = []
        for row in rows:
            start = row["text"].lower().find(term)
            snippet = row["text"][max(0, start - 40): start + 80] if start >= 0 else row["text"][:120]
            hits.append(
                SearchHit(
                    id=row["id"],
                    path=row["path"],
                    name=row["name"],
                    heading=row["heading"],
                    snippet=snippet,
                    score=0.0,
                    rename_status=row["rename_status"],
                )
            )
        return hits

    def recent(self, limit: int = 50) -> list[SearchHit]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, path, name, heading, rename_status, text FROM files "
                "ORDER BY indexed_at DESC, id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            SearchHit(
                id=row["id"],
                path=row["path"],
                name=row["name"],
                heading=row["heading"],
                snippet=(row["text"] or "")[:160],
                score=0.0,
                rename_status=row["rename_status"],
            )
            for row in rows
        ]

    def get_file_by_id(self, file_id: int) -> FileRecord | None:
        return self.get_file(file_id)

    # -- stats -----------------------------------------------------------
    def stats(self) -> dict[str, int]:
        with self._lock:
            total = self._conn.execute("SELECT COUNT(*) AS c FROM files").fetchone()["c"]
            planned = self._conn.execute(
                "SELECT COUNT(*) AS c FROM files WHERE plan_slot IS NOT NULL"
            ).fetchone()["c"]
            searchable_only = self._conn.execute(
                "SELECT COUNT(*) AS c FROM files WHERE rename_status = 'needs_pro'"
            ).fetchone()["c"]
            renamed = self._conn.execute(
                "SELECT COUNT(*) AS c FROM files WHERE rename_status = 'renamed'"
            ).fetchone()["c"]
        return {
            "files": int(total),
            "planned": int(planned),
            "renamed": int(renamed),
            "searchable_only": int(searchable_only),
        }

    # -- row mapping -----------------------------------------------------
    @staticmethod
    def _row_to_file(row: sqlite3.Row) -> FileRecord:
        return FileRecord(
            id=int(row["id"]),
            path=row["path"],
            name=row["name"],
            original_path=row["original_path"],
            text=row["text"] or "",
            heading=row["heading"],
            confidence=row["confidence"],
            engine=row["engine"],
            rename_status=row["rename_status"],
            plan_slot=row["plan_slot"],
            size=int(row["size"] or 0),
            mtime=float(row["mtime"] or 0.0),
        )

    @staticmethod
    def _row_to_rename(row: sqlite3.Row) -> RenameRecord:
        return RenameRecord(
            id=int(row["id"]),
            file_id=row["file_id"],
            original_name=row["original_name"],
            original_path=row["original_path"],
            new_name=row["new_name"],
            new_path=row["new_path"],
            renamed_at=float(row["renamed_at"]),
            undone_at=row["undone_at"],
        )


def _fts_terms(query: str) -> list[str]:
    """Split a user query into safe FTS5 prefix terms."""
    cleaned = "".join(
        ch if (ch.isalnum() or ch in " -_'.") else " " for ch in (query or "")
    )
    terms: list[str] = []
    for raw in cleaned.split():
        term = raw.strip("-'\".")
        if term:
            terms.append(term.replace('"', ""))
    return terms[:8]


def parse_undo_count(value: str | int) -> int:
    try:
        count = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError("undo count must be a whole number")
    if count < 1:
        raise ValueError("undo count must be at least 1")
    if count > 10000:
        raise ValueError("undo count is capped at 10000")
    return count


def ensure_parent(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def iter_rows(conn: sqlite3.Connection, sql: str, params: Sequence[object] = ()) -> list[sqlite3.Row]:
    return conn.execute(sql, params).fetchall()
