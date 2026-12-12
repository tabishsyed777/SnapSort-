"""Command-line interface: ``snapsort <command>``.

Commands
--------
run       Start the watcher + search server in the foreground (⌘-Q to stop).
start     Install & start as a per-user launchd agent (menu-bar-less daemon).
stop      Stop the launchd agent.
status    Print index, plan, watcher and server status.
open      Open the local search page in the default browser.
search    Print search results in the terminal (same FTS index).
undo      Undo the last rename, or the last N with ``snapsort undo 5``.
reindex   OCR files that are not indexed yet (respects the free limit).
doctor    Explain folder detection, OCR engine and any permission issues.
menubar   Run the menu-bar version (requires the ``rumps`` extra).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import sys
import webbrowser
from dataclasses import asdict
from pathlib import Path

from . import __version__
from .config import Config, load_config
from .index import Index, parse_undo_count
from .ocr import NullEngine, get_engine
from .pipeline import Pipeline, undo_last
from .watcher import FolderWatcher

log = logging.getLogger("snapsort")


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _setup_logging(cfg: Config, verbose: bool = False, to_file: bool = True) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    root = logging.getLogger()
    root.setLevel(level)
    for handler in list(root.handlers):
        root.removeHandler(handler)
    formatter = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%H:%M:%S")
    stream = logging.StreamHandler(sys.stderr)
    stream.setFormatter(formatter)
    root.addHandler(stream)
    if to_file:
        cfg.data_dir.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(cfg.log_path, encoding="utf-8")
        file_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
        root.addHandler(file_handler)


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def _cfg_from_args(args: argparse.Namespace) -> Config:
    cfg = load_config()
    if getattr(args, "data_dir", None):
        cfg = load_config(Path(args.data_dir))
    overrides: dict = {
        "port": getattr(args, "port", None),
        "ocr_engine": getattr(args, "engine", None),
    }
    if getattr(args, "watch_dir", None):
        overrides["watch_dir"] = Path(args.watch_dir).expanduser().resolve()
    if getattr(args, "pro", False):
        overrides["pro"] = True
    return cfg.with_overrides(**overrides)


def _engine_for(cfg: Config, args: argparse.Namespace):
    return get_engine(cfg)


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------


def cmd_run(args: argparse.Namespace) -> int:
    """Foreground watcher + search server until Ctrl-C / SIGTERM."""
    cfg = _cfg_from_args(args)
    _setup_logging(cfg, verbose=args.verbose)
    from .services import SnapSortApp

    if cfg.watch_dir is None:
        print("No screenshot folder found. Use --watch-dir or run `snapsort doctor`.", file=sys.stderr)
        return 2
    app = SnapSortApp(cfg, scan_interval=args.scan_interval)
    stop_event = __import__("threading").Event()

    def _handle(_signum, _frame):  # noqa: ANN001
        log.info("shutting down…")
        stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _handle)
        except (ValueError, OSError):  # pragma: no cover - not main thread
            pass

    url = app.start_services(port=cfg.port)
    cfg.pid_path.write_text(str(os.getpid()), encoding="utf-8")
    log.info("SnapSort %s · OCR=%s · data=%s", __version__, app.engine_name, cfg.data_dir)
    log.info("watching %s", app.watcher.watch_dir if app.watcher else "—")
    log.info("search UI: %s", url)
    if app.watcher is not None:
        queued = app.watcher.queue_backlog()
        if queued:
            log.info("%s existing screenshot(s) queued for first-time indexing", queued)
    if not args.no_browser and args.open:
        webbrowser.open(url)
    try:
        while not stop_event.wait(0.5):
            pass
    finally:
        app.close()
        try:
            cfg.pid_path.unlink()
        except OSError:
            pass
    return 0


def cmd_start(args: argparse.Namespace) -> int:
    from .launchd import install_agent, plist_path

    cfg = _cfg_from_args(args)
    code, message = install_agent(cfg)
    print(message)
    if code == 0:
        print(f"search UI: http://127.0.0.1:{cfg.port}/")
        print(f"agent plist: {plist_path()}")
    return code


def cmd_stop(args: argparse.Namespace) -> int:
    from .launchd import unload_agent

    code, message = unload_agent()
    print(message)
    return code


def cmd_status(args: argparse.Namespace) -> int:
    cfg = _cfg_from_args(args)
    index = Index(cfg.db_path)
    try:
        stats = index.stats()
        server = _probe_server(cfg.port)
        # Report the engine the *running* server uses; fall back to the local
        # resolution when nothing is running.
        engine_name = (
            (server or {}).get("engines", {}).get("ocr")
            or getattr(get_engine(cfg), "name", "unknown")
        )
        payload = {
            "version": __version__,
            "data_dir": str(cfg.data_dir),
            "db": str(cfg.db_path),
            "watch_dir": str(cfg.watch_dir) if cfg.watch_dir else None,
            "plan": "pro" if cfg.pro else "free",
            "free_limit": cfg.free_limit,
            "organised": stats["planned"],
            "renamed": stats["renamed"],
            "indexed": stats["files"],
            "undoable": index.undoable_count(),
            "server": server,
            "engine": engine_name,
        }
    finally:
        index.close()
    if args.json:
        _print(payload)
    else:
        print(f"SnapSort {payload['version']}")
        print(f"  data dir    {payload['data_dir']}")
        print(f"  watch dir   {payload['watch_dir']}")
        print(f"  plan        {payload['plan']} ({payload['organised']}/{cfg.free_limit} organised)")
        print(f"  indexed     {payload['indexed']} screenshots, {payload['renamed']} renamed")
        print(f"  undoable    {payload['undoable']} rename(s)")
        print(f"  ocr engine  {payload['engine']}")
        server = payload["server"]
        if server:
            watcher = server.get("watcher") or {}
            print(
                f"  server      {server['bound_to']} (loopback only: "
                f"{server.get('loopback_only', {}).get('ok')})"
            )
            print(
                f"  watcher     alive={watcher.get('alive')} "
                f"queue={watcher.get('queue_size')} processed={watcher.get('processed')} "
                f"errors={watcher.get('errors')}"
            )
        else:
            print(f"  server      not running on 127.0.0.1:{cfg.port}")
    return 0


def cmd_open(args: argparse.Namespace) -> int:
    cfg = _cfg_from_args(args)
    url = f"http://127.0.0.1:{cfg.port}/"
    if _probe_server(cfg.port) is None:
        print("SnapSort is not running. Start it with `snapsort run` or `snapsort start`.", file=sys.stderr)
        return 1
    webbrowser.open(url)
    print(url)
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    cfg = _cfg_from_args(args)
    index = Index(cfg.db_path)
    try:
        hits = index.search(" ".join(args.terms), limit=args.limit)
    finally:
        index.close()
    if args.json:
        _print([asdict(hit) for hit in hits])
        return 0
    if not hits:
        print("No matches.")
        return 0
    for hit in hits:
        snippet = " ".join(hit.snippet.replace("<mark>", "[").replace("</mark>", "]").split())
        print(f"{hit.name}\n  {hit.path}\n  {snippet[:200]}\n")
    return 0


def cmd_undo(args: argparse.Namespace) -> int:
    cfg = _cfg_from_args(args)
    try:
        count = parse_undo_count(args.count)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    index = Index(cfg.db_path)
    try:
        outcome = undo_last(index, count)
    finally:
        index.close()
    for renamed, restored in outcome.undone:
        print(f"restored {renamed} -> {restored}")
    for path, reason in outcome.skipped:
        print(f"skipped  {path}: {reason}", file=sys.stderr)
    if not outcome.undone and not outcome.skipped:
        print("Nothing to undo.")
    return 0


def cmd_reindex(args: argparse.Namespace) -> int:
    cfg = _cfg_from_args(args)
    _setup_logging(cfg, verbose=args.verbose)
    if cfg.watch_dir is None:
        print("No screenshot folder found.", file=sys.stderr)
        return 2
    engine = _engine_for(cfg, args)
    if isinstance(engine, NullEngine):
        print("No OCR engine available. Run `snapsort doctor`.", file=sys.stderr)
        return 3
    index = Index(cfg.db_path)
    try:
        pipeline = Pipeline(cfg, index, engine)
        watcher = FolderWatcher(cfg, index, pipeline)
        watcher.watch_dir = Path(cfg.watch_dir)
        backlog = watcher.backlog()
        if args.limit:
            backlog = backlog[: args.limit]
        renamed = 0
        for position, path in enumerate(reversed(backlog), 1):
            result = pipeline.process(path)
            if result.renamed:
                renamed += 1
                print(f"[{position}/{len(backlog)}] {result.original_path.name} -> {result.new_path.name}")
            elif result.status in ("needs_pro", "error", "skipped"):
                print(f"[{position}/{len(backlog)}] {path.name}: {result.status} ({result.reason})")
        print(f"done: {renamed} renamed, {len(backlog)} considered")
    finally:
        index.close()
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    from .doctor import run_doctor

    return run_doctor(_cfg_from_args(args), verbose=args.verbose)


def cmd_menubar(args: argparse.Namespace) -> int:
    from .menubar import run_menubar

    return run_menubar(_cfg_from_args(args))


def _probe_server(port: int) -> dict | None:
    """Check the loopback server. Uses http.client to 127.0.0.1 (no network)."""
    import http.client

    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1.5)
        conn.request("GET", "/api/health")
        response = conn.getresponse()
        body = response.read(65536)
        conn.close()
        if response.status == 200:
            return json.loads(body.decode("utf-8"))
    except (OSError, ValueError):
        return None
    return None


# ---------------------------------------------------------------------------
# parser
# ---------------------------------------------------------------------------


GLOBAL_OPTIONS = ("--data-dir", "--watch-dir", "--port", "--engine", "--pro", "-v", "--verbose", "--version")


def _hoist_global_options(argv: list[str]) -> list[str]:
    """Let global flags appear after the subcommand too.

    ``snapsort run --watch-dir ~/Shots`` is the natural thing to type, so the
    flags are moved in front of the subcommand when argparse would otherwise
    reject them. Values attached with ``=`` are handled as one token.
    """
    if not argv:
        return argv
    hoisted: list[str] = []
    rest: list[str] = []
    index = 0
    while index < len(argv):
        token = argv[index]
        name = token.split("=", 1)[0]
        if name in GLOBAL_OPTIONS:
            hoisted.append(token)
            if "=" not in token and name not in ("--pro", "-v", "--verbose"):
                if index + 1 < len(argv):
                    hoisted.append(argv[index + 1])
                    index += 1
        else:
            rest.append(token)
        index += 1
    return hoisted + rest


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="snapsort",
        description="Local-first screenshot organiser: OCR, smart rename, instant search.",
    )
    parser.add_argument("--version", action="version", version=f"SnapSort {__version__}")
    parser.add_argument("--data-dir", help="override the index location (default: ~/Library/Application Support/SnapSort)")
    parser.add_argument("--watch-dir", help="override the screenshot folder")
    parser.add_argument("--port", type=int, help="override the search UI port")
    parser.add_argument("--engine", choices=["auto", "vision", "rapidocr", "text"], help="override the OCR engine")
    parser.add_argument("--pro", action="store_true", help="run as Pro (unlimited) — no payment is involved")
    parser.add_argument("-v", "--verbose", action="store_true")

    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="watch + serve in the foreground")
    run.add_argument("--open", action="store_true", help="open the search page in a browser")
    run.add_argument("--no-browser", action="store_true", default=True, help=argparse.SUPPRESS)
    run.add_argument("--scan-interval", type=float, default=2.0, help=argparse.SUPPRESS)
    run.set_defaults(func=cmd_run)

    start = sub.add_parser("start", help="install and start the launchd agent")
    start.set_defaults(func=cmd_start)

    stop = sub.add_parser("stop", help="stop the launchd agent")
    stop.set_defaults(func=cmd_stop)

    status = sub.add_parser("status", help="show index/plan/server status")
    status.add_argument("--json", action="store_true")
    status.set_defaults(func=cmd_status)

    open_cmd = sub.add_parser("open", help="open the search page")
    open_cmd.set_defaults(func=cmd_open)

    search = sub.add_parser("search", help="search the index in the terminal")
    search.add_argument("terms", nargs="+")
    search.add_argument("--limit", type=int, default=20)
    search.add_argument("--json", action="store_true")
    search.set_defaults(func=cmd_search)

    undo = sub.add_parser("undo", help="restore original names (default: last one)")
    undo.add_argument("count", nargs="?", default="1", help="how many renames to undo")
    undo.set_defaults(func=cmd_undo)

    reindex = sub.add_parser("reindex", help="process screenshots that are not indexed yet")
    reindex.add_argument("--limit", type=int, default=None)
    reindex.set_defaults(func=cmd_reindex)

    doctor = sub.add_parser("doctor", help="check folder, OCR and permissions")
    doctor.set_defaults(func=cmd_doctor)

    menubar = sub.add_parser("menubar", help="run the menu-bar app (needs rumps)")
    menubar.set_defaults(func=cmd_menubar)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    raw = list(sys.argv[1:] if argv is None else argv)
    args = parser.parse_args(_hoist_global_options(raw))
    return int(args.func(args) or 0)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
