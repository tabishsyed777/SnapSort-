# SnapSort

[Browse the file guide](FILES.md)

**Search screenshots by what they say.** A receipt can be found by its merchant name even if the original filename contains only a date.

> **Known issue with optional RapidOCR** — On macOS the revenue screenshot test produced `Quarterly-revenue-re-port` instead of `Quarterly-revenue-report`. Check generated filenames before batch use. Reproduce with `python -m pytest tests/test_ocr_real.py` after installing the dev and rapidocr extras.

## Choose a starting point

- **Evaluate the Python app** — Start with [macOS setup](docs/MACOS.md) and `snapsort doctor`. Use disposable screenshots to check search and undo before watching a personal folder.
- **Review file handling** — Read the [safety notes](docs/SAFETY.md), then inspect [rename operations](snapsort/fileops.py) and [their tests](tests/test_fileops.py).
- **Assess the Mac preview** — Read the build and backend limitations below before distributing a binary.

## Website and Mac preview

[Open SnapSort](https://getsnapsort.pages.dev/) or [download the 1.0.0 Mac preview](https://getsnapsort.pages.dev/SnapSort.dmg). Apple notarization is unconfirmed and macOS may block installation. The Python source below predates the standalone Mac build. It does not include the newer native PDF tools or a build recipe for that disk image.

The Cloudflare Pages site in `website/` includes the PDF feature overview, a $10 one-time Christmas offer through December 25, 2026 (IST), and up to 20 recent public reviews. Checkout is disabled. Dodo Payments is not integrated.

To stage a Pages build locally with Node 22.13 or newer, run these commands from the repository root.

```bash
curl -fL https://getsnapsort.pages.dev/SnapSort.dmg -o SnapSort.dmg
node scripts/build-pages.mjs SnapSort.dmg
```

The script checks the preview SHA-256 and prints a fresh output directory. Only that directory should be uploaded to Pages. Its `_worker.js` forwards allowed API requests to the production SnapSort Worker, so submitting a review through this build writes to production.

### Backend source coverage

`review-server/` contains the available app routes, licensing service, asset sync and public-review migration. It is a partial source snapshot. A standalone Worker build still needs the original project tooling, dependencies, Razorpay adapter and initial D1 migrations. Keep the existing Worker running. Migration 0002 is already applied on production. It defaults previous submissions to private. Keep credentials in Cloudflare secrets.


**Your screenshots already contain their own names.** SnapSort reads the text
inside each screenshot, renames the file from its heading, and makes every word
searchable — on your Mac, with no account, no cloud and no telemetry.

```
Screenshot 2026-12-13 at 00.15.10.png   ->   Payment-failed_2026-12-13_0015.png
Screenshot 2026-12-13 at 00.16.11.png   ->   Team-leaderboard-standings_2026-12-13_0016.png
```

Then type `leaderb` in the search box and the leaderboard screenshot appears,
with a snippet of the text it matched and a click to open the file.

---

## Quick start (macOS)

```bash
git clone https://github.com/tabishsyed777/SnapSort-.git snapsort && cd snapsort
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[menubar]"          # adds the ⌘ menu-bar icon
snapsort doctor                      # checks folder, OCR, FTS5, permissions
snapsort run                         # watch + search UI in the foreground
```

Take a screenshot (⇧⌘4). Within a second or two it is renamed and searchable at
<http://127.0.0.1:8765>.

Run it permanently at login instead of in a terminal:

```bash
snapsort start     # installs ~/Library/LaunchAgents/com.snapsort.agent.plist
snapsort status
snapsort stop
```

Or use the menu bar icon:

```bash
snapsort menubar   # ◱ icon: Open search · Search… · Undo last rename · Reveal folder
```

### OCR engines

SnapSort reads text entirely on-device. It picks the first engine that works:

1. **Apple Vision** (default on macOS) — a tiny Swift helper compiled on first
   run with the Xcode Command Line Tools. No Python OCR dependency needed.
2. **RapidOCR** — ONNX Runtime on CPU with models bundled inside the wheel (no
   download at runtime). This is the automatic fallback on Intel Macs, when
   `swiftc` is missing, and on Linux/CI.

```bash
pip install -r requirements.txt      # Pillow, watchdog, rapidocr-onnxruntime
```

If neither is available the app still starts, still indexes filenames, and
leaves every file untouched rather than renaming it badly — `snapsort doctor`
and the startup log tell you which engine was chosen and why.

---

## What it does

| Feature | Behaviour |
| --- | --- |
| **Folder watcher** | Reads `defaults read com.apple.screencapture location`, falls back to `~/Desktop`. Polls every 2 s *and* uses FSEvents via `watchdog`; both feed one queue. |
| **No torn reads** | A file is only opened after its size/mtime/inode have been stable for 1 s *and* observed at least 3 times. Half-written captures are ignored until complete. |
| **On-device OCR** | Apple Vision, else RapidOCR. Lines below 60% confidence are ignored. |
| **Smart rename** | Picks the best heading-like line from the first 12 lines, skipping numbers, dates, times, URLs, e-mail addresses, paths and UI words (File/Edit/View/Window/Help…). Larger type wins, so a rendered heading beats body text. |
| **Safe names** | `Words-joined-with-hyphens_YYYY-MM-DD_HHMM.png`, ≤5 words, ≤60 chars, ASCII letters/digits/hyphens/dots only. Nothing useful → `Screenshot_YYYY-MM-DD_HHMM.png`. |
| **Search** | SQLite **FTS5** with prefix indexing: `leaderb` finds `leaderboard`. Full-word, prefix and phrase queries; snippets with the match highlighted; thumbnails; click to open. |
| **Undo** | Every rename is recorded with its original name. `Undo last` in the UI, `snapsort undo`, or `snapsort undo 5`. |
| **Touches only screenshots** | Only names starting with `Screenshot`, `Screen Shot` or `CleanShot` **and** carrying an image extension are ever considered. Everything else is invisible to SnapSort. |
| **Free plan** | Organises the **50 most recent** screenshots (by filename timestamp → creation time → modification time). Beyond that, new screenshots are still OCR'd and fully searchable; they just keep their original name until Pro. |
| **Pro ($4.99–$9.99 one-time)** | Unlimited organising, folder sorting, cleanup rules. **Not built yet** — see [`docs/BUSINESS.md`](docs/BUSINESS.md). |

The index lives in `~/Library/Application Support/SnapSort/`:

```
index.sqlite3     files + FTS5 index + rename history
config.json       watch folder, port, OCR engine, plan
snapsort.log      rotating log
thumbcache/       generated previews
bin/snapsort-vision   compiled Vision helper (macOS)
```

---

## Safety rules (and how they are enforced)

SnapSort is deliberately unable to delete or overwrite your files.

1. **Never deletes.** There is no delete path for user files. The only
   `os.unlink` in the codebase completes a two-step rename fallback, and it runs
   *after* the new link exists. A static AST audit
   (`tests/test_safety_audit.py`) fails the build if that changes.
2. **Never overwrites.** Every rename uses an *exclusive* primitive:
   `renamex_np(2)` with `RENAME_EXCL` on macOS, `renameat2(2)` with
   `RENAME_NOREPLACE` on Linux, and a `link()`+`unlink()` fallback that also
   fails on `EEXIST`. Collisions become `…-2.png`, `…-3.png`, case-insensitively.
3. **Only indexed files are served.** The web UI addresses files by index id,
   never by path, so directory traversal is impossible. Symlinks, FIFOs and
   devices are refused.
4. **Loopback only.** The server binds `127.0.0.1` and verifies the address the
   kernel actually assigned before serving a single request.
5. **No network.** No outbound client anywhere; the page uses relative URLs and a
   strict CSP (`default-src 'none'`). Verified by an interpreter-level socket
   audit plus a control experiment — see `docs/QA.md`.
6. **Copies only, when testing.** Every test and QA run redirects
   `SNAPSORT_DATA_DIR` and operates on freshly rendered fixture images.

Details: [`docs/SAFETY.md`](docs/SAFETY.md).

---

## Command line

```
snapsort run        watch + serve until Ctrl-C
snapsort start      install & remember the launchd agent
snapsort stop       stop the agent
snapsort status     index, plan, undo count, server health
snapsort open       open the search page
snapsort search Q   search in the terminal
snapsort undo [N]   restore the last N names
snapsort reindex    OCR screenshots that are not indexed yet
snapsort doctor     diagnose folder, OCR, FTS5, binding
snapsort menubar    run the menu-bar app
```

Global flags: `--watch-dir`, `--data-dir`, `--port`, `--engine
auto|vision|rapidocr|text`, `--pro`, `-v`.

---

## Development

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,rapidocr]"
python -m pytest -q                      # 280 tests, ~1 min
python scripts/qa_check.py --engine rapidocr   # the 10 product checks + proof
```

* `snapsort/` — the app (no dependencies outside the standard library except
  Pillow, watchdog and the optional OCR engines).
* `tests/` — unit + integration tests, including real OCR on rendered images.
* `scripts/qa_check.py` — runs the ten acceptance checks and writes
  `qa-artifacts/run-*/REPORT.md` with the evidence.
* `tools/vision_helper.swift` — Apple Vision helper source.
* `docs/` — [ARCHITECTURE](docs/ARCHITECTURE.md) ·
  [SAFETY](docs/SAFETY.md) · [QA](docs/QA.md) · [MACOS](docs/MACOS.md) ·
  [BUSINESS](docs/BUSINESS.md).

Linux is supported for development and CI (everything except Apple Vision,
launchd and the menu bar). See `docs/MACOS.md` for exactly what that means.

## Licence

MIT — see [LICENSE](LICENSE).

---

## Architecture & Repository Map

```mermaid
flowchart TD
    root["SnapSort-"]
    root --> n0["snapsort/ (22 files): Project file"]
    root --> n1["website/ (14 files): Project file"]
    root --> n2["tests/ (13 files): Automated tests"]
    root --> n3["docs/ (11 files): Documentation"]
    root --> n4["review-server/ (8 files): Project file"]
    root --> n5["snapsort.egg-info/ (6 files): Project file"]
```
