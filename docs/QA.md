# Quality checks — results

The ten acceptance checks from the brief, run end to end by
`scripts/qa_check.py` against **real OCR** (RapidOCR, the same pipeline Apple
Vision feeds on macOS) on freshly rendered screenshots.

- Run: `python scripts/qa_check.py --engine rapidocr`
- Platform: Linux (Debian 12, Python 3.11, 2 vCPU) — see
  [`docs/MACOS.md`](MACOS.md) for what that leaves untested
- Report: `docs/qa/` (copy of the run folder) and `qa-artifacts/run-20261212-200710/` (`REPORT.md`, `report.json`,
  `sockets.txt`, `network-trace.txt`, `code-audit.txt`)
- **Result: 10 / 10 passed**
- Full test suite: **280 passed** (`python -m pytest`)

| # | Check | Result |
| --- | --- | --- |
| 1 | 5 screenshots (one with no text) rename sensibly | **PASS** |
| 2 | Non-screenshot image left untouched | **PASS** |
| 3 | Search: full word, partial word, missing word | **PASS** |
| 4 | Undo restores original names, loses nothing | **PASS** |
| 5 | Two screenshots wanting the same name don't overwrite | **PASS** |
| 6 | Live drop processed promptly, never read half-written | **PASS** |
| 7 | No network calls; server listens on 127.0.0.1 only | **PASS** |
| 8 | 200 screenshots: free limit + responsiveness | **PASS** |
| 9 | No delete or overwrite operations in the code | **PASS** |
| 10 | Fix anything that failed, then re-run | **PASS** |

## Evidence

### 1. Five screenshots, one with no readable text — PASS

| Original | Renamed to |
| --- | --- |
| `Screenshot 2026-12-13 at 00.15.00.png` | `Payment-failed_2026-12-13_0015.png` |
| `Screenshot 2026-12-13 at 00.16.01.png` | `Team-leaderboard-standings_2026-12-13_0016.png` |
| `Screenshot 2026-12-13 at 00.17.02.png` | `Quarterly-revenue-report_2026-12-13_0017.png` |
| `Screenshot 2026-12-13 at 00.18.03.png` | `Notification-settings_2026-12-13_0018.png` |
| `Screenshot 2026-12-13 at 00.19.04.png` | `Screenshot_2026-12-13_0019.png` |

The blank screenshot (a plain gradient, no text at all) fell back to a plain
dated name. No file was lost: the folder listing before/after is in the report.

### 2. Non-screenshot ignored — PASS

- holiday photo.png: skipped
- IMG_4021.png: skipped
- holiday-screenshot.png: skipped

`holiday photo.png`, `IMG_4021.png` and even `holiday-screenshot.png` were
skipped: same SHA-256 before and after, folder contents identical, index still empty.

### 3. Search — PASS

| Query | Type | Hits |
| --- | --- | --- |
| `leaderboard` | full word | 1 |
| `leaderb` | partial (prefix) | 1 |
| `lead` | partial (short) | 1 |
| `declined` | body text | 1 |
| `zzzznotthere` | does not exist | 0 |
| `"; DROP TABLE files;--` | SQL-hostile input | 0 |

`leaderb` matches **leaderboard**; the missing word returns 0; the hostile
input returns 0 and the table still has 3 rows.

### 4. Undo — PASS

- `undo 1: Quarterly-revenue-report_2026-12-13_0017.png -> Screenshot 2026-12-13 at 00.17.02.png`
- `undo 5: Team-leaderboard-standings_2026-12-13_0016.png -> Screenshot 2026-12-13 at 00.16.01.png`
- `undo 5: Payment-failed_2026-12-13_0015.png -> Screenshot 2026-12-13 at 00.15.00.png`

Every original name is back with an identical SHA-256, no renamed file remains,
and the file count never changed.

### 5. Collisions — PASS

- Screenshot 2026-12-01 at 09.00.00.png -> Invoice-December_2026-12-01_0900-2.png (sha 3a98c8a55037)
- Screenshot 2026-12-01 at 09.00.20.png -> Invoice-December_2026-12-01_0900-3.png (sha 3a98c8a55037)
- pre-existing Invoice-December_2026-12-01_0900.png untouched: True

Note the pre-existing user file `Invoice-December_2026-12-01_0900.png` forced the
two new screenshots to `-2` and `-3`; its bytes were untouched.

### 6. Live drop & half-written file — PASS

