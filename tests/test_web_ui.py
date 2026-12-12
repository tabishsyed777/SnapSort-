"""The search page itself: structure, security headers, and card rendering.

There is no browser in CI, so instead of a screenshot the page's own ``esc()``
and ``card()`` functions are executed with Node against real API output. That
catches the bugs that matter in a single-file UI: unescaped OCR text, broken
mark highlighting, and file links that stop being index-id based.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

HTML = Path(__file__).resolve().parents[1] / "snapsort" / "web" / "index.html"
NODE = shutil.which("node")


@pytest.fixture(scope="module")
def page() -> str:
    return HTML.read_text(encoding="utf-8")


class TestPageStructure:
    def test_has_search_box_and_undo(self, page):
        assert 'type="search"' in page
        assert "Undo last" in page
        assert "leaderb" in page  # the example from the brief

    def test_single_file_no_build_step(self, page):
        assert "<style>" in page and "<script>" in page
        # No module imports or bundler output.
        assert "import " not in page.split("<script>")[1]
        assert "webpack" not in page and "vite" not in page

    def test_no_external_resources(self, page):
        cleaned = page.replace("http://www.w3.org/2000/svg", "")
        assert "http://" not in cleaned
        assert "https://" not in cleaned
        for tracker in ("google-analytics", "gtag(", "posthog", "sentry", "mixpanel"):
            assert tracker not in page

    def test_uses_relative_endpoints(self, page):
        assert 'fetch(`/api/search' in page
        assert '"/api/undo"' in page
        # Never addresses the server by an absolute origin.
        assert "http://127.0.0.1" not in page

    def test_accessibility_basics(self, page):
        assert 'aria-label="Search screenshots"' in page
        assert 'role="status"' in page
        assert 'lang="en"' in page

    def test_dark_mode_supported(self, page):
        assert "prefers-color-scheme: dark" in page


@pytest.mark.skipif(NODE is None, reason="node not installed")
class TestCardRendering:
    """Execute the page's real esc()/card() with Node."""

    SCRIPT = r"""
const fs = require("fs");
const html = fs.readFileSync(process.argv[2], "utf8");
const payload = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
const src = html.slice(html.indexOf("<script>") + 8, html.lastIndexOf("</script>"));

function block(startMarker) {
  const start = src.indexOf(startMarker);
  let i = src.indexOf("{", start), depth = 0, tpl = false, str = null;
  for (; i < src.length; i++) {
    const c = src[i], prev = src[i - 1];
    if (tpl) { if (c === "`" && prev !== "\\") tpl = false; continue; }
    if (str) { if (c === str && prev !== "\\") str = null; continue; }
    if (c === "`") { tpl = true; continue; }
    if (c === '"' || c === "'") { str = c; continue; }
    if (c === "{") depth++;
    else if (c === "}") { depth--; if (depth === 0) return src.slice(start, i + 1); }
  }
  throw new Error("unbalanced " + startMarker);
}
const lines = src.split("\n");
const escStart = lines.findIndex((l) => l.trim().startsWith("const esc ="));
const escSrc = lines.slice(escStart, escStart + 2).join("\n");
const { card } = new Function(escSrc + "\n" + block("function card(item)") +
                             "\nreturn { card };")();

const results = payload.results.map(card);
process.stdout.write(JSON.stringify({
  cards: results,
  xss: card({ id: 9, name: '<img src=x onerror=alert(1)>.png', snippet: "x",
              snippet_html: "a &lt;img src=x&gt; b", rename_status: "renamed" }),
  pro: card({ id: 10, name: "x.png", snippet: "y", snippet_html: "y",
              rename_status: "needs_pro" }),
}));
"""

    def _render(self, tmp_path, results):
        script = tmp_path / "render.js"
        script.write_text(self.SCRIPT, encoding="utf-8")
        payload = tmp_path / "payload.json"
        payload.write_text(json.dumps({"results": results}), encoding="utf-8")
        completed = subprocess.run(
            [NODE, str(script), str(HTML), str(payload)],
            capture_output=True, text=True, timeout=60,
        )
        assert completed.returncode == 0, completed.stderr
        return json.loads(completed.stdout)

    def test_card_uses_index_ids_and_escapes(self, tmp_path):
        out = self._render(tmp_path, [{
            "id": 2,
            "name": "Team-leaderboard-standings_2026-12-13_0016.png",
            "snippet": "plain",
            "snippet_html": "Team <mark>leaderboard</mark> standings",
            "rename_status": "renamed",
        }])
        card = out["cards"][0]
        assert 'href="/file/2"' in card
        assert "/thumb/2" in card
        assert "<mark>leaderboard</mark>" in card
        assert 'loading="lazy"' in card

    def test_malicious_filename_is_escaped(self, tmp_path):
        out = self._render(tmp_path, [])
        assert "&lt;img" in out["xss"]
        assert "<img src=x onerror" not in out["xss"]

    def test_needs_pro_badge(self, tmp_path):
        out = self._render(tmp_path, [])
        assert "kept original · Pro" in out["pro"]

    def test_no_paths_leak_into_markup(self, tmp_path):
        out = self._render(tmp_path, [{
            "id": 3, "name": "a.png", "snippet": "s", "snippet_html": "s",
            "path": "/Users/someone/Secret Project/a.png", "rename_status": "renamed",
        }])
        assert "/Users/" not in out["cards"][0]
