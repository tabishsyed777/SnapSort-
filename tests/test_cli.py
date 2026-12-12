"""CLI surface: status, search, undo, doctor, reindex and argument handling."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from snapsort.cli import main
from snapsort.index import Index
from snapsort.ocr import get_engine
from snapsort.pipeline import Pipeline


@pytest.fixture
def prepared(cfg_factory, make_screenshot, monkeypatch):
    """Three indexed screenshots plus the CLI arguments that point at them."""
    cfg = cfg_factory()
    index = Index(cfg.db_path)
    pipeline = Pipeline(cfg, index, get_engine(cfg))
    for key in ("payment_error", "leaderboard", "revenue"):
        pipeline.process(make_screenshot(key))
    index.close()
    args = ["--data-dir", str(cfg.data_dir), "--watch-dir", str(cfg.watch_dir)]
    return cfg, args


class TestStatus:
    def test_status_text(self, prepared, capsys):
        cfg, args = prepared
        assert main(args + ["status"]) == 0
        out = capsys.readouterr().out
        assert "SnapSort" in out and "free (3/50" in out and "indexed     3" in out

    def test_status_json(self, prepared, capsys):
        cfg, args = prepared
        assert main(args + ["status", "--json"]) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["indexed"] == 3
        assert payload["plan"] == "free"
        assert payload["undoable"] == 3
        assert payload["server"] is None  # nothing is running in tests


class TestSearch:
    def test_search_prints_hits(self, prepared, capsys):
        cfg, args = prepared
        assert main(args + ["search", "leaderb"]) == 0
        out = capsys.readouterr().out
        assert "Team-leaderboard-standings" in out

    def test_search_no_hits(self, prepared, capsys):
        cfg, args = prepared
        assert main(args + ["search", "zzzz"]) == 0
        assert "No matches" in capsys.readouterr().out

    def test_search_json(self, prepared, capsys):
        cfg, args = prepared
        assert main(args + ["search", "payment", "--json"]) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload[0]["name"].startswith("Payment-failed")


class TestUndo:
    def test_undo_last(self, prepared, capsys):
        cfg, args = prepared
        assert main(args + ["undo"]) == 0
        assert "restored" in capsys.readouterr().out
        index = Index(cfg.db_path)
        assert index.undoable_count() == 2
        index.close()

    def test_undo_n(self, prepared, capsys):
        cfg, args = prepared
        assert main(args + ["undo", "3"]) == 0
        assert capsys.readouterr().out.count("restored") == 3

    def test_undo_bad_count(self, prepared, capsys):
        cfg, args = prepared
        assert main(args + ["undo", "zero"]) == 2
        assert "whole number" in capsys.readouterr().err

    def test_undo_zero_rejected(self, prepared, capsys):
        cfg, args = prepared
        assert main(args + ["undo", "0"]) == 2

    def test_undo_nothing(self, cfg_factory, capsys):
        cfg = cfg_factory()
        args = ["--data-dir", str(cfg.data_dir), "--watch-dir", str(cfg.watch_dir)]
        assert main(args + ["undo"]) == 0
        assert "Nothing to undo" in capsys.readouterr().out


class TestDoctor:
    def test_doctor_reports(self, cfg_factory, capsys):
        cfg = cfg_factory()
        code = main(["--data-dir", str(cfg.data_dir), "--watch-dir", str(cfg.watch_dir),
                     "--engine", "text", "doctor"])
        out = capsys.readouterr().out
        assert "watch folder" in out and "sqlite fts5" in out
        assert code in (0, 1)

    def test_doctor_flags_missing_folder(self, cfg_factory, tmp_path, capsys):
        cfg = cfg_factory()
        missing = tmp_path / "does-not-exist"
        code = main(["--data-dir", str(cfg.data_dir), "--watch-dir", str(missing), "doctor"])
        out = capsys.readouterr().out
        assert "folder readable   : FAIL" in out
        assert code == 1


class TestParser:
    def test_version(self, capsys):
        with pytest.raises(SystemExit) as exc:
            main(["--version"])
        assert exc.value.code == 0
        assert "SnapSort" in capsys.readouterr().out

    def test_requires_command(self, capsys):
        with pytest.raises(SystemExit) as exc:
            main([])
        assert exc.value.code == 2

    def test_bad_engine_rejected(self):
        with pytest.raises(SystemExit) as exc:
            main(["--engine", "magic", "status"])
        assert exc.value.code == 2

    def test_module_entrypoint(self):
        completed = subprocess.run(
            [sys.executable, "-m", "snapsort", "--version"],
            capture_output=True, text=True, timeout=30,
        )
        assert completed.returncode == 0
        assert "SnapSort" in completed.stdout


class TestReindex:
    def test_reindex_processes_backlog(self, cfg_factory, make_screenshot, capsys):
        cfg = cfg_factory()
        make_screenshot("payment_error")
        make_screenshot("leaderboard")
        code = main(["--data-dir", str(cfg.data_dir), "--watch-dir", str(cfg.watch_dir),
                     "--engine", "text", "reindex"])
        out = capsys.readouterr().out
        assert code == 0
        assert "2 renamed" in out
        index = Index(cfg.db_path)
        assert index.stats()["renamed"] == 2
        index.close()

    def test_reindex_is_idempotent(self, cfg_factory, make_screenshot, capsys):
        cfg = cfg_factory()
        make_screenshot("payment_error")
        base = ["--data-dir", str(cfg.data_dir), "--watch-dir", str(cfg.watch_dir), "--engine", "text", "reindex"]
        main(base)
        capsys.readouterr()
        assert main(base) == 0
        assert "0 renamed" in capsys.readouterr().out
