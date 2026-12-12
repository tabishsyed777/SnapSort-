# SnapSort v1 — the ten quality checks

Run: `python scripts/qa_check.py --engine rapidocr` — **10 / 10 passed**, 293 s,
Linux (Debian 12, Python 3.11, 2 vCPU). Full machine-readable evidence in
[`REPORT.md`](REPORT.md) / [`report.json`](report.json); platform caveats in
[`../MACOS.md`](../MACOS.md).

| # | Check | Result | Proof |
|---|-------|--------|-------|
| 1 | 5 screenshots, one with no text | **PASS** | `Payment-failed_2026-12-13_0015`, `Team-leaderboard-standings_…0016`, `Quarterly-revenue-report_…0017`, `Notification-settings_…0018`; blank → `Screenshot_2026-12-13_0019` |
| 2 | Non-screenshot image untouched | **PASS** | `holiday photo.png` and `holiday-screenshot.png` both `skipped`; sha256 unchanged |
| 3 | Search: full / partial / missing word | **PASS** | `leaderboard`→1, `leaderb`→1, `lead`→1, `declined`→1, `zzzznotthere`→0, hostile SQL→0; no crash |
| 4 | Undo restores original names | **PASS** | `Quarterly-revenue-report_…0017.png → Screenshot 2026-12-13 at 00.17.02.png`, same for all renames; then "Nothing to undo" |
| 5 | Same-name collision, no overwrite | **PASS** | Two identical invoices → `_0900-2.png` and `_0900-3.png`, same sha `3a98c8a5…`; pre-existing `_0900.png` untouched |
| 6 | Live drop, not read half-written | **PASS** | Indexed in **2.97 s**; observed 31150/31171 bytes over 24 404 samples and renamed only after the write completed (`renamed early = False`) |
| 7 | No network; loopback-only server | **PASS** | Own fd `127.0.0.1:57881`, guard `ok=True`; audit 15 events / 5 loopback / **0 outbound**; sibling port refused → proxy control only |
| 8 | 200 screenshots, free limit, responsive | **PASS** | 200/200 indexed in 258 s; exactly **50** renamed (the 50 newest, index 150–199); search p50/p95/max **2.9/4.8/15.5 ms** |
| 9 | No delete or overwrite anywhere | **PASS** | 4 hits, all reviewed: SnapSort's own PID file, own cache/sidecar `os.replace`, and the `unlink` that completes a no-clobber rename |
| 10 | Fix whatever failed | **PASS** | All ten green; 280 automated tests; pyflakes clean |

## What failed during development and was fixed

1. **Clean install omitted `snapsort.ocr`** — `packages = ["snapsort"]` in
   `pyproject.toml` shipped only the top package, so a fresh `pip install`
   crashed on `ModuleNotFoundError`. Fixed with `packages.find include = ["snapsort*"]`;
   re-verified in a clean venv (CLI runs, `web/index.html` present, no OCR engine
   still starts and renames nothing badly).
2. **Global flags after the subcommand were rejected** — `snapsort run --watch-dir X --version`
   failed in argparse. Added `_hoist_global_options()`; flags now work before or after.
3. **`status` looked at the wrong port** — it probed a fresh default `8765`
   instead of `--port`, and reported the configured engine rather than the
   running one. Now probes the overridden port and reports the server's engine.
4. **Double-escaped search snippets** — text was escaped after marking, so a
   query with `&` or `<` showed entities. Markers are now private `char(1)`/`char(2)`
   sentinels: escape first, then insert real `<mark>` tags.
5. **A missing libc symbol broke the fallback chain** — `ctypes` raises
   `AttributeError` (not `OSError`) for an absent symbol, which escaped the
   `except OSError` guard. `renamex_np`/`renameat2` are now fetched through
   `_symbol()`; a missing symbol or `EXDEV` falls back to `link()`+`unlink()`,
   which still refuses to clobber.
6. **`__pycache__`/build artefacts** — removed; all generated on demand.

## What could not be tested here (not macOS)

Everything above ran on Linux. These paths are written but need a Mac to prove:

| Area | Status | How to check on a Mac |
|------|--------|------------------------|
| Apple Vision OCR (`swiftc` compile, `VNRecognizeTextRequest`) | Not compiled; JSON **contract** is unit-tested against canned helper output | `snapsort doctor`, then `snapsort run` logs `OCR=vision` |
| `renamex_np(RENAME_EXCL)` | Not executed against a real kernel; the Darwin branch **is** tested with `sys.platform` forced to `"darwin"` (flags, `EEXIST`, fallback) | `python -m pytest tests/test_fileops.py -q` |
| launchd agent (`snapsort install-agent`) | Not loaded | `launchctl list \| grep snapsort` |
| Menu-bar icon (`rumps`) | Not run | `snapsort menubar` |
| Real FSEvents via `watchdog` | Tested with inotify only | Drop a screenshot, watch the log |
| `defaults read com.apple.screencapture location` | Not executed | `snapsort doctor` prints the detected folder |
| iCloud Drive screenshot folder | Untested | Point `--watch-dir` at it and check permissions |
| Retina / HEIC screenshots | Untested | Take one of each; check the rename |
| TCC prompts (Desktop, Screen Recording) | Untested | First run should prompt once; deny it and confirm the app reports the error instead of hanging |

Nothing in that table can lose data if it misbehaves: every rename goes through
the no-clobber primitive (or the `link()` fallback), no code path deletes a
screenshot, and a missing OCR engine degrades to filename-only indexing.
