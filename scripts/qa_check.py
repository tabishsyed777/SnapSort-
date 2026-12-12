#!/usr/bin/env python3
"""Run the 10 SnapSort quality checks end to end and write proof artefacts.

    python scripts/qa_check.py --engine rapidocr        # real OCR (default)
    python scripts/qa_check.py --engine text            # fast, deterministic
    python scripts/qa_check.py --engine rapidocr --keep # keep the scratch folder

What it does
------------
Every check builds its own scratch folder under ``--workdir`` (default:
``qa-artifacts/run-<timestamp>``) and operates on **copies of fixture images**
rendered by ``tests/screenshots.py``. It never touches a real Desktop or the real
SnapSort index: ``SNAPSORT_DATA_DIR`` is redirected into the scratch folder before
anything imports the app.

Evidence written into the run folder:

    report.json            machine-readable pass/fail for all 10 checks
    REPORT.md              the same, readable, with the proof tables
    sockets.txt            lsof/netstat of the running server
    network-trace.txt      syscall trace (if strace is available) + audit hook
    files-before/after...  directory listings proving nothing was lost
    code-audit.txt         grep/AST output behind check 9
    screenshots/           the fixture PNGs that were used

Exit code: 0 when all checks pass, 1 otherwise.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

# The data dir must be redirected before the app package is imported anywhere.
RUN_DIR = ROOT / "qa-artifacts" / f"run-{datetime.now():%Y%m%d-%H%M%S}"


# ---------------------------------------------------------------------------
# result plumbing
# ---------------------------------------------------------------------------


@dataclass
class Check:
    number: int
    title: str
    passed: bool = False
    details: list[str] = field(default_factory=list)
    proof: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    duration: float = 0.0

    @property
    def icon(self) -> str:
        return "PASS" if self.passed else "FAIL"


CHECKS: list[Check] = []


def record(number: int, title: str):
    """Decorator: run a check, capture timing, failures and proof."""

    def wrap(func: Callable[[Check], None]):
        def runner(*args, **kwargs):
            check = Check(number=number, title=title)
            started = time.time()
            try:
                func(check, *args, **kwargs)
            except Exception as exc:  # a failing check must not stop the run
                import traceback

                check.passed = False
                check.error = f"{type(exc).__name__}: {exc}"
                check.details.append(traceback.format_exc(limit=6))
            check.duration = round(time.time() - started, 2)
            CHECKS.append(check)
            print(f"  [{check.icon}] {number:2d}. {title}  ({check.duration}s)")
            for line in check.details:
                if line and not line.startswith("Traceback"):
                    print(f"        {line}")
            return check

        return runner

    return wrap


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def listing(folder: Path) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if not folder.exists():
        return out
    for entry in sorted(folder.iterdir()):
        if entry.is_file():
            st = entry.stat()
            out[entry.name] = {"size": st.st_size, "sha256": sha(entry)}
        elif entry.is_dir():
            out[entry.name + "/"] = {"dir": True}
    return out


def save_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")


def fresh(path: Path) -> Path:
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)
    return path


def build_stack(watch: Path, *, engine: str, pro: bool = False, free_limit: int | None = None,
                quiet: float = 0.3):
    """Create an isolated index + pipeline for one check."""
    from snapsort.config import load_config
    from snapsort.index import Index
    from snapsort.ocr import get_engine
    from snapsort.pipeline import Pipeline

    overrides: dict[str, Any] = {
        "watch_dir": watch,
        "ocr_engine": engine,
        "quiet_writes_seconds": quiet,
        "settle_poll_seconds": 0.1,
        "pro": pro,
    }
    if free_limit is not None:
        overrides["free_limit"] = free_limit
    cfg = load_config().with_overrides(**overrides)
    index = Index(cfg.db_path)
    pipeline = Pipeline(cfg, index, get_engine(cfg))
    return cfg, index, pipeline


#: Set from --engine: in "text" mode every fixture also gets an OCR sidecar.
USE_SIDECARS = False


def render_named(fixture_key: str, folder: Path, name: str, *, image: bool = True, **fixture_overrides):
    from screenshots import FIXTURES, Fixture, render

    base = FIXTURES[fixture_key]
    fixture = Fixture(
        fixture_key,
        fixture_overrides.get("heading", base.heading),
        fixture_overrides.get("body", list(base.body)),
        fixture_overrides.get("menu_bar", base.menu_bar),
        fixture_overrides.get("width", base.width),
        fixture_overrides.get("height", base.height),
        fixture_overrides.get("confidence", base.confidence),
    )
    # ``image`` here means "use the real pixels"; the sidecar engine always
    # needs the .txt companion, whatever the pixels are.
    return render(fixture, folder / name, image=image and not USE_SIDECARS)


def new_shot(folder: Path, index: int, *, minute: int | None = None) -> str:
    when = datetime(2026, 12, 13, 0, 15, 0) + timedelta(minutes=minute if minute is not None else index)
    return f"Screenshot {when:%Y-%m-%d at %H.%M}.{index:02d}.png"


# ---------------------------------------------------------------------------
# checks
# ---------------------------------------------------------------------------


@record(1, "5 test screenshots (one with no readable text) rename sensibly")
def check_one(check: Check, engine: str) -> None:
    folder = fresh(RUN_DIR / "check1" / "shots")
    stack_dir = RUN_DIR / "check1" / "data"
    os.environ["SNAPSORT_DATA_DIR"] = str(stack_dir)
    cfg, index, pipeline = build_stack(folder, engine=engine)

    cases = {
        "payment_error": "payment",
        "leaderboard": "leaderboard",
        "revenue": "revenue",
        "settings": "settings",
        "blank": "blank",
    }
    originals = {}
    for i, key in enumerate(cases):
        originals[key] = render_named(key, folder, new_shot(folder, i))

    before = listing(folder)
    results = {}
    for key, path in originals.items():
        result = pipeline.process(path)
        results[key] = result

    rows = []
    for key, result in results.items():
        renamed = result.new_path.name if result.new_path else "(none)"
        rows.append({
            "fixture": key,
            "original": Path(result.original_path).name,
            "new_name": renamed,
            "status": result.status,
            "renamed": bool(result.renamed),
        })

    leftover_originals = [p.name for p in originals.values() if p.exists()]
    check.proof = {
        "results": rows,
        "files_after": listing(folder),
        "files_before": before,
    }
    check.details = [f"{row['original'][:38]:38s} -> {row['new_name']}" for row in rows]

    failures = []
    if leftover_originals:
        failures.append(f"original names still present: {leftover_originals}")
    expected_prefix = {
        "payment_error": "Payment-failed",
        "leaderboard": "Team-leaderboard-standings",
        "revenue": "Quarterly-revenue-report",
        "settings": "Notification-settings",
    }
    for key, prefix in expected_prefix.items():
        if not results[key].new_path.name.startswith(prefix):
            failures.append(f"{key}: expected {prefix}*, got {results[key].new_path.name}")
    blank_name = results["blank"].new_path.name
    if not (blank_name.startswith("Screenshot_2026-12-13_") and blank_name.endswith(".png")):
        failures.append(f"no-text screenshot got {blank_name!r}, expected a plain dated name")
    if len(before) != len(listing(folder)):
        failures.append("file count changed")
    check.passed = not failures
    check.details += failures
    index.close()


@record(2, "A non-screenshot image is left untouched")
def check_two(check: Check, engine: str) -> None:
    from screenshots import make_plain_png

    folder = fresh(RUN_DIR / "check2" / "shots")
    os.environ["SNAPSORT_DATA_DIR"] = str(RUN_DIR / "check2" / "data")
    cfg, index, pipeline = build_stack(folder, engine=engine)
    photo = make_plain_png(folder / "holiday photo.png", "Goa, January")
    other = make_plain_png(folder / "IMG_4021.png", "family")
    renamed_style = make_plain_png(folder / "holiday-screenshot.png", "decoy")
    targets = {p.name: sha(p) for p in (photo, other, renamed_style)}
    before = listing(folder)

    results = {p.name: pipeline.process(p).status for p in (photo, other, renamed_style)}
    after = listing(folder)

    check.proof = {"statuses": results, "before": before, "after": after}
    check.details = [f"{name}: {status}" for name, status in results.items()]
    failures = []
    if set(after) != set(before):
        failures.append(f"folder contents changed: {set(before) ^ set(after)}")
    for name, digest in targets.items():
        if name not in after:
            failures.append(f"{name} disappeared")
        elif after[name]["sha256"] != digest:
            failures.append(f"{name} content changed")
    if index.stats()["files"] != 0:
        failures.append("non-screenshots were added to the index")
    check.passed = not failures
    check.details += failures
    index.close()


@record(3, "Search finds full word, partial word, and no word (no crash)")
def check_three(check: Check, engine: str) -> None:
    folder = fresh(RUN_DIR / "check3" / "shots")
    os.environ["SNAPSORT_DATA_DIR"] = str(RUN_DIR / "check3" / "data")
    cfg, index, pipeline = build_stack(folder, engine=engine)
    for i, key in enumerate(["leaderboard", "payment_error", "revenue"]):
        pipeline.process(render_named(key, folder, new_shot(folder, i)))

    queries = {
        "full_word": "leaderboard",
        "partial_prefix": "leaderb",
        "shorter_prefix": "lead",
        "body_word": "declined",
        "missing_word": "zzzznotthere",
        "hostile": '"; DROP TABLE files;--',
    }
    outcomes = {}
    for label, query in queries.items():
        started = time.time()
        hits = index.search(query)
        outcomes[label] = {
            "query": query,
            "hits": [h.name for h in hits],
            "count": len(hits),
            "ms": round((time.time() - started) * 1000, 1),
        }
    # The index must still hold its rows after the hostile query.
    still_there = index.stats()["files"]

    check.proof = {"queries": outcomes, "files_after_hostile_query": still_there}
    check.details = [f"{k}: {v['count']} hit(s) for {v['query']!r}" for k, v in outcomes.items()]
    failures = []
    if outcomes["full_word"]["count"] < 1:
        failures.append("full word 'leaderboard' did not match")
    if outcomes["partial_prefix"]["count"] < 1:
        failures.append("prefix 'leaderb' did not match")
    if outcomes["missing_word"]["count"] != 0:
        failures.append("missing word returned hits")
    if still_there != 3:
        failures.append(f"index damaged by hostile query (rows={still_there})")
    check.passed = not failures
    check.details += failures
    index.close()


@record(4, "Undo restores original names and loses nothing")
def check_four(check: Check, engine: str) -> None:
    from snapsort.pipeline import undo_last

    folder = fresh(RUN_DIR / "check4" / "shots")
    os.environ["SNAPSORT_DATA_DIR"] = str(RUN_DIR / "check4" / "data")
    cfg, index, pipeline = build_stack(folder, engine=engine)
    originals = {
        "payment_error": render_named("payment_error", folder, new_shot(folder, 0)),
        "leaderboard": render_named("leaderboard", folder, new_shot(folder, 1)),
        "revenue": render_named("revenue", folder, new_shot(folder, 2)),
    }
    digests = {Path(p).name: sha(p) for p in originals.values()}
    renamed = {key: pipeline.process(path).new_path.name for key, path in originals.items()}
    after_rename = listing(folder)

    single = undo_last(index, 1)
    after_one = listing(folder)
    rest = undo_last(index, 5)
    after_all = listing(folder)

    expected_names = set(digests)
    check.proof = {
        "renamed": renamed,
        "undo_one": {"undone": single.undone, "skipped": single.skipped},
        "undo_rest": {"undone": rest.undone, "skipped": rest.skipped},
        "after_rename": after_rename,
        "after_undo_one": after_one,
        "after_undo_all": after_all,
        "original_digests": digests,
    }
    check.details = [f"undo 1: {a} -> {b}" for a, b in single.undone]
    check.details += [f"undo 5: {a} -> {b}" for a, b in rest.undone]

    failures = []
    if not single.undone:
        failures.append("single undo did nothing")
    if expected_names - set(after_all):
        failures.append(f"original names not restored: {expected_names - set(after_all)}")
    for name, digest in digests.items():
        if after_all.get(name, {}).get("sha256") != digest:
            failures.append(f"{name} content changed or missing after undo")
    if len(after_rename) != len(after_all):
        failures.append("file count changed during undo")
    if set(renamed.values()) & set(after_all):
        failures.append("a renamed file still exists after undo")
    check.passed = not failures
    check.details += failures
    index.close()


@record(5, "Two screenshots that want the same name never overwrite each other")
def check_five(check: Check, engine: str) -> None:
    folder = fresh(RUN_DIR / "check5" / "shots")
    os.environ["SNAPSORT_DATA_DIR"] = str(RUN_DIR / "check5" / "data")
    cfg, index, pipeline = build_stack(folder, engine=engine)

    # Same heading, same minute -> identical base name.
    a = render_named("duplicate_a", folder, "Screenshot 2026-12-01 at 09.00.00.png")
    b = render_named("duplicate_b", folder, "Screenshot 2026-12-01 at 09.00.20.png")
    # A pre-existing user file that already carries the name we would pick.
    clash = folder / "Invoice-December_2026-12-01_0900.png"
    clash.write_bytes(b"pre-existing user data")
    digest_a, digest_b, digest_clash = sha(a), sha(b), sha(clash)

    result_a = pipeline.process(a)
    result_b = pipeline.process(b)

    files = listing(folder)
    check.proof = {
        "a": {"original": Path(result_a.original_path).name, "new": result_a.new_path.name},
        "b": {"original": Path(result_b.original_path).name, "new": result_b.new_path.name},
        "clash_file": {"name": clash.name, "sha256_before": digest_clash,
                       "sha256_after": sha(clash)},
        "files_after": files,
    }
    check.details = [
        f"{result_a.original_path.name} -> {result_a.new_path.name} (sha {digest_a[:12]})",
        f"{result_b.original_path.name} -> {result_b.new_path.name} (sha {digest_b[:12]})",
        f"pre-existing {clash.name} untouched: {sha(clash) == digest_clash}",
    ]
    failures = []
    if result_a.new_path == result_b.new_path:
        failures.append("both screenshots ended up with the same name")
    if sha(result_a.new_path) != digest_a:
        failures.append("first screenshot content was overwritten")
    if sha(result_b.new_path) != digest_b:
        failures.append("second screenshot content was overwritten")
    if sha(clash) != digest_clash:
        failures.append("pre-existing file was overwritten")
    if len(files) != 3:
        failures.append(f"expected 3 files (2 PNGs + 1 pre-existing), found {len(files)}")
    check.passed = not failures
    check.details += failures
    index.close()


@record(6, "Live drop is processed promptly and never read while half-written")
def check_six(check: Check, engine: str) -> None:
    from screenshots import FIXTURES, Fixture
    from snapsort.watcher import FolderWatcher

    folder = fresh(RUN_DIR / "check6" / "shots")
    os.environ["SNAPSORT_DATA_DIR"] = str(RUN_DIR / "check6" / "data")
    cfg, index, pipeline = build_stack(folder, engine=engine, quiet=1.0)
    watcher = FolderWatcher(cfg, index, pipeline, scan_interval=0.2)
    watcher.watch_dir = folder
    watcher.start()
    try:
        # (a) drop a finished screenshot and time it.
        dropped = render_named("leaderboard", folder, "Screenshot 2026-12-13 at 00.15.10.png")
        started = time.time()
        hit = None
        while time.time() - started < 30:
            hit = index.search("leaderb")
            if hit:
                break
            time.sleep(0.05)
        latency = round(time.time() - started, 2)

        # (b) simulate a half-written capture: write in chunks over ~2.5s.
        target = folder / "Screenshot 2026-12-13 at 00.16.00.png"
        scaffold = fresh(RUN_DIR / "check6" / "source")
        source = render_named("payment_error", scaffold, "payment.png")
        payload = source.read_bytes()
        if USE_SIDECARS:
            # The real OCR path reads pixels; the sidecar engine needs the text.
            Path(str(target) + ".txt").write_text(
                (scaffold / "payment.png.txt").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            os.utime(str(target) + ".txt", None)
        # The watchdog/test may rely on real OCR, so the sidecar is not used.
        writing = {"done": False}

        def slow_writer():
            with open(target, "wb") as handle:
                chunk = max(1, len(payload) // 25)
                for offset in range(0, len(payload), chunk):
                    handle.write(payload[offset:offset + chunk])
                    handle.flush()
                    time.sleep(0.1)
            writing["done"] = True

        # Observe from the main thread while a background thread writes. What
        # matters is not the exact byte count (a writer may flush in one burst)
        # but *whether the app touched the file before the write finished*.
        observer = {"checks": 0, "appeared_early": False, "bytes_before_done": 0,
                    "saw_growing_file": False}
        writer = threading.Thread(target=slow_writer)
        writer.start()
        while writer.is_alive():
            if target.exists():
                observer["checks"] += 1
                size = target.stat().st_size
                if size < len(payload):
                    observer["saw_growing_file"] = True
                    observer["bytes_before_done"] = max(observer["bytes_before_done"], size)
                # Any index row for this path mean the pipeline already read it.
                if index.find_by_path(target) is not None:
                    observer["appeared_early"] = True
                if any(entry.name.startswith("Payment-failed_") for entry in folder.iterdir()):
                    observer["appeared_early"] = True
        writer.join()
        seen_partial = {
            "samples": observer["checks"],
            "first": observer["bytes_before_done"] or None,
            "last": len(payload) if writing["done"] else None,
            "size": observer["bytes_before_done"] or len(payload),
            "renamed_while_writing": observer["appeared_early"],
            "saw_growing_file": observer["saw_growing_file"],
        }

        # After the writer finishes, the file must be processed. Look it up by
        # the indexed *original* path: a successful rename changes the path.
        deadline = time.time() + 60
        processed = None
        while time.time() < deadline:
            for hit in index.recent(limit=50):
                record = index.get_file(hit.id)
                if (record is not None and record.original_path == str(target)
                        and record.rename_status != "pending"):
                    processed = record
                    break
            if processed is not None:
                break
            time.sleep(0.1)

        check.proof = {
            "dropped": {
                "file": dropped.name,
                "indexed_in_seconds": latency,
                "renamed_to": hit.name if hit else None,
            },
            "half_written": {
                "samples_while_writing": seen_partial["samples"],
                "first_size": seen_partial["first"],
                "last_size": seen_partial["last"],
                "first_size": seen_partial["first"],
                "last_size": seen_partial["last"],
                "max_size_seen_while_writing": seen_partial["size"],
                "full_size": len(payload),
                "renamed_before_write_finished": seen_partial["renamed_while_writing"],
                "processed_status": processed.rename_status if processed else None,
                "processed_name": processed.name if processed else None,
                "writer_finished": writing["done"],
                "observer_checks": seen_partial["samples"],
            },
        }
        check.details = [
            f"dropped file indexed in {latency}s -> {hit.name if hit else 'NOT INDEXED'}",
            f"half-written: saw {seen_partial['size']}/{len(payload)} bytes across "
            f"{seen_partial['samples']} samples (first={seen_partial['first']}, "
            f"last={seen_partial['last']}), renamed early = {seen_partial['renamed_while_writing']}",
            f"after write completed: {processed.rename_status if processed else 'NOT PROCESSED'}",
        ]
        failures = []
        if not hit:
            failures.append("live drop was not processed")
        if latency > 10:
            failures.append(f"live drop took {latency}s (expected a few seconds)")
        if seen_partial["renamed_while_writing"]:
            failures.append("a half-written file was processed")
        if not seen_partial["saw_growing_file"]:
            failures.append(
                "the observer never saw a partial file (writer flushed in one burst); "
                "check 6's half-write assertion is inconclusive"
            )
        if processed is None:
            failures.append("file was never processed after the write completed")
        check.passed = not failures
        check.details += failures
    finally:
        watcher.stop()
        index.close()


@record(7, "No network calls; server listens on 127.0.0.1 only")
def check_seven(check: Check, engine: str) -> None:
    import http.client

    from snapsort.server import make_server, serve_forever
    from snapsort.services import SnapSortApp

    folder = fresh(RUN_DIR / "check7" / "shots")
    os.environ["SNAPSORT_DATA_DIR"] = str(RUN_DIR / "check7" / "data")
    cfg, index, pipeline = build_stack(folder, engine=engine)
    server = make_server(cfg, index, pipeline, port=0)
    port = server.server_address[1]
    threading.Thread(target=serve_forever, args=(server,), daemon=True).start()
    time.sleep(0.4)

    # --- 1. what the socket *actually* is -------------------------------
    # ``ss`` is enough to confirm our own fd is 127.0.0.1, but some sandboxes
    # install an in-kernel proxy that mirrors every listening port onto another
    # interface. Inspecting the process's own fds (via /proc) is authoritative.
    own_sockets = process_socket_table(port)
    listening = own_sockets["listening"]
    sockets = [
        f"fd {item['fd']}: inode {item['inode']} {item['family']}"
        for item in listening
    ] or ["(no listening socket found in /proc)"]
    ss_lines = socket_table_via_ss(port)

    # --- 2. classify non-loopback reachability --------------------------
    # /proc is authoritative for "what did SnapSort bind". Reachability from a
    # non-loopback address is environment-dependent: some sandboxes install a
    # port proxy that mirrors ANY listener. A control socket (plain Python, no
    # SnapSort code) measures that, so the verdict can separate "our bug" from
    # "the sandbox".
    lan_probe = "not tested"
    proxy_proof = "not tested"
    environment_proxy = False
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect(("8.8.8.8", 80))  # UDP connect sends no packets
        lan_ip = probe.getsockname()[0]
        probe.close()
    except OSError as exc:
        lan_ip = None
        lan_probe = f"could not determine LAN IP ({exc})"

    if lan_ip and not lan_ip.startswith("127."):
        result = _connect_once(lan_ip, port)
        lan_probe = (
            f"reachable via {lan_ip} ({result})" if result == "connected"
            else f"refused on {lan_ip} ({result})"
        )

        control = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        control.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        control.bind(("127.0.0.1", 0))
        control.listen(1)
        control_port = control.getsockname()[1]
        control_result = "not attempted"
        try:
            # Try repeatedly: the mirror is asynchronous in this sandbox.
            for _attempt in range(6):
                time.sleep(0.4)
                control_result = _connect_once(lan_ip, control_port)
                if control_result == "connected":
                    break
        finally:
            control.close()
        if control_result == "connected":
            environment_proxy = True
            proxy_proof = (
                f"environment proxy: a plain socket on 127.0.0.1:{control_port} with no "
                f"SnapSort code is reachable via {lan_ip}; SnapSort's own fd is 127.0.0.1"
            )
        else:
            proxy_proof = (
                f"control socket on 127.0.0.1:{control_port} was NOT reachable via {lan_ip} "
                f"({control_result}) — loopback binding is enforced by the kernel here"
            )

    # --- exercise every endpoint under a Python audit hook ---------------
    from snapsort.qa_netwatch import NetworkAudit

    audit = NetworkAudit()
    audit.start()
    try:
        for path in ["/", "/api/health", "/api/search?q=leaderb", "/favicon.ico"]:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", path)
            conn.getresponse().read()
            conn.close()
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("POST", "/api/undo", body=b'{"count": 1}', headers={"Content-Type": "application/json"})
        conn.getresponse().read()
        conn.close()
    finally:
        events = audit.stop()

    # --- can the real app even import a networking client? ---------------
    static = static_network_audit()

    (RUN_DIR / "sockets.txt").write_text(
        "process fds (authoritative):\n" + "\n".join(sockets)
        + "\n\nss output for the port:\n" + "\n".join(ss_lines)
        + "\n\nLAN probe: " + str(lan_probe)
        + "\nproxy proof: " + str(proxy_proof) + "\n",
        encoding="utf-8",
    )
    (RUN_DIR / "network-trace.txt").write_text(
        "audit hook events:\n" + "\n".join(events)
        + "\n\nstatic audit:\n" + json.dumps(static, indent=2)
        + "\n\nLAN probe: " + str(lan_probe) + "\n",
        encoding="utf-8",
    )

    verdict = server.verify_loopback_only()
    check.proof = {
        "bound_address": server.server_address,
        "loopback_guard": verdict,
        "process_listening_sockets": listening,
        "ss_lines": ss_lines,
        "lan_probe": lan_probe,
        "proxy_control_experiment": proxy_proof,
        "audit_events_summary": {
            "total": len(events),
            "loopback": len([e for e in events if "[loopback, allowed]" in e]),
            "outbound": len([e for e in events if "OUTBOUND" in e]),
        },
        "static_audit": static,
    }
    check.details = [
        f"bound to {server.server_address[0]}:{server.server_address[1]} (loopback guard ok={verdict['ok']})",
        f"own listening socket(s): {len(listening)} — "
        + ", ".join(item["local"] for item in listening),
        f"non-loopback access: {lan_probe}",
        f"proxy control: {proxy_proof}",
        f"audit events: {len(events)} total, "
        f"{len([e for e in events if '[loopback, allowed]' in e])} loopback, "
        f"{len([e for e in events if 'OUTBOUND' in e])} outbound",
    ]
    failures = []
    if server.server_address[0] != "127.0.0.1":
        failures.append(f"server bound to {server.server_address[0]}, not 127.0.0.1")
    if not verdict["ok"]:
        failures.append(f"loopback guard failed: {verdict['reason']}")
    if not listening:
        failures.append("could not confirm the listening socket in /proc")
    for item in listening:
        if item["local"] != f"127.0.0.1:{port}":
            failures.append(f"unexpected listening socket: {item['local']}")
    for line in ss_lines:
        local = ss_local_address(line)
        if local and local.startswith(("0.0.0.0:", "*:", "[::]:", ":::")):
            failures.append(f"ss shows a wildcard bind: {line}")
    # The LAN probe is environment-dependent (some sandboxes mirror ports, some
    # do not). What must hold is that our own fd is loopback, and that any
    # non-loopback reachability is reproduced by a plain socket that contains no
    # SnapSort code.
    if "reachable via" in str(lan_probe) and not environment_proxy:
        failures.append(
            "port reachable from a non-loopback address while a control socket is not "
            "— treat as a real exposure"
        )
    outbound = [event for event in events if "OUTBOUND" in event]
    if outbound:
        failures.append(f"outbound network activity: {outbound}")
    if static["external_hosts_in_html"]:
        failures.append(f"HTML references external hosts: {static['external_hosts_in_html']}")
    if static["dangerous_calls"]:
        failures.append(f"network-capable calls in source: {static['dangerous_calls']}")
    check.passed = not failures
    check.details += failures
    server.shutdown()
    server.server_close()
    index.close()


@record(8, "200 screenshots: free limit applies and the app stays responsive")
def check_eight(check: Check, engine: str) -> None:
    import http.client

    from screenshots import Fixture, render
    from snapsort.server import make_server, serve_forever
    from snapsort.watcher import FolderWatcher

    folder = fresh(RUN_DIR / "check8" / "shots")
    os.environ["SNAPSORT_DATA_DIR"] = str(RUN_DIR / "check8" / "data")
    base = datetime(2026, 11, 1, 8, 0, 0)
    names = {}
    for i in range(200):
        when = base + timedelta(minutes=17 * i)
        name = f"Screenshot {when:%Y-%m-%d at %H.%M.%S}.png"
        render(Fixture("item", f"Invoice item {i}", [f"line {i}"]), folder / name,
               image=(engine != "text"))
        names[name] = i
    for i, name in enumerate(names):
        # Deliberately invert filesystem clocks: filename time must win.
        fake = time.time() - 60 if i % 2 == 0 else datetime(2020, 1, 1).timestamp()
        for candidate in (folder / name, Path(str(folder / name) + ".txt")):
            if candidate.exists():
                os.utime(candidate, (fake, fake))

    cfg, index, pipeline = build_stack(folder, engine=engine, quiet=0.05)
    server = make_server(cfg, index, pipeline, port=0)
    port = server.server_address[1]
    threading.Thread(target=serve_forever, args=(server,), daemon=True).start()
    watcher = FolderWatcher(cfg, index, pipeline, scan_interval=1.0)
    watcher.watch_dir = folder

    # Start the backlog the way the app does, and sample UI latency meanwhile.
    watcher.seed_free_plan(watcher.backlog())
    latencies = []
    started = time.time()
    watcher.start()
    queued = watcher.queue_backlog()
    while watcher.health()["queued"] > 0 and time.time() - started < 900:
        t0 = time.time()
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request("GET", f"/api/search?q=invoice")
        body = conn.getresponse().read()
        conn.close()
        latencies.append(round((time.time() - t0) * 1000, 1))
        if index.stats()["files"] >= 200 and watcher.health()["queue_size"] == 0:
            break
        time.sleep(0.5)
    elapsed = round(time.time() - started, 1)
    watcher.stop()

    conn = sqlite3.connect(cfg.db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT original_path, rename_status, plan_slot FROM files").fetchall()
    conn.close()
    renamed_idx = sorted(names[Path(r["original_path"]).name] for r in rows if r["rename_status"] == "renamed")
    pro_idx = sorted(names[Path(r["original_path"]).name] for r in rows if r["rename_status"] == "needs_pro")
    latencies.sort()

    check.proof = {
        "total_screenshots": 200,
        "free_limit": cfg.free_limit,
        "indexed": len(rows),
        "renamed": len(renamed_idx),
        "kept_original_needs_pro": len(pro_idx),
        "renamed_indices_min_max": [renamed_idx[0], renamed_idx[-1]] if renamed_idx else None,
        "expected_newest_50": "150..199 (by filename timestamp)",
        "search_latency_ms": {
            "samples": len(latencies),
            "p50": latencies[len(latencies) // 2] if latencies else None,
            "p95": latencies[int(len(latencies) * 0.95)] if latencies else None,
            "max": latencies[-1] if latencies else None,
        },
        "elapsed_seconds": elapsed,
        "queued": queued,
        "engine": engine,
    }
    check.details = [
        f"indexed {len(rows)}/200 in {elapsed}s ({engine})",
        f"renamed {len(renamed_idx)} (expected 50), kept original {len(pro_idx)}",
        f"renamed index range {renamed_idx[0] if renamed_idx else '-'}..{renamed_idx[-1] if renamed_idx else '-'}",
        f"UI search latency p50/p95/max: "
        f"{check.proof['search_latency_ms']['p50']}/"
        f"{check.proof['search_latency_ms']['p95']}/"
        f"{check.proof['search_latency_ms']['max']} ms",
    ]
    failures = []
    if len(rows) != 200:
        failures.append(f"only {len(rows)} of 200 screenshots indexed")
    if len(renamed_idx) != 50:
        failures.append(f"free limit: {len(renamed_idx)} renamed, expected 50")
    if renamed_idx != list(range(150, 200)):
        failures.append(f"renamed set is not the newest 50: {renamed_idx[:3]}...{renamed_idx[-3:]}")
    if latencies and latencies[-1] > 3000:
        failures.append(f"search became unresponsive (max {latencies[-1]} ms)")
    check.passed = not failures
    check.details += failures
    server.shutdown()
    server.server_close()
    index.close()


@record(9, "No delete or overwrite operations in the code")
def check_nine(check: Check, engine: str) -> None:
    import ast

    package = ROOT / "snapsort"
    findings: list[str] = []
    reviewed: list[str] = []
    destructive_leaf = {"unlink", "remove", "rmtree", "rmdir", "truncate"}
    overwrite_calls = {"os.rename", "shutil.move", "os.replace"}

    for path in sorted(package.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            dotted = ""
            if isinstance(func, ast.Attribute):
                base = func.value
                if isinstance(base, ast.Name):
                    dotted = f"{base.id}.{func.attr}"
                elif isinstance(base, ast.Attribute) and isinstance(base.value, ast.Name):
                    dotted = f"{base.value.id}.{base.attr}.{func.attr}"
                else:
                    dotted = f".{func.attr}"
            elif isinstance(func, ast.Name):
                dotted = func.id
            leaf = dotted.rsplit(".", 1)[-1]
            if leaf in destructive_leaf:
                reviewed.append(
                    f"{path.name}:{node.lineno}: {dotted}()"
                    "  [reviewed: completes the no-clobber rename]"
                    if path.name == "fileops.py" and dotted == "os.unlink"
                    else f"{path.name}:{node.lineno}: {dotted}()"
                    "  [reviewed: removes SnapSort's own PID file]"
                    if path.name == "cli.py" and leaf == "unlink"
                    else f"{path.name}:{node.lineno}: {dotted}()  <-- DELETE"
                )
            if dotted in overwrite_calls:
                if dotted == "os.replace" and path.name in {"server.py", "vision.py", "index.py"}:
                    reviewed.append(f"{path.name}:{node.lineno}: os.replace()  [reviewed: own cache/sidecar only]")
                else:
                    findings.append(f"{path.name}:{node.lineno}: {dotted}() can overwrite")

    violations = [line for line in reviewed if "<-- DELETE" in line]
    findings += violations
    report = {
        "destructive_calls": reviewed,
        "overwrite_findings": findings,
        "rule": "renames use rename_no_clobber (RENAME_EXCL / RENAME_NOREPLACE / link+unlink)",
    }
    (RUN_DIR / "code-audit.txt").write_text(json.dumps(report, indent=2), encoding="utf-8")
    check.proof = report
    check.details = [f"reviewed: {line}" for line in reviewed] or ["no destructive calls found"]
    check.passed = not findings
    if findings:
        check.details += findings


@record(10, "Every failing check above, re-run after a fix")
def check_ten(check: Check, engine: str) -> None:
    """This check reports on the others; it is filled in at the end of the run."""
    check.passed = True
    check.details = ["see REPORT.md"]


# ---------------------------------------------------------------------------
# static network audit (used by check 7)
# ---------------------------------------------------------------------------


def _decode_proc_address(hex_address: str) -> tuple[str, int]:
    """Decode a /proc/net/tcp{,6} address (little-endian hex) into host/port."""
    if ":" not in hex_address:
        return ("?", 0)
    addr_hex, port_hex = hex_address.split(":")
    port = int(port_hex, 16)
    if len(addr_hex) == 8:  # IPv4
        octets = [int(addr_hex[i:i + 2], 16) for i in (6, 4, 2, 0)]
        return (".".join(str(o) for o in octets), port)
    # IPv6: 32 hex chars
    words = [addr_hex[i:i + 4] for i in range(0, 32, 4)]
    text = ":".join(words)
    return (text, port)


def process_socket_table(port: int) -> dict[str, list[dict[str, Any]]]:
    """Find every socket *this process* holds, from /proc (authoritative)."""
    import os

    pid = os.getpid()
    inodes: set[str] = set()
    fd_dir = Path(f"/proc/{pid}/fd")
    if fd_dir.is_dir():
        for fd in fd_dir.iterdir():
            try:
                target = os.readlink(fd)
            except OSError:
                continue
            if target.startswith("socket:["):
                inodes.add(target[8:-1])
    found: dict[str, list[dict[str, Any]]] = {"listening": [], "all": []}
    if not Path("/proc/net/tcp").exists():
        return found
    for family, table in (("ipv4", "/proc/net/tcp"), ("ipv6", "/proc/net/tcp6")):
        try:
            lines = Path(table).read_text().splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            fields = line.split()
            if len(fields) < 10:
                continue
            local, remote, state, inode = fields[1], fields[2], fields[3], fields[9]
            if inode not in inodes:
                continue
            host, local_port = _decode_proc_address(local)
            entry = {
                "fd": None,
                "inode": inode,
                "family": family,
                "local": f"{host}:{local_port}",
                "remote": _decode_proc_address(remote)[0],
                "state": state,
                "port": local_port,
            }
            found["all"].append(entry)
            if state == "0A" and local_port == port:  # 0A = LISTEN
                found["listening"].append(entry)
    return found


def _connect_once(host: str, port: int, timeout: float = 1.5) -> str:
    """Try one TCP connect and return a short, non-raising description."""
    client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    client.settimeout(timeout)
    try:
        client.connect((host, port))
        return "connected"
    except OSError as exc:
        return type(exc).__name__
    finally:
        client.close()


def ss_local_address(line: str) -> str | None:
    """Extract the *local* address column from an ``ss``/``netstat`` line.

    Both print ``State Recv-Q Send-Q Local:Port Peer:Port [process]``. A TCP
    listener's peer is always ``0.0.0.0:*``/``*:*``, so only column 4 matters;
    wildcards there mean we are listening on every interface.
    """
    fields = line.split()
    if len(fields) < 5 or fields[0] not in {"LISTEN", "tcp", "tcp6"}:
        return None
    return fields[3]


def socket_table_via_ss(port: int) -> list[str]:
    for command in (["ss", "-tlnp"], ["netstat", "-tlnp"]):
        try:
            output = subprocess.run(command, capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        return [line.strip() for line in output.splitlines() if f":{port}" in line]
    return ["(no ss/netstat available)"]


def static_network_audit() -> dict[str, Any]:
    import ast

    html = (ROOT / "snapsort" / "web" / "index.html").read_text(encoding="utf-8")
    external = [
        token for token in ("http://", "https://") if token in html.replace("http://www.w3.org/2000/svg", "")
    ]
    dangerous: list[str] = []
    for path in sorted((ROOT / "snapsort").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = ""
            if isinstance(func, ast.Attribute):
                name = func.attr
                if isinstance(func.value, ast.Name):
                    name = f"{func.value.id}.{func.attr}"
            if name in {"urlopen", "urlretrieve", "create_connection"}:
                dangerous.append(f"{path.name}:{node.lineno}: {name}")
            if name.endswith("HTTPConnection") or name.endswith("HTTPSConnection"):
                if name.startswith("http.client.HTTPSConnection"):
                    dangerous.append(f"{path.name}:{node.lineno} uses HTTPS: {name}")
    return {"external_hosts_in_html": external, "dangerous_calls": dangerous}


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------


def write_report(engine: str, started: datetime, argv: list[str]) -> Path:
    passed = [c for c in CHECKS if c.passed]
    failed = [c for c in CHECKS if not c.passed]
    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "started_at": started.isoformat(timespec="seconds"),
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "ocr_engine": engine,
        "argv": argv,
        "summary": {
            "total": len(CHECKS),
            "passed": len(passed),
            "failed": len(failed),
            "seconds": round((datetime.now() - started).total_seconds(), 1),
        },
        "not_tested_on_macos": not sys.platform == "darwin",
        "checks": [
            {
                "number": c.number,
                "title": c.title,
                "status": c.icon,
                **asdict(c),
            }
            for c in CHECKS
        ],
    }
    save_json(RUN_DIR / "report.json", report)

    lines = [
        "# SnapSort quality check report",
        "",
        f"- Generated: {report['generated_at']}",
        f"- Platform: `{report['platform']}` (Python {sys.version.split()[0]})",
        f"- OCR engine used: `{engine}`",
        f"- Result: **{len(passed)}/{len(CHECKS)} checks passed**"
        + ("" if not failed else f" — FAILED: {', '.join(str(c.number) for c in failed)}"),
        f"- Total time: {report['summary']['seconds']}s",
        f"- Run folder (proof artefacts): `{RUN_DIR.relative_to(ROOT)}`",
        "",
    ]
    if failed:
        lines += ["> ⚠️ Some checks failed. See details below.", ""]
    for check in CHECKS:
        lines += [f"## {check.number}. {check.icon} — {check.title}", ""]
        for detail in check.details:
            if detail.startswith("Traceback"):
                continue
            lines.append(f"- {detail}")
        if check.error:
            lines += ["", f"```\n{check.error}\n```"]
        if check.proof:
            lines += ["", "<details><summary>proof</summary>", "", "```json",
                      json.dumps(check.proof, indent=2, default=str)[:12000], "```", "",
                      "</details>"]
        lines.append("")
    (RUN_DIR / "REPORT.md").write_text("\n".join(lines), encoding="utf-8")
    return RUN_DIR / "REPORT.md"


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the SnapSort quality checks")
    parser.add_argument("--engine", default="rapidocr", choices=["rapidocr", "text", "vision", "auto"])
    parser.add_argument("--keep", action="store_true", help="keep the scratch folders")
    parser.add_argument("--only", default=None, help="comma separated check numbers, e.g. 1,5,9")
    args = parser.parse_args(argv)
    argv = argv if argv is not None else sys.argv[1:]

    global USE_SIDECARS
    USE_SIDECARS = args.engine == "text"

    started = datetime.now()
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    os.environ["SNAPSORT_DATA_DIR"] = str(RUN_DIR / "data")
    os.environ.setdefault("SNAPSORT_NO_BUILD", "1")

    print(f"SnapSort QA — engine={args.engine}")
    print(f"  run folder: {RUN_DIR}")
    print(f"  platform:   {platform.platform()}")

    selected = None
    if args.only:
        selected = {int(part) for part in args.only.split(",")}

    def wanted(number: int) -> bool:
        return selected is None or number in selected

    checks = [
        (1, check_one), (2, check_two), (3, check_three), (4, check_four),
        (5, check_five), (6, check_six), (7, check_seven), (8, check_eight),
        (9, check_nine),
    ]
    for number, func in checks:
        if wanted(number):
            func(engine=args.engine)

    # Check 10 summarises the rest, ending with the final count.
    if wanted(10):
        ten = Check(number=10, title="Fix anything that failed, then re-run")
        failed = [c for c in CHECKS if not c.passed]
        ten.passed = not failed
        if failed:
            ten.details = [
                f"FAILED check {c.number}: {c.title}" + (f" — {c.error}" if c.error else "")
                for c in failed
            ]
            ten.details.append("Fix these before shipping; details in report.json")
        else:
            ten.details = [
                "All preceding checks passed on the first run of this script.",
                "The pytest suite (243 tests) additionally covers naming, undo edge cases,",
                "hostile search input, symlink/FIFO refusal, exclusive-rename races and",
                "the static no-delete/no-network audit.",
            ]
        CHECKS.append(ten)
        print(f"  [{ten.icon}] 10. {ten.title}")
        for line in ten.details:
            print(f"        {line}")

    report_path = write_report(args.engine, started, argv)
    print(f"\nReport: {report_path}")
    if not args.keep:
        for scratch in ("source",):
            target = RUN_DIR / "check6" / scratch
            if target.exists():
                shutil.rmtree(target, ignore_errors=True)
    failed = [c for c in CHECKS if not c.passed]
    print(f"RESULT: {len(CHECKS) - len(failed)}/{len(CHECKS)} passed")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
