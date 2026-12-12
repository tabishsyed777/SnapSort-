"""Loopback-only search UI and JSON API.

Security model (see docs/SAFETY.md):

* :class:`ThreadingHTTPServer` bound to ``127.0.0.1`` only — never ``0.0.0.0``,
  never ``::``. ``allow_reuse_address`` is disabled for a clean "port in use"
  error and every request re-checks the peer is a loopback address.
* The server can only serve a file whose ``files.id`` is in the index; there is
  no path passed in a URL, so traversal is impossible by construction.
* Thumbnails are generated in memory (Pillow) and cached under the app-support
  directory keyed by file id + mtime. No writes anywhere else.
* ``/api/undo`` is the only mutating endpoint and it can only *rename* (restore
  an original name), never delete.
* No outbound sockets are ever opened: the page uses relative URLs, has no
  external scripts/fonts/analytics and a strict Content-Security-Policy.
"""

from __future__ import annotations

import io
import json
import logging
import math
import mimetypes
import os
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlparse

from . import __version__, fileops
from .config import Config
from .index import Index, parse_undo_count

if TYPE_CHECKING:  # pragma: no cover
    from .pipeline import Pipeline

log = logging.getLogger(__name__)

WEB_DIR = Path(__file__).resolve().parent / "web"
LOOPBACK_NAMES = {
    "127.0.0.1", "localhost", "::1", "[::1]", "::ffff:127.0.0.1",
}
MAX_QUERY_LEN = 200
THUMB_MAX = (480, 360)
FULL_MAX_BYTES = 40 * 1024 * 1024

CSP = (
    "default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; "
    "script-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; "
    "form-action 'none'; frame-ancestors 'none'"
)


class SnapSortHTTPServer(ThreadingHTTPServer):
    """HTTP server carrying shared app state (bound to 127.0.0.1 by the caller).

    ``allow_reuse_address`` is switched off (``ThreadingHTTPServer`` enables it by
    default). With SO_REUSEADDR on Linux a *second* SnapSort could bind the same
    port silently and split traffic between two indexes; refusing the bind is
    the behaviour we want instead.
    """

    daemon_threads = True
    allow_reuse_address = False

    #: Hard requirement: the listening socket must be loopback and nothing else.
    REQUIRED_HOST = "127.0.0.1"

    def server_bind(self) -> None:
        """Bind, then *prove* the kernel gave us the address we asked for.

        ``socketserver.TCPServer.server_bind`` stores whatever ``getsockname()``
        reports. On hosts where that disagrees with the requested address (some
        container network stacks, and VPN/proxy shims), blindly trusting it could
        leave the UI listening on an interface we never intended. We refuse to
        start instead of silently exposing the index to the LAN.
        """
        super().server_bind()
        host = self.server_address[0]
        if host not in {"127.0.0.1", "::1"}:
            self.server_close()
            raise OSError(
                f"refusing to serve on {host!r}: SnapSort only binds to loopback"
            )

    def verify_loopback_only(self) -> dict[str, object]:
        """Runtime assertion used by the app, the doctor and the QA harness.

        Returns ``{"ok": bool, "host": ..., "reason": ...}``. ``ok`` is False when
        the listening socket is not on 127.0.0.1, which the caller should treat as
        fatal for the web UI.
        """
        host = self.server_address[0]
        if host != "127.0.0.1":
            return {"ok": False, "host": host, "reason": "socket is not bound to 127.0.0.1"}
        return {"ok": True, "host": host, "reason": "loopback only"}

    def __init__(
        self,
        address: tuple[str, int],
        cfg: Config,
        index: Index,
        pipeline: "Pipeline",
        *,
        watcher=None,
        lock: threading.Lock | None = None,
    ) -> None:
        self.cfg = cfg
        self.index = index
        self.pipeline = pipeline
        self.watcher = watcher
        self.app_lock = lock or threading.Lock()
        self.thumb_cache = cfg.data_dir / "thumbcache"
        self.thumb_cache.mkdir(parents=True, exist_ok=True)
        self.started_at = Path("/proc/self/stat").exists()
        super().__init__(address, SnapSortRequestHandler)


