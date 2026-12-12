# What was tested on macOS — and what was not

This project was built and verified in a **Linux** sandbox (Debian 12,
Python 3.11, 2 vCPU). That is stated up front because several macOS-specific
behaviours could not be executed here. This page lists them precisely so nobody
mistakes "all tests pass" for "verified on a Mac".

## Tested and passing on Linux (and platform-independent)

Everything that decides what happens to your files:

* filename timestamps, creation-time lookup, ordering (capture time, never ctime)
* heading selection, safe-name generation, length/word caps, transliteration
* exclusive rename via `renameat2(RENAME_NOREPLACE)` + `-2`/`-3` collision
  suffixes, and the `link()`+`unlink()` fallback (the same fallback macOS uses if
  `renamex_np` is unavailable)
* settle detection for half-written files, symlink/FIFO refusal
* SQLite FTS5 prefix search, snippets, hostile-query handling
* free-plan quota (50 newest, verified against 200 files with inverted clocks)
* undo (single, N, missing file, name re-used, reopened index)
* loopback binding + guards, CSP, id-only file serving, no outbound sockets
* the full CLI, `doctor`, `launchd` plist rendering

280 automated tests plus 10 end-to-end acceptance checks (`scripts/qa_check.py`).

## NOT executed on macOS

| Area | Status | Why it matters / what to do first |
| --- | --- | --- |
| **`renamex_np(2)` with `RENAME_EXCL`** | Never executed against a real macOS kernel. The Darwin branch *is* covered by tests that force `sys.platform == "darwin"` and assert `renamex_np` is called with `RENAME_EXCL=4`, that `EEXIST` becomes `FileExistsError`, and that a missing symbol falls back to `link()`+`unlink()`. | Run the suite on the Mac for the real syscall: `python -m pytest tests/test_fileops.py -q`. |
| **Apple Vision OCR** | The Swift helper (`tools/vision_helper.swift`) could **not be compiled** (no `swiftc` here), so no real Vision output was ever parsed. Its JSON contract *is* tested: `tests/test_vision_contract.py` feeds the documented helper output through the real parser and asserts text, confidence, bounding-box height (which drives heading selection) and graceful handling of empty/malformed output and helper exit codes. | `snapsort doctor` compiles it on first run; `snapsort run` logs `OCR=vision`. If compilation fails, SnapSort falls back to RapidOCR automatically. Test: take a screenshot, confirm the rename, run `snapsort doctor`. |
| **Vision → line grouping** | Never observed against real Vision output. Vision returns one observation per line, which is what the parser assumes (RapidOCR's multi-box grouping is tested separately with real output). | Compare a few renamed files against the screenshot text. |
| **`defaults read com.apple.screencapture location`** | Parser is unit-tested with synthetic strings; the real `defaults` binary does not exist here. | `snapsort doctor` prints the raw value and the resolved folder. If your screenshots go to a custom folder (or iCloud Drive), confirm the printed path. |
| **launchd agent (`snapsort start`)** | Plist is rendered and validated as XML; `launchctl` was never invoked. | Run `snapsort start`, then `launchctl print gui/$UID/com.snapsort.agent`, then `snapsort status`. |
| **Menu-bar app (`snapsort menubar`)** | `rumps` was not installed here; the module only falls back with a clear message. | `pip install rumps` then `snapsort menubar`. Icon, menu items and notifications need a human click-through. |
| **TCC / Full Disk Access, Desktop permission prompts** | Not reproducible in a container. | First run may prompt for access to Desktop/Documents. Grant it, or add the interpreter in System Settings → Privacy & Security → Files and Folders. `doctor` flags an unreadable folder. |
| **FSEvents (`watchdog`)** | `watchdog` was installed and its observer started, but the Linux backend (inotify) was used. The macOS FSEvents backend was not exercised. | The polling scanner runs regardless and is what the live-drop test verified; FSEvents only lowers latency. |
| **Case-insensitive filesystem** | Collision handling is case-folded in code and tested by reserving differently-cased names, but APFS's actual case-insensitivity was not exercised. | macOS is the stricter case; the code already anticipates it (`INVOICE-DECEMBER_…` vs `Invoice-December_…`). |
| **Retina / 2× screenshots** | Fixtures are 1600×1000. Downscaling before OCR is implemented (max 3000 px) but not timed on real 5K Retina captures. | Expect ~1–3 s per screenshot; the queue is serial so a burst of 50 will take a couple of minutes. |
| **`.heic` screenshots** | Extension is accepted, `pillow-heif` is not installed, so a HEIC file would be renamed but its pixels could not be read (falls back to a dated name). | macOS screenshots are PNG by default; if you use HEIC, `pip install pillow-heif`. |
| **The 169.254 proxy behaviour in QA check 7** | Specific to this sandbox's network stack. On macOS a socket bound to `127.0.0.1` is not reachable from the LAN. | Check 7 inspects `/proc` here; on macOS it will additionally see `lsof -i` show only `127.0.0.1`. The server's own `verify_loopback_only()` guard runs on every platform. |

## Recommended 15-minute macOS smoke test

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,menubar]"
python -m pytest -q                 # expect 280 passed
snapsort doctor                     # Vision should compile; folder should be readable
mkdir -p ~/snapsort-test && cd ~/snapsort-test
snapsort run --watch-dir ~/snapsort-test --open
```

1. Copy five real screenshots into the folder, one with no text (e.g. a photo).
2. Confirm four are renamed from their headings and the photo becomes `Screenshot_…`.
3. Put `holiday photo.png` there — it must stay untouched.
4. Search `leaderb` (partial) and a word you know is in one screenshot.
5. `snapsort undo 2` — names return.
6. Drop two identical screenshots — the second must get `-2`.
7. `lsof -nP -iTCP -sTCP:LISTEN | grep <port>` — must show `127.0.0.1` only.
8. `snapsort start` → `launchctl print gui/$(id -u)/com.snapsort.agent`.