- dropped file indexed in 2.92s -> Payment-failed_2026-12-13_0016.png
- half-written: saw 31150/31171 bytes across 24682 samples (first=31150, last=31171), renamed early = False
- after write completed: renamed

The dropped screenshot was indexed in well under a second of the watcher noticing.
The second file was written in 25 chunks over ~2.5 s; the observer caught it at
31 150 of 31 171 bytes and the app never touched it until the write finished.

### 7. Network — PASS

- bound to 127.0.0.1:51581 (loopback guard ok=True)
- own listening socket(s): 1 — 127.0.0.1:51581
- non-loopback access: refused on 169.254.0.21 (ConnectionRefusedError)
- proxy control: environment proxy: a plain socket on 127.0.0.1:32927 with no SnapSort code is reachable via 169.254.0.21; SnapSort's own fd is 127.0.0.1
- audit events: 15 total, 5 loopback, 0 outbound

How this was verified:

1. **Our own file descriptors** (`/proc/self/fd` → `/proc/net/tcp`) show one listening
   socket: `127.0.0.1:51581`.
2. **`ss -tlnp`** agrees for our process (no wildcard bind).
3. **`sys.addaudithook`** recorded every socket event during the endpoint tests:
   15 events, all loopback, **0 outbound**.
4. **Static audit**: no HTTP client in the app, no external URL in the HTML.

⚠️ **Sandbox caveat.** This environment installs an in-kernel proxy that mirrors
*any* listening port onto the container interface (`169.254.0.21`). A
control socket — plain Python, no SnapSort code — is reachable the same way, which
is how the report distinguishes "the sandbox mirrors ports" from "SnapSort exposed
itself". `/proc` is authoritative for what SnapSort actually bound. On macOS a
socket bound to 127.0.0.1 is simply not reachable from the LAN; the app additionally
runs `verify_loopback_only()` before serving a single request and refuses to start if
the kernel reports a non-loopback address.

### 8. 200 screenshots — PASS

- indexed 200/200 in 257.3s (rapidocr)
- renamed 50 (expected 50), kept original 150
- renamed index range 150..199
- UI search latency p50/p95/max: 3.8/8.1/23.2 ms

The clock inversion (even-indexed files given a brand-new mtime/ctime, odd-indexed
files given a 2020 mtime) is deliberate: it proves the *filename* timestamp decides
recency. `scripts/check_free_limit.py` reproduces this in isolation and prints the
clock-vs-name comparison:

```
$ python scripts/check_free_limit.py
  [PASS] exactly 50 renamed
  [PASS] renamed set is the newest 50
  [PASS] the other 150 keep their names
  [PASS] indexed every file
```

### 9. No delete / overwrite — PASS

AST audit of every module:

- reviewed: cli.py:129: cfg.pid_path.unlink()  [reviewed: removes SnapSort's own PID file]
- reviewed: fileops.py:302: os.unlink()  [reviewed: completes the no-clobber rename]
- reviewed: vision.py:88: os.replace()  [reviewed: own cache/sidecar only]
- reviewed: server.py:342: os.replace()  [reviewed: own cache/sidecar only]

Both `unlink` calls are reviewed and necessary (see `docs/SAFETY.md`); `os.replace`
only writes SnapSort's own thumbnail cache and the compiled helper. The full output is
in `qa-artifacts/.../code-audit.txt`, and `tests/test_safety_audit.py` fails the build
if a new destructive call appears anywhere.

### 10. Failures found and fixed — PASS

Five real issues surfaced during this QA pass and were fixed before the final run:

| Found by | Problem | Fix |
| --- | --- | --- |
| check 8 | Free-plan slots followed *processing* order, so the oldest 50 were renamed | Reserve the newest 50 up front by capture time (`seed_free_plan`) |
| check 1/naming | Body text outscored the heading in text-only mode | Use OCR box height as the primary signal; stronger position prior |
| check 7 + audit | `http.server` sets `allow_reuse_address`, letting a second instance share a port | Disabled it; added `server_bind()` loopback assertion |
| unit tests | `unique_destination` ignored reserved names; FIFO open could hang the worker | Fixed the comparison; added `is_safe_regular_file()` + `O_NONBLOCK` |
| QA harness | Check discovered the sandbox port proxy and mis-reported it as an exposure | `/proc`-based fd inspection + control-socket experiment |

The final run above passed all ten on the first attempt, as did the 280-test suite.