class SnapSortRequestHandler(BaseHTTPRequestHandler):
    server: SnapSortHTTPServer
    server_version = f"SnapSort/{__version__}"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    # -- logging: never log query text at info level (privacy) -----------
    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        log.debug("127.0.0.1 %s", fmt % args)

    # -- helpers ---------------------------------------------------------
    def _is_loopback_peer(self) -> bool:
        peer = (self.client_address or ("",))[0]
        return peer in {"127.0.0.1", "::1", "::ffff:127.0.0.1"}

    def _send(
        self,
        status: int,
        body: bytes,
        content_type: str,
        *,
        extra_headers: dict[str, str] | None = None,
        cache: bool = False,
    ) -> None:
        if not self._is_loopback_peer():  # pragma: no cover - defence in depth
            self.close_connection = True
            return
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header(
            "Cache-Control", "private, max-age=300" if cache else "no-store"
        )
        self.send_header("X-SnapSort-Local", "1")
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, payload: dict[str, Any]) -> None:
        self._send(
            status,
            json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    def _error(self, status: int, message: str) -> None:
        self._json(status, {"error": message, "status": status})

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_GET(self) -> None:  # noqa: N802
        if not self._is_loopback_peer():  # pragma: no cover
            return
        parsed = urlparse(self.path)
        route = parsed.path
        try:
            if route in ("/", "/index.html"):
                return self._serve_index()
            if route == "/api/search":
                return self._api_search(parse_qs(parsed.query))
            if route == "/api/health":
                return self._api_health()
            if route.startswith("/thumb/"):
                return self._serve_thumb(route[len("/thumb/"):])
            if route.startswith("/file/"):
                return self._serve_file(route[len("/file/"):])
            if route == "/favicon.ico":
                return self._serve_favicon()
            return self._error(HTTPStatus.NOT_FOUND, "not found")
        except BrokenPipeError:  # pragma: no cover - browser closed the tab
            pass
        except Exception:  # pragma: no cover - never leak a traceback to the client
            log.exception("request failed: %s", route)
            try:
                self._error(HTTPStatus.INTERNAL_SERVER_ERROR, "internal error")
            except OSError:
                pass

    def do_POST(self) -> None:  # noqa: N802
        if not self._is_loopback_peer():  # pragma: no cover
            return
        route = urlparse(self.path).path
        try:
            if route == "/api/undo":
                return self._api_undo()
            return self._error(HTTPStatus.NOT_FOUND, "not found")
        except Exception:  # pragma: no cover
            log.exception("POST failed: %s", route)
            try:
                self._error(HTTPStatus.INTERNAL_SERVER_ERROR, "internal error")
            except OSError:
                pass

    # -- routes ----------------------------------------------------------
    def _serve_index(self) -> None:
        html = (WEB_DIR / "index.html").read_bytes()
        self._send(HTTPStatus.OK, html, "text/html; charset=utf-8")

    def _serve_favicon(self) -> None:
        svg = (
            b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
            b'<rect width="32" height="32" rx="8" fill="#3b6ef5"/>'
            b'<path d="M9 21l5-6 3 3 3-4 3 7z" fill="#fff"/>'
            b'<circle cx="12" cy="11" r="2" fill="#fff"/></svg>'
        )
        self._send(HTTPStatus.OK, svg, "image/svg+xml")

    def _plan_payload(self) -> dict[str, Any]:
        organised = self.server.index.count_planned()
        undoable = self.server.index.undoable_count()
        cfg = self.server.cfg
        return {
            "tier": "pro" if cfg.pro else "free",
            "limit": cfg.free_limit,
            "organised": organised,
            "undoable": undoable,
            "watch_dir": str(cfg.watch_dir or ""),
        }

    def _api_search(self, params: dict[str, list[str]]) -> None:
        query = (params.get("q") or [""])[0][:MAX_QUERY_LEN]
        try:
            limit = min(500, max(1, int((params.get("limit") or ["200"])[0])))
        except ValueError:
            limit = 200
        hits = self.server.index.search(query, limit=limit)
        results = []
        for hit in hits:
            results.append(
                {
                    "id": hit.id,
                    "name": hit.name,
                    "path": hit.path,
                    "snippet": hit.snippet,
                    "snippet_html": _highlight_snippet(
                        hit.snippet_marked or hit.snippet, query
                    ),
                    "rename_status": hit.rename_status,
                    "thumb": f"/thumb/{hit.id}",
                    "file": f"/file/{hit.id}",
                    "score": round(hit.score, 4),
                }
            )
        self._json(
            HTTPStatus.OK,
            {
                "query": query,
                "total": len(results),
                "results": results,
                "plan": self._plan_payload(),
                "server": _server_label(self.server),
            },
        )

    def _api_health(self) -> None:
        watcher_health = {}
        if self.server.watcher is not None:
            try:
                watcher_health = self.server.watcher.health()
            except Exception:  # pragma: no cover
                watcher_health = {}
        self._json(
            HTTPStatus.OK,
            {
                "app": "SnapSort",
                "version": __version__,
                "bound_to": f"{self.server.server_address[0]}:{self.server.server_address[1]}",
                "loopback_only": self.server.verify_loopback_only(),
                "stats": self.server.index.stats(),
                "plan": self._plan_payload(),
                "watcher": watcher_health,
                "engines": {
                    "ocr": getattr(self.server.pipeline.engine, "name", "unknown"),
                },
            },
        )

    def _serve_thumb(self, raw: str) -> None:
        file_id = _int_or_none(raw)
        if file_id is None:
            return self._error(HTTPStatus.BAD_REQUEST, "bad id")
        record = self.server.index.get_file(file_id)
        if record is None:
            return self._error(HTTPStatus.NOT_FOUND, "not indexed")
        path = Path(record.path)
        if not _serveable(path):
            return self._error(HTTPStatus.NOT_FOUND, "file unavailable")
        try:
            data = self._thumbnail(path, file_id, record.mtime)
        except Exception:
            log.debug("thumbnail failed for %s", path, exc_info=True)
            return self._error(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "no thumbnail")
        self._send(HTTPStatus.OK, data, "image/jpeg", cache=True)

    def _thumbnail(self, path: Path, file_id: int, mtime: float) -> bytes:
        cache_file = self.server.thumb_cache / f"{file_id}-{int(mtime)}.jpg"
        if cache_file.is_file():
            try:
                return cache_file.read_bytes()
            except OSError:  # pragma: no cover
                pass
        try:
            from PIL import Image, ImageOps
        except Exception:  # pragma: no cover - Pillow is a hard dependency
            raise
        with Image.open(path) as img:
            img = ImageOps.exif_transpose(img)
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            img.thumbnail(THUMB_MAX, Image.Resampling.LANCZOS)
            buffer = io.BytesIO()
            img.save(buffer, format="JPEG", quality=72, optimize=True)
            data = buffer.getvalue()
        tmp = cache_file.with_suffix(".tmp")
        try:
            tmp.write_bytes(data)
            os.replace(tmp, cache_file)
        except OSError:  # pragma: no cover - cache is best effort
            pass
        return data

    def _serve_file(self, raw: str) -> None:
        file_id = _int_or_none(raw)
        if file_id is None:
            return self._error(HTTPStatus.BAD_REQUEST, "bad id")
        record = self.server.index.get_file(file_id)
        if record is None:
            return self._error(HTTPStatus.NOT_FOUND, "not indexed")
        path = Path(record.path)
        if not _serveable(path):
            return self._error(HTTPStatus.NOT_FOUND, "file unavailable")
        try:
            size = path.stat().st_size
        except OSError:
            return self._error(HTTPStatus.NOT_FOUND, "file unavailable")
        if size > FULL_MAX_BYTES:
            # Redirect huge files to nothing; the thumbnail still works.
            return self._error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "file too large to preview")
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        try:
            data = fileops.read_regular_file(path)
        except (fileops.FileMissing, OSError):
            return self._error(HTTPStatus.NOT_FOUND, "file unavailable")
        self._send(
            HTTPStatus.OK,
            data,
            ctype,
            extra_headers={
                "Content-Disposition": f"inline; filename*=UTF-8''{_urlquote(path.name)}",
                "X-SnapSort-Path": path.name,
            },
            cache=True,
        )

    def _api_undo(self) -> None:
        length = _int_or_none(self.headers.get("Content-Length") or "0") or 0
        if length > 4096:
            return self._error(HTTPStatus.BAD_REQUEST, "body too large")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
            if not isinstance(payload, dict):
                raise ValueError
            count = parse_undo_count(payload.get("count", 1))
        except (ValueError, UnicodeDecodeError):
            return self._error(HTTPStatus.BAD_REQUEST, "invalid undo request")

        from .pipeline import undo_last

        outcome = undo_last(self.server.index, count, lock=self.server.app_lock)
        self._json(
            HTTPStatus.OK,
            {
                "requested": outcome.requested,
                "undone": [{"renamed": a, "restored": b} for a, b in outcome.undone],
                "skipped": [{"path": p, "reason": r} for p, r in outcome.skipped],
            },
        )


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _int_or_none(value: str) -> int | None:
    value = (value or "").strip().split("?")[0].strip("/")
    if not value.isdigit():
        return None
    return int(value)


