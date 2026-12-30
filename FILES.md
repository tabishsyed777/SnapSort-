# File guide

[Back to the README](README.md) · 78 tracked paths, grouped by folder. Generated dependencies and local settings are excluded.

## Root

- [`.gitignore`](.gitignore) — Local artifacts excluded from version control
- [`FILES.md`](FILES.md) — Navigation index for the repository
- [`LICENSE`](LICENSE) — Terms for using and distributing the project
- [`README.md`](README.md) — Project overview, setup and operating notes
- [`pyproject.toml`](pyproject.toml) — Python packaging, dependencies and tool settings
- [`requirements.txt`](requirements.txt) — Python runtime dependencies

## docs

- [`ARCHITECTURE.md`](docs/ARCHITECTURE.md) — Architecture
- [`BUSINESS.md`](docs/BUSINESS.md) — Business model
- [`MACOS.md`](docs/MACOS.md) — What was tested on macOS — and what was not
- [`QA.md`](docs/QA.md) — Quality checks — results
- [`SAFETY.md`](docs/SAFETY.md) — Safety model

## docs/qa

- [`REPORT.md`](docs/qa/REPORT.md) — SnapSort quality check report
- [`RESULTS.md`](docs/qa/RESULTS.md) — SnapSort v1 — the ten quality checks
- [`code-audit.txt`](docs/qa/code-audit.txt) — Reference text for code audit
- [`network-trace.txt`](docs/qa/network-trace.txt) — Reference text for network trace
- [`report.json`](docs/qa/report.json) — Structured data for report
- [`sockets.txt`](docs/qa/sockets.txt) — Reference text for sockets

## review-server

- [`sync.mjs`](review-server/sync.mjs) — JavaScript module for sync

## review-server/app

- [`globals.css`](review-server/app/globals.css) — Global typography, colors and layout
- [`layout.tsx`](review-server/app/layout.tsx) — Shared layout and metadata for review-server/app
- [`page.tsx`](review-server/app/page.tsx) — Page for /

## review-server/app/api/pro/[action]

- [`route.ts`](review-server/app/api/pro/%5Baction%5D/route.ts) — Request handler for /api/pro/[action]

## review-server/app/api/reviews

- [`route.ts`](review-server/app/api/reviews/route.ts) — Request handler for /api/reviews

## review-server/drizzle

- [`0002_public_reviews.sql`](review-server/drizzle/0002_public_reviews.sql) — Database definitions for 0002 public reviews

## review-server/licensing

- [`service.mjs`](review-server/licensing/service.mjs) — JavaScript module for service

## scripts

- [`build-pages.mjs`](scripts/build-pages.mjs) — JavaScript module for build pages
- [`check_free_limit.py`](scripts/check_free_limit.py) — Proof that the free plan organises exactly the 50 *newest* screenshots.
- [`qa_check.py`](scripts/qa_check.py) — Run the 10 SnapSort quality checks end to end and write proof artefacts.

## snapsort

- [`__init__.py`](snapsort/__init__.py) — Python package entry point for snapsort
- [`__main__.py`](snapsort/__main__.py) — Command-line module entry point
- [`cli.py`](snapsort/cli.py) — Command-line interface: ``snapsort &lt;command>``.
- [`config.py`](snapsort/config.py) — Configuration and on-disk locations.
- [`doctor.py`](snapsort/doctor.py) — ``snapsort doctor`` — explain folder detection, OCR and permissions.
- [`fileops.py`](snapsort/fileops.py) — Filesystem primitives for SnapSort.
- [`folders.py`](snapsort/folders.py) — Locate the macOS screenshot folder via ``defaults read``.
- [`index.py`](snapsort/index.py) — SQLite index for SnapSort — one file in the app-support directory.
- [`launchd.py`](snapsort/launchd.py) — Install SnapSort as a per-user launchd agent (macOS).
- [`menubar.py`](snapsort/menubar.py) — Optional menu-bar app (``pip install snapsort[menubar]`` then ``snapsort menubar``).
- [`naming.py`](snapsort/naming.py) — Turn OCR lines into a short, human-friendly filename.
- [`pipeline.py`](snapsort/pipeline.py) — The processing pipeline: settle -> OCR -> choose name -> exclusive rename -> index.
- [`qa_netwatch.py`](snapsort/qa_netwatch.py) — Audit-hook network monitor used by the QA harness (and only by it).
- [`server.py`](snapsort/server.py) — Loopback-only search UI and JSON API.
- [`services.py`](snapsort/services.py) — Wiring: one place that builds and owns the long-running SnapSort services.
- [`times.py`](snapsort/times.py) — When was a screenshot taken?
- [`watcher.py`](snapsort/watcher.py) — Watch a folder for new screenshots.

