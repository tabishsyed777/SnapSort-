"""Static safety audit of the whole package.

These tests fail the build when someone adds a delete/overwrite path, an
outbound network call, or a non-loopback bind. They are intentionally
conservative: an allow-list entry is required to add one of the forbidden
constructs, and that entry is a code review prompt.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[1] / "snapsort"
SOURCES = sorted(PACKAGE.rglob("*.py"))

#: The only legitimate unlinks, each reviewed:
#:   fileops.py  — completing the link-based no-clobber rename (src already moved)
#:   cli.py      — removing our own PID file at shutdown (never a user file)
ALLOWED_UNLINK = {
    ("fileops.py", "os.unlink"): "completes the no-clobber rename",
    ("cli.py", "cfg.pid_path.unlink"): "removes SnapSort's own PID file",
}
#: Reading our own temp/thumbnail cache may replace (never user files).
CACHE_WRITERS = {"server.py", "index.py"}


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class TestNoDeletes:
    #: Attribute names that delete things when called.
    DESTRUCTIVE = {"unlink", "remove", "rmtree", "rmdir", "truncate", "trash"}

    def _attribute_calls(self):
        """Yield ``(path, lineno, dotted_name)`` for every attribute call in the package."""
        for path in SOURCES:
            tree = ast.parse(read(path), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    func = node.func
                    if isinstance(func, ast.Attribute):
                        dotted = _dotted(func)
                        yield path, node.lineno, dotted

    def test_no_destructive_calls(self):
        offenders = []
        for path, lineno, dotted in self._attribute_calls():
            leaf = dotted.rsplit(".", 1)[-1]
            if leaf not in self.DESTRUCTIVE:
                continue
            allowed = ALLOWED_UNLINK.get((path.name, dotted))
            if allowed is None:
                # Accept the reviewed pairs by leaf too.
                allowed = ALLOWED_UNLINK.get((path.name, _matched_calls(dotted)))
            if allowed is None:
                offenders.append(f"{path.name}:{lineno}: {dotted}")
        assert not offenders, "destructive call(s) found:\n" + "\n".join(offenders)

    def test_allowlist_is_small_and_documented(self):
        assert len(ALLOWED_UNLINK) == 2
        for key, reason in ALLOWED_UNLINK.items():
            assert len(reason) > 10, key

    def test_no_shell_delete_commands(self):
        for path in SOURCES:
            for line in read(path).splitlines():
                stripped = line.strip()
                if stripped.startswith(("#", '"', "'")):
                    continue
                for pattern in (r'"rm"\s', r"'rm'", r'"trash"', r"mv\s+-f"):
                    assert not re.search(pattern, stripped), f"{path.name}: {stripped}"

    def test_only_one_unlink_in_fileops(self):
        source = read(PACKAGE / "fileops.py")
        tree = ast.parse(source, filename="fileops.py")
        unlinks = [
            node.lineno for node in ast.walk(tree)
            if isinstance(node, ast.Call) and _dotted(node.func) == "os.unlink"
        ]
        assert len(unlinks) == 1, unlinks


def _dotted(node: ast.AST) -> str:
    """Render ``os.unlink`` / ``path.unlink`` from an AST expression."""
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Call):
        return _dotted(node.func)
    return "?"


def _matched_calls(dotted: str) -> str:
    return dotted


class TestNoOverwrite:
    def test_no_bare_os_rename(self):
        """os.rename/os.replace silently overwrite; only the no-clobber helper may be used."""
        allowed = {"fileops.py"}  # exclusive rename primitive + helper
        offenders = []
        for path in SOURCES:
            if path.name in allowed:
                continue
            source = read(path)
            for line_no, line in enumerate(source.splitlines(), 1):
                if "os.rename(" in line:
                    offenders.append(f"{path.name}:{line_no}: {line.strip()}")
        assert not offenders, "\n".join(offenders)

    def test_os_replace_only_touches_own_artifacts(self):
        """os.replace is atomic-overwrite; it may only write thumbnails/cache/helper."""
        for path in SOURCES:
            source = read(path)
            for line_no, line in enumerate(source.splitlines(), 1):
                if "os.replace(" not in line or line.strip().startswith("#"):
                    continue
                if path.name in CACHE_WRITERS or path.name == "vision.py":
                    continue
                pytest.fail(f"{path.name}:{line_no} replaces a file: {line.strip()}")

    def test_pipeline_uses_exclusive_rename(self):
        source = read(PACKAGE / "pipeline.py")
        assert "rename_no_clobber" in source
        assert "unique_destination" in source

    def test_every_rename_goes_through_the_primitive(self):
        for path in SOURCES:
            source = read(path)
            if path.name == "fileops.py":
                continue
            assert "os.rename(" not in source


class TestLoopbackOnly:
    def test_server_binds_loopback(self):
        source = read(PACKAGE / "server.py")
        assert '"127.0.0.1", chosen' in source or "('127.0.0.1'" in source
        for forbidden in ('"0.0.0.0"', "'0.0.0.0'", '"::"', "HOST = \"0.0.0.0\""):
            assert forbidden not in source, forbidden

    def test_no_other_bind_calls(self):
        for path in SOURCES:
            source = read(path)
            for line_no, line in enumerate(source.splitlines(), 1):
                if ".bind(" in line and "127.0.0.1" not in line and path.name != "server.py":
                    pytest.fail(f"{path.name}:{line_no}: {line.strip()}")

    def test_html_uses_relative_urls_only(self):
        html = read(PACKAGE / "web" / "index.html")
        # Allow the SVG namespace declaration, which is never fetched.
        cleaned = html.replace("http://www.w3.org/2000/svg", "")
        assert "http://" not in cleaned
        assert "https://" not in cleaned
        assert "fetch(\"/" in html  # relative endpoints

    def test_no_outbound_clients(self):
        banned = (
            "urllib.request.urlopen", "requests.get", "requests.post", "http.client.HTTPSConnection",
            "socket.create_connection", "aiohttp", "httpx.", "urlretrieve",
        )
        for path in SOURCES:
            source = read(path)
            for call in banned:
                assert call not in source, f"{path.name} contains {call!r}"

    def test_http_connections_are_loopback(self):
        for path in SOURCES:
            for line_no, line in enumerate(read(path).splitlines(), 1):
                if "HTTPConnection(" in line and not line.strip().startswith("#"):
                    assert "127.0.0.1" in line, f"{path.name}:{line_no}: {line.strip()}"


class TestNoTelemetry:
    @pytest.mark.parametrize(
        "marker",
        ["posthog", "sentry_sdk", "mixpanel", "segment.io", "google-analytics",
         "amplitude", "bugsnag", "datadog", "opentelemetry", "telemetry.client",
         "analytics.track", "track_event"],
    )
    def test_no_telemetry_sdk(self, marker):
        for path in SOURCES:
            assert marker not in read(path).lower(), f"{path.name} mentions {marker}"

    def test_telemetry_only_appears_in_promises_not_code(self):
        """The word may appear in prose ("no telemetry"); never as an import or call."""
        for path in SOURCES:
            tree = ast.parse(read(path), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    names = [a.name for a in node.names] + [getattr(node, "module", "") or ""]
                    for name in names:
                        assert "telemetry" not in name.lower(), f"{path.name} imports {name}"
                if isinstance(node, ast.Call):
                    assert "telemetry" not in _dotted(node.func).lower(), path

    def test_requirements_are_all_local(self):
        requirements = (PACKAGE.parent / "requirements.txt").read_text()
        for line in requirements.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            assert not any(host in line for host in ("http://", "https://", "-e ", "git+")), line


class TestIndexSafety:
    def test_index_lives_in_app_support(self, monkeypatch):
        from snapsort.config import support_dir

        monkeypatch.delenv("SNAPSORT_DATA_DIR", raising=False)
        monkeypatch.setenv("HOME", "/Users/tabish")
        monkeypatch.delenv("XDG_DATA_HOME", raising=False)
        path = support_dir()
        import sys

        if sys.platform == "darwin":
            assert path == Path("/Users/tabish/Library/Application Support/SnapSort")
        else:
            assert path == Path("/Users/tabish/.local/share/SnapSort")

    def test_only_indexed_files_can_be_served(self):
        source = read(PACKAGE / "server.py")
        assert "self.server.index.get_file(file_id)" in source
        assert "server.index.get_file" in source
        # No route may take a filesystem path from the client.
        assert "self.path.split" not in source
        assert "Path(self.path)" not in source

    def test_undo_only_renames(self):
        source = read(PACKAGE / "pipeline.py")
        undo_section = source[source.index("def _undo_locked"):]
        assert "rename_no_clobber" in undo_section
        assert "unlink" not in undo_section
        assert "remove" not in undo_section


class TestAstSanity:
    def test_package_compiles(self):
        for path in SOURCES:
            ast.parse(read(path), filename=str(path))

    def test_no_todo_markers_left(self):
        for path in SOURCES:
            source = read(path)
            for marker in ("TODO", "FIXME", "XXX", "HACK"):
                assert marker not in source, f"{path.name} still has {marker}"
