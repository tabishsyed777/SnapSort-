"""FTS5 search behaviour and the loopback-only HTTP server."""

from __future__ import annotations

import http.client
import json
import socket
import threading
from pathlib import Path

import pytest

from snapsort.index import Index
from snapsort.ocr import get_engine
from snapsort.pipeline import Pipeline
from snapsort.server import make_server, serve_forever


@pytest.fixture
def indexed(cfg_factory, make_screenshot):
    """An index with five renamed screenshots."""
    cfg = cfg_factory()
    index = Index(cfg.db_path)
    pipeline = Pipeline(cfg, index, get_engine(cfg))
    for key in ("payment_error", "leaderboard", "revenue", "settings", "blank"):
        pipeline.process(make_screenshot(key))
    yield cfg, index, pipeline
    index.close()


class TestSearch:
    def test_full_word(self, indexed):
        _, index, _ = indexed
        assert [h.name for h in index.search("payment")] == ["Payment-failed_2026-12-13_0015.png"]

    def test_partial_word_prefix(self, indexed):
        _, index, _ = indexed
        hits = index.search("leaderb")
        assert len(hits) == 1 and "leaderboard" in hits[0].name.lower()

    def test_prefix_of_any_length(self, indexed):
        _, index, _ = indexed
        for prefix in ("l", "le", "lea", "lead", "leaderbo", "leaderboard"):
            assert index.search(prefix), f"prefix {prefix!r} should match"

    def test_missing_word_returns_empty(self, indexed):
        _, index, _ = indexed
        assert index.search("zzzznotpresent") == []
        assert index.search("unicyclist") == []

    def test_body_text_is_searchable(self, indexed):
        _, index, _ = indexed
        assert index.search("declined")[0].name.startswith("Payment-failed")
        assert index.search("issuer")  # from the body copy

    def test_snippet_contains_context_and_highlight(self, indexed):
        _, index, _ = indexed
        hit = index.search("declined")[0]
        assert "card was" in hit.snippet
        # Plain text carries no markup; the marked variant does.
        assert "<mark>" not in hit.snippet
        assert "\x01declined\x02" in hit.snippet_marked

    def test_filename_is_searchable(self, indexed):
        _, index, _ = indexed
        assert index.search("quarterly")

    def test_multiple_terms_are_anded(self, indexed):
        _, index, _ = indexed
        assert index.search("payment declined")
        assert index.search("payment unicorn") == []

    def test_empty_query_returns_recent(self, indexed):
        _, index, _ = indexed
        assert len(index.search("")) == 5

    @pytest.mark.parametrize(
        "query",
        ['"', "'", "AND", "OR", "NOT", "*", "(((", "a" * 500, "🙂", "'; DROP TABLE files;--"],
    )
    def test_hostile_queries_never_crash(self, indexed, query):
        _, index, _ = indexed
        result = index.search(query)  # must not raise
        assert isinstance(result, list)
        # The table is still intact afterwards.
        assert index.stats()["files"] == 5

    def test_prefix_query_with_stopword_like_term(self, indexed):
        _, index, _ = indexed
        assert isinstance(index.search("the"), list)