## snapsort/ocr

- [`__init__.py`](snapsort/ocr/__init__.py) — Python package entry point for ocr
- [`rapid.py`](snapsort/ocr/rapid.py) — On-device OCR through RapidOCR (ONNX Runtime, CPU only).
- [`text.py`](snapsort/ocr/text.py) — Deterministic OCR provider that reads a ``.txt`` sidecar next to the image.
- [`vision.py`](snapsort/ocr/vision.py) — Apple Vision OCR through a tiny compiled Swift helper.

## snapsort/web

- [`index.html`](snapsort/web/index.html) — Main browser entry page

## tests

- [`conftest.py`](tests/conftest.py) — Shared pytest fixtures.
- [`screenshots.py`](tests/screenshots.py) — Render realistic macOS-style screenshots for tests and QA.
- [`test_cli.py`](tests/test_cli.py) — CLI surface: status, search, undo, doctor, reindex and argument handling.
- [`test_fileops.py`](tests/test_fileops.py) — Filesystem safety: exclusive renames, collision suffixes, settled writes.
- [`test_naming.py`](tests/test_naming.py) — Unit tests for the rename heuristic.
- [`test_ocr_real.py`](tests/test_ocr_real.py) — Real OCR on real images (RapidOCR, on-device ONNX models).
- [`test_pipeline.py`](tests/test_pipeline.py) — End-to-end pipeline behaviour on real files (sidecar OCR).
- [`test_safety_audit.py`](tests/test_safety_audit.py) — Static safety audit of the whole package.
- [`test_search_and_server.py`](tests/test_search_and_server.py) — FTS5 search behaviour and the loopback-only HTTP server.
- [`test_times.py`](tests/test_times.py) — Capture-time rules: filename timestamp -> creation time -> mtime (never ctime).
- [`test_vision_contract.py`](tests/test_vision_contract.py) — The Apple Vision helper contract, tested without macOS.
- [`test_watcher.py`](tests/test_watcher.py) — Watcher behaviour: live drops, half-written files, ignored files, backlog.
- [`test_web_ui.py`](tests/test_web_ui.py) — The search page itself: structure, security headers, and card rendering.

## tools

- [`vision_helper.swift`](tools/vision_helper.swift) — Project resource for vision helper

## website

- [`_worker.js`](website/_worker.js) — Browser logic for worker
- [`app.js`](website/app.js) — Browser interface and event handlers
- [`index.html`](website/index.html) — Main browser entry page
- [`purchase.html`](website/purchase.html) — Web page for purchase
- [`purchase.js`](website/purchase.js) — Browser logic for purchase
- [`reviews.css`](website/reviews.css) — Presentation rules for reviews
- [`reviews.html`](website/reviews.html) — Web page for reviews
- [`reviews.js`](website/reviews.js) — Browser logic for reviews
- [`styles.css`](website/styles.css) — Page layout, typography and responsive styles

## website/SnapSort-Brand/Icons

- [`Black.svg`](website/SnapSort-Brand/Icons/Black.svg) — Vector artwork for Black
- [`Color.svg`](website/SnapSort-Brand/Icons/Color.svg) — Vector artwork for Color
- [`Small.svg`](website/SnapSort-Brand/Icons/Small.svg) — Vector artwork for Small
- [`White.svg`](website/SnapSort-Brand/Icons/White.svg) — Vector artwork for White

## website/translations

- [`en.js`](website/translations/en.js) — Browser logic for en
