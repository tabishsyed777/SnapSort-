"""Wiring: one place that builds and owns the long-running SnapSort services.

Both the CLI (``snapsort run``) and the menu-bar app use :class:`SnapSortApp`, so
there is a single code path that decides which OCR engine to use, where the
watch folder is, and how the watcher and the web server are started/stopped.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path

from .config import Config, load_config
from .index import Index
from .ocr import NullEngine, OcrEngine, get_engine
from .pipeline import Pipeline
from .server import SnapSortHTTPServer, make_server, serve_forever
from .watcher import FolderWatcher

log = logging.getLogger(__name__)


class SnapSortApp:
    """Owns the index, pipeline, watcher and web server for one process."""

    def __init__(
        self,
        cfg: Config | None = None,
        *,
        engine: OcrEngine | None = None,
        scan_interval: float = 2.0,
        start_watcher: bool = True,
    ) -> None:
        self.cfg = cfg or load_config()
        self.cfg.data_dir.mkdir(parents=True, exist_ok=True)
        self.index = Index(self.cfg.db_path)
        self.engine = engine or get_engine(self.cfg)
        self.lock = threading.Lock()
        self.pipeline = Pipeline(self.cfg, self.index, self.engine, lock=self.lock)
        self.watcher: FolderWatcher | None = None
        if start_watcher:
            watch_dir = Path(self.cfg.watch_dir) if self.cfg.watch_dir else Path.home() / "Desktop"
            self.watcher = FolderWatcher(
                self.cfg, self.index, self.pipeline, scan_interval=scan_interval
            )
            self.watcher.watch_dir = watch_dir
        self.server: SnapSortHTTPServer | None = None

    # -- properties ------------------------------------------------------
    @property
    def engine_name(self) -> str:
        return getattr(self.engine, "name", "unknown")

    @property
    def url(self) -> str:
        port = self.server.server_address[1] if self.server else self.cfg.port
        return f"http://127.0.0.1:{port}/"

    # -- lifecycle -------------------------------------------------------
    def start_services(self, *, port: int | None = None, undo_limit_scan: int = 200) -> str:
        """Start watcher + server; returns the URL. Idempotent-safe (raises if already started)."""
        if self.server is not None:
            return self.url
        if isinstance(self.engine, NullEngine):
            log.warning("No OCR engine available — files will be indexed but not renamed.")
        if self.watcher is not None:
            self.watcher.start()
        self.server = make_server(
            self.cfg, self.index, self.pipeline, port=port, watcher=self.watcher, lock=self.lock
        )
        thread = threading.Thread(
            target=serve_forever, args=(self.server,), name="snapsort-http", daemon=True
        )
        thread.start()
        return self.url

    def stop_services(self) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
        if self.watcher is not None:
            self.watcher.stop()

    def close(self) -> None:
        self.stop_services()
        self.index.close()