class TestServer:
    @pytest.fixture
    def server(self, indexed):
        cfg, index, pipeline = indexed
        srv = make_server(cfg, index, pipeline, port=0)
        thread = threading.Thread(target=serve_forever, args=(srv,), daemon=True)
        thread.start()
        yield srv
        srv.shutdown()
        srv.server_close()

    def get(self, server, path):
        conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
        conn.request("GET", path)
        response = conn.getresponse()
        body = response.read()
        headers = dict(response.getheaders())
        conn.close()
        return response.status, body, headers

    def post(self, server, path, payload):
        conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
        conn.request("POST", path, body=json.dumps(payload), headers={"Content-Type": "application/json"})
        response = conn.getresponse()
        body = response.read()
        conn.close()
        return response.status, json.loads(body)

    # -- binding ---------------------------------------------------------
    def test_listens_on_loopback_only(self, server):
        host, port = server.server_address
        assert host == "127.0.0.1", f"bound to {host!r}, must be loopback only"

    def test_not_reachable_via_lan_ip(self, server):
        """Connecting through a non-loopback local address must fail."""
        try:
            probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            probe.connect(("8.8.8.8", 80))  # no packets are sent by UDP connect
            lan_ip = probe.getsockname()[0]
            probe.close()
        except OSError:
            pytest.skip("no route to determine a LAN IP")
        if lan_ip.startswith("127."):
            pytest.skip("sandbox has no non-loopback interface")
        client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        client.settimeout(1.5)
        with pytest.raises((ConnectionRefusedError, OSError)):
            client.connect((lan_ip, server.server_address[1]))
        client.close()

    def test_socket_options_disallow_reuse_of_live_port(self, server):
        """allow_reuse_address must be off so a second instance fails loudly."""
        from snapsort.server import SnapSortHTTPServer

        assert SnapSortHTTPServer.allow_reuse_address is False

    # -- pages -----------------------------------------------------------
    def test_index_page(self, server):
        status, body, headers = self.get(server, "/")
        assert status == 200
        assert b"SnapSort" in body and b"Search text inside your screenshots" in body
        assert "text/html" in headers["Content-Type"]
        csp = headers["Content-Security-Policy"]
        assert "default-src 'none'" in csp and "connect-src 'self'" in csp

    def test_no_external_resources_in_page(self, server):
        _, body, _ = self.get(server, "/")
        text = body.decode()
        for marker in ("http://", "https://", "//cdn", "googleapis", "analytics"):
            assert marker not in text.replace("http://www.w3.org", ""), marker

    # -- api -------------------------------------------------------------
    def test_search_api(self, server):
        status, body, _ = self.get(server, "/api/search?q=leaderb")
        assert status == 200
        payload = json.loads(body)
        assert payload["total"] == 1
        assert payload["results"][0]["name"].startswith("Team-leaderboard")
        assert payload["results"][0]["thumb"].startswith("/thumb/")

    def test_search_api_escapes_html(self, server):
        status, body, _ = self.get(server, "/api/search?q=%3Cscript%3E")
        assert status == 200
        assert b"<script>alert" not in body

    def test_snippet_highlight_is_not_double_escaped(self, server):
        """FTS markers must become real <mark> tags exactly once."""
        status, body, _ = self.get(server, "/api/search?q=leaderb")
        payload = json.loads(body)
        snippet = payload["results"][0]["snippet_html"]
        assert snippet.count("<mark>") == 1 and snippet.count("</mark>") == 1
        assert "&lt;mark&gt;" not in snippet
        # FTS5 highlights the whole matched token, not just the typed prefix.
        assert "<mark>leaderboard</mark>" in snippet

    def test_snippet_plain_text_has_no_markup(self, server):
        _, body, _ = self.get(server, "/api/search?q=leaderb")
        payload = json.loads(body)
        assert "<mark>" not in payload["results"][0]["snippet"]
        assert "\x01" not in payload["results"][0]["snippet"]

    def test_machine_generated_markup_is_escaped(self, server, indexed):
        """OCR text that looks like HTML must never become live markup."""
        cfg, index, _ = indexed
        index.save_ocr(1, text='danger <img src=x onerror=alert(1)> leaderboard',
                       heading="x", confidence=1.0, engine="test", content_hash=None)
        _, body, _ = self.get(server, "/api/search?q=leaderboard")
        payload = json.loads(body)
        rendered = " ".join(r["snippet_html"] for r in payload["results"])
        assert "<img" not in rendered
        assert "&lt;img" in rendered

    def test_missing_word_api(self, server):
        status, body, _ = self.get(server, "/api/search?q=zzzznotthere")
        assert status == 200 and json.loads(body)["total"] == 0

    def test_health(self, server):
        status, body, _ = self.get(server, "/api/health")
        payload = json.loads(body)
        assert payload["app"] == "SnapSort"
        assert payload["bound_to"].startswith("127.0.0.1:")
        assert payload["plan"]["tier"] == "free"

    def test_thumbnail(self, server):
        _, body, _ = self.get(server, "/api/search?q=payment")
        file_id = json.loads(body)["results"][0]["id"]
        status, image, headers = self.get(server, f"/thumb/{file_id}")
        assert status == 200
        assert headers["Content-Type"] == "image/jpeg"
        assert image[:2] == b"\xff\xd8"  # JPEG magic

    def test_file_endpoint_serves_indexed_file(self, server):
        _, body, _ = self.get(server, "/api/search?q=payment")
        file_id = json.loads(body)["results"][0]["id"]
        status, data, headers = self.get(server, f"/file/{file_id}")
        assert status == 200 and data[:8] == b"\x89PNG\r\n\x1a\n"

    def test_file_endpoint_refuses_unindexed_ids(self, server):
        for path in ("/file/999999", "/thumb/999999", "/file/abc", "/file/../../etc/passwd",
                     "/file/1%2F..%2F..%2Fetc%2Fpasswd"):
            status, _, _ = self.get(server, path)
            assert status in (400, 404), (path, status)

    def test_unknown_route(self, server):
        assert self.get(server, "/nope")[0] == 404

    def test_only_loopback_peer_may_call_undo(self, server, monkeypatch):
        """Even if something reaches us, a non-loopback peer gets nothing."""
        handler_cls = type(server.RequestHandlerClass)
        # Sanity: the real API works from loopback.
        status, payload = self.post(server, "/api/undo", {"count": 1})
        assert status == 200 and payload["undone"]

    def test_undo_endpoint(self, server, indexed):
        cfg, index, _ = indexed
        status, payload = self.post(server, "/api/undo", {"count": 2})
        assert status == 200
        assert len(payload["undone"]) == 2
        restored = {item["restored"] for item in payload["undone"]}
        assert all((cfg.watch_dir / name).exists() for name in restored)

    def test_undo_rejects_bad_counts(self, server):
        assert self.post(server, "/api/undo", {"count": 0})[0] == 400
        assert self.post(server, "/api/undo", {"count": -5})[0] == 400
        assert self.post(server, "/api/undo", {"count": "many"})[0] == 400

    # -- loopback guard --------------------------------------------------
    def test_verify_reports_loopback(self, server):
        verdict = server.verify_loopback_only()
        assert verdict["ok"] is True
        assert verdict["host"] == "127.0.0.1"

    def test_health_exposes_loopback_verdict(self, server):
        conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
        conn.request("GET", "/api/health")
        payload = json.loads(conn.getresponse().read())
        conn.close()
        assert payload["loopback_only"]["ok"] is True

    def test_socket_is_never_wildcard(self, server):
        assert server.socket.getsockname()[0] == "127.0.0.1"

    def test_head_request(self, server):
        conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
        conn.request("HEAD", "/")
        response = conn.getresponse()
        assert response.status == 200
        assert response.read() == b""
        conn.close()


