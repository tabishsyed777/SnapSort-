# Architecture

SnapSort is a Python 3.10+ application with no compiled dependencies of its own.
On macOS it uses the system toolchain (Swift/AppKit) for Apple Vision OCR; every
other engine ships as a wheel-local ONNX model.

```
                    ┌──────────────────────────── one process ───────────────────────────┐
 screenshot lands   │                                                                    │
 in the watched  ──►│  FolderWatcher  ──queue──►  Pipeline  ──►  Index (SQLite + FTS5)   │
 folder             │  (poll 2 s +    (dedup)     settle→OCR      files / files_fts /   │
                    │   FSEvents hint)            →heading→rename  renames / meta         │
                    │                                  │                                 │
                    │                                  ▼                                 │
                    │  ThreadingHTTPServer on 127.0.0.1 ◄── search / thumbnails / undo   │
                    │  (search UI + JSON API)            reads only the index            │
                    └────────────────────────────────────────────────────────────────────┘
```

## Modules

| File | Responsibility |
| --- | --- |
| `config.py` | Paths (`~/Library/Application Support/SnapSort`), `config.json`, plan limits, all tunables. No import side effects. |
| `folders.py` | `defaults read com.apple.screencapture location` → `~/Desktop` fallback. |
| `times.py` | **"Recency"**: filename timestamp → creation time (`st_birthtime` / `statx`) → mtime. `ctime` is never used. |
| `fileops.py` | Safety core: exclusive rename, `unique_destination()` (`-2`, `-3`), `wait_until_settled()`, `read_regular_file()` (refuses symlinks/FIFOs), screenshot-prefix filter. |
| `naming.py` | Heading heuristic and filename construction. Pure functions, no I/O — easy to test exhaustively. |
| `ocr/` | Engine interface + Vision (Swift subprocess), RapidOCR (grouped into visual lines with box heights), text sidecar (deterministic tests), `NullEngine`. |
| `index.py` | SQLite schema, FTS5 triggers, free-plan quota, rename/undo records, search. |
| `pipeline.py` | One screenshot: settle → read once → hash → OCR → heading → quota → exclusive rename → index. Plus `undo_last()`. |
| `watcher.py` | Polling scanner + `watchdog` hint → one FIFO queue → single worker thread. Reserves the free-plan slots up front. |
| `server.py` | Loopback HTTP server, CSP, index-id-only file access, thumbnails, JSON API, undo endpoint. |
| `services.py` | Builds and owns the above for `snapsort run` and the menu bar. |
| `cli.py`, `menubar.py`, `launchd.py`, `doctor.py` | Entry points and diagnostics. |

## Key decisions

**Exclusive rename instead of "check then rename".** `os.path.exists()` followed
by `os.rename()` is a TOCTOU race that can silently destroy a file. SnapSort asks
the kernel to do the existence check and the rename atomically, so two workers,
or a user dropping a file with the same name at the same moment, can never
clobber one another.

**Read the file exactly once.** After settling, the content is read from a single
descriptor and hashed. The hash gives duplicate detection (the same screenshot
dropped twice shares one OCR result) and proves the bytes the OCR saw are the
bytes of the file that got renamed.

**Polling *and* FSEvents.** FSEvents is fast but can coalesce or drop events;
polling is boring but reliable. Both feed the same deduplicating queue, and the
settle check makes early (wrong) events harmless.

**Quota decided before OCR.** The free plan promises "the 50 most recent". If the
decision were made as files finished processing, the result would depend on
worker order. `FolderWatcher.seed_free_plan()` fixes the set once, by capture
time, and the pipeline honours it. Files beyond 50 are still fully indexed.

**Typography beats guessing.** The heading heuristic uses the OCR bounding-box
height relative to the median line height. On a real screenshot the title is
rendered 1.5–3× larger than body text, which is far more reliable than "the
first non-noise line". The text-only scoring still exists for sidecar/CI mode.

**Undo is a rename, not a restore of bytes.** Because we only ever rename, the
original name plus the current name is enough to undo. If the original name has
since been taken, undo picks `-2` rather than overwriting; if the renamed file is
gone, the entry is skipped and reported. Nothing is deleted from `renames`, so
the history survives even a rebuilt index (which the tests cover).

## Concurrency

* One writer thread processes the queue; OCR is CPU-bound on 2 cores, so
  parallel workers would only add memory pressure and contention.
* A single `threading.Lock` is shared between the worker, the undo endpoint and
  the CLI so an undo can never run in the middle of a rename.
* SQLite runs in WAL mode with one connection guarded by an `RLock`; readers
  (search) never block the writer for more than a statement.

## Performance

Measured in this sandbox (2 vCPU, Linux) on 200 rendered 1600×1000 screenshots:

| Engine | Time for 200 | Search p50 / p95 |
| --- | --- | --- |
| RapidOCR (real OCR) | ~253 s (~1.3 s each) | 3.8 / 6.1 ms |
| text sidecar | ~41 s | 3.9 / 7.2 ms |

The UI stays interactive throughout because the search server reads the index on
its own threads and the watcher processes strictly one file at a time.