def _serveable(path: Path) -> bool:
    """Only regular, non-symlinked, existing files."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    import stat as stat_module

    return stat_module.S_ISREG(st.st_mode)


def _server_label(server: SnapSortHTTPServer) -> str:
    host, port = server.server_address[0], server.server_address[1]
    return f"127.0.0.1:{port}"


def _urlquote(text: str) -> str:
    from urllib.parse import quote

    return quote(text, safe="")


def _highlight_snippet(snippet: str, query: str = "") -> str:
    """Render an FTS5 snippet as safe HTML with ``<mark>`` around matches.

    FTS5's ``snippet()`` wraps matches in ``\x01`` / ``\x02`` (private markers set
    in ``Index.search``). We HTML-escape the text *first* and only then replace
    the markers, so the escaping can never break the markup and the markup can
    never smuggle through a tag from the OCR text. If a caller passes a snippet
    without markers we fall back to highlighting the query terms.
    """
    import html
    import re

    escaped = html.escape(snippet or "", quote=True)
    if "\x01" in escaped and "\x02" in escaped:
        return re.sub(r"\x01(.*?)\x02", r"<mark>\1</mark>", escaped, flags=re.DOTALL)
    terms = [t for t in re.split(r"[^\w]+", query or "") if len(t) >= 2]
    if not terms:
        return escaped
    pattern = re.compile("(" + "|".join(re.escape(t) for t in terms) + ")", re.IGNORECASE)
    parts = re.split(r"(&[a-z#0-9]+;)", escaped)
    out = []
    for part in parts:
        out.append(part if part.startswith("&") and part.endswith(";")
                   else pattern.sub(r"<mark>\1</mark>", part))
    return "".join(out)


def make_server(
    cfg: Config,
    index: Index,
    pipeline: "Pipeline",
    *,
    port: int | None = None,
    watcher=None,
    lock: threading.Lock | None = None,
) -> SnapSortHTTPServer:
    """Create (but do not start) the server on 127.0.0.1."""
    chosen = cfg.port if port is None else port
    try:
        return SnapSortHTTPServer(
            ("127.0.0.1", chosen), cfg, index, pipeline, watcher=watcher, lock=lock
        )
    except OSError as exc:
        raise OSError(
            f"Could not bind 127.0.0.1:{chosen} ({exc}). "
            "Another instance may be running; pick another port with --port."
        ) from exc


def serve_forever(server: SnapSortHTTPServer) -> None:
    verdict = server.verify_loopback_only()
    if not verdict["ok"]:  # pragma: no cover - defence in depth
        log.error("refusing to serve the search UI: %s", verdict["reason"])
        server.shutdown()
        return
    log.info("search UI on http://127.0.0.1:%s (loopback only)", server.server_address[1])
    server.serve_forever(poll_interval=0.2)