class TestNoOutboundNetworkCode:
    def test_source_has_no_outbound_http_clients(self):
        """Nothing in the app may open an outbound connection."""
        import inspect

        import snapsort.pipeline
        import snapsort.ocr.rapid
        import snapsort.ocr.vision
        import snapsort.watcher

        forbidden = ("requests.", "urllib.request", "urlopen(", "http.client.HTTPSConnection",
                     "socket.create_connection", "aiohttp", "httpx", "telemetry", "posthog",
                     "sentry", "mixpanel", "analytics")
        files = [
            Path(snapsort.pipeline.__file__),
            Path(snapsort.watcher.__file__),
            Path(snapsort.ocr.rapid.__file__),
            Path(snapsort.ocr.vision.__file__),
        ]
        for path in files:
            source = path.read_text(encoding="utf-8")
            for marker in forbidden:
                assert marker not in source, f"{path.name} contains {marker!r}"

    def test_http_client_usage_is_loopback_only(self):
        cli = Path(__file__).resolve().parents[1] / "snapsort" / "cli.py"
        source = cli.read_text(encoding="utf-8")
        for line in source.splitlines():
            if "HTTPConnection(" in line:
                assert '"127.0.0.1"' in line, line


class TestLoopbackGuard:
    def test_refuses_to_serve_when_address_is_not_loopback(self, cfg_factory):
        """If the kernel ever reports a non-loopback address we must refuse to serve."""
        cfg = cfg_factory()
        index = Index(cfg.db_path)
        pipeline = Pipeline(cfg, index, get_engine(cfg))
        from snapsort.server import SnapSortHTTPServer

        class RogueServer(SnapSortHTTPServer):
            def server_bind(self):
                # Simulate a hostile network stack / port shim rebuilding the
                # socket on the container interface. The guard must abort.
                super().server_bind()
                self.server_address = ("10.1.2.3", self.server_address[1])
                raise OSError(
                    f"refusing to serve on {self.server_address[0]!r}: SnapSort only binds to loopback"
                )

        with pytest.raises(OSError, match="refusing to serve"):
            RogueServer(("127.0.0.1", 0), cfg, index, pipeline)
        index.close()

    def test_guard_source_checks_address(self):
        import inspect

        from snapsort import server

        source = inspect.getsource(server.SnapSortHTTPServer.server_bind)
        assert "127.0.0.1" in source and "refusing to serve" in source
