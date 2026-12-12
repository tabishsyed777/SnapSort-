# Safety model

SnapSort renames files in a folder the user cares about. The rules below are
product requirements, and each one names the code that enforces it and the test
that proves it.

## 1. Never delete

The application has **no code path that deletes a user file**. Two `unlink`
calls exist in the tree and both are reviewed every build:

| Call | Why it exists | Guarded by |
| --- | --- | --- |
| `os.unlink(src)` in `fileops._rename_link_fallback` | The portable no-clobber rename does `link(src, dst)` then `unlink(src)`. The new name exists before the old one goes. If the unlink fails the data is simply duplicated. | `tests/test_safety_audit.py::TestNoDeletes` |
| `cfg.pid_path.unlink()` in `cli.py` | Removes SnapSort's own PID file at shutdown. Not a user file. | same |

`tests/test_safety_audit.py` parses the AST of every module and fails on
`unlink` / `remove` / `rmtree` / `rmdir` / `truncate`, on shell `rm`, and on any
`os.rename` outside the exclusive primitive.

Cleanup rules (a Pro feature, not built yet) are specified as **move to Trash via
Finder/`NSFileManager.trashItem`**, never permanent delete.

## 2. Never overwrite

`fileops.rename_no_clobber(src, dst)`:

* macOS — `renamex_np(src, dst, RENAME_EXCL)`;
* Linux — `renameat2(AT_FDCWD, src, AT_FDCWD, dst, RENAME_NOREPLACE)`;
* fallback — `os.link(src, dst)` (fails on `EEXIST`) then `os.unlink(src)`.

All three fail with `EEXIST` instead of replacing an existing file. The pipeline
catches `FileExistsError` and retries with `unique_destination()`, which walks
`name.png` → `name-2.png` → `name-3.png`, case-insensitively (macOS volumes are
usually case-insensitive). Names already used in the folder are passed in as
*reserved* so a batch cannot produce duplicates either.

Proven by `test_fileops.py::TestRenameNoClobber`,
`TestUniqueDestination`, `test_pipeline.py::TestCollisions`
(including a pre-existing user file and a three-way collision), and QA checks 5
and 9.

## 3. Only screenshots

`fileops.is_screenshot_name()` requires **both**:

* basename starts with `Screenshot`, `Screen Shot` or `CleanShot`, and
* extension in `.png .jpg .jpeg .heic .tiff .tif .webp`.

Hidden files, directories, other prefixes and SnapSort's own output
(`Payment-failed_2026-12-13_0015.png`) are out of scope. Non-matching files are
never opened, never hashed, never indexed — proven by
`test_pipeline.py::test_non_screenshot_is_untouched` and QA check 2.

## 4. Never read a half-written file

`fileops.wait_until_settled()` waits for size + mtime + inode to stay unchanged
for `quiet_writes_seconds` (1 s) **and** for at least 3 consecutive
observations, then verifies the file opens. A file announced before it exists is
waited for, not skipped. Only then is it read, once, through
`read_regular_file()`.

`read_regular_file()` refuses symlinks (`O_NOFOLLOW` + `lstat`), FIFOs
(`O_NONBLOCK`, so a FIFO can never hang the worker) and non-regular files.

Proven by `TestWaitUntilSettled`, `TestSafeRead`, `test_watcher.py::
test_half_written_file_is_not_read_early`, and QA check 6 — which writes a real
image in 25 chunks over ~2.5 s and asserts the app never touched it before the
write finished (observed partial size 31 150 / 31 171 bytes).

## 5. Loopback-only web UI

* `ThreadingHTTPServer` bound to `("127.0.0.1", port)`; `allow_reuse_address`
  disabled so a second instance fails loudly instead of silently sharing a port.
* `SnapSortHTTPServer.server_bind()` re-checks the address the kernel reported
  and **refuses to start** if it is not loopback (defence against odd container
  or VPN networking); `verify_loopback_only()` is exposed through
  `/api/health` and `snapsort doctor`.
* Every request re-checks the peer address.
* Files are addressed by index id, never by path: `/file/<id>`, `/thumb/<id>`.
  An id that is not in the index is a 404 — traversal is impossible.
* Responses carry `Content-Security-Policy: default-src 'none'; connect-src
  'self'`, `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`.
* The only mutating endpoint is `POST /api/undo`, which can rename but never
  delete, and caps the request body at 4 KB.

Proven by `test_search_and_server.py` (binding, non-loopback refusal, unindexed
ids, bad counts) and QA check 7, which inspects the process's own file
descriptors in `/proc` — authoritative even when a sandbox mirrors ports.

## 6. No network, ever

* No HTTP client is imported by the app; the only `HTTPConnection` is the CLI's
  health probe to `127.0.0.1`.
* The HTML has no external scripts, fonts, images or analytics and uses relative
  URLs only.
* OCR models ship inside the wheel; the Swift helper is compiled locally.
* `tests/test_safety_audit.py::TestNoOutboundClients` and
  `test_search_and_server.py::TestNoOutboundNetworkCode` assert this statically.
* `scripts/qa_check.py` additionally installs a `sys.addaudithook` monitor
  (`snapsort/qa_netwatch.py`) for the duration of the endpoint tests and fails if
  any `socket.connect` targets a non-loopback address.

## 7. Testing never touches real data

`tests/conftest.py` sets `SNAPSORT_DATA_DIR` to a temporary directory for every
test, and `cfg_factory` points the watch folder at `tmp_path`. `scripts/qa_check.py`
does the same before importing the app and renders every fixture itself. No test
reads `~/Desktop` or the real index.

## 8. Undo is reversible and non-destructive

`renames` keeps `original_path` / `new_path` forever; undo performs the reverse
exclusive rename and marks the row `undone_at`, never deleting it. If the
original name is taken, `-2` is used; if the renamed file is gone, the entry is
reported as skipped. Proven by `test_pipeline.py::TestUndo` (six cases,
including reuse of the original name and a reopened index) and QA check 4.
