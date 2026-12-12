"""Locate the macOS screenshot folder via ``defaults read``.

``defaults read com.apple.screencapture location`` prints something like::

    /Users/tabish/Documents/Screenshots

or, when the user pointed screenshots at iCloud Drive::

    /Users/tabish/Library/Mobile Documents/com~apple~CloudDocs/Screenshots

If the key is missing (the default setup) macOS saves to ``~/Desktop`` and the
command fails with "The domain/default pair ... does not exist". We then fall
back to ``~/Desktop``. Nothing here touches the network.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from .config import expand


def _defaults_read_location() -> str | None:
    """Return the raw value of ``com.apple.screencapture location`` if set."""
    try:
        completed = subprocess.run(
            ["defaults", "read", "com.apple.screencapture", "location"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            env={"PATH": "/usr/bin:/bin", "HOME": os.environ.get("HOME", "")},
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    value = completed.stdout.strip().strip('"')
    return value or None


def detect_screenshot_dir(home: Path | None = None) -> Path:
    """Detect the folder macOS saves screenshots into.

    Resolution order:
      1. ``defaults read com.apple.screencapture location`` (if it points to an
         existing directory).
      2. ``~/Desktop`` as macOS's documented default.
    The result is *reported* even if it does not exist yet, so the app can tell
    the user where it will look. ``resolve_watch_dir`` handles creation checks.
    """
    home = home or Path.home()
    desktop = home / "Desktop"
    if sys.platform != "darwin":
        # Development/CI outside macOS: Desktop is the sane stand-in.
        return desktop

    raw = _defaults_read_location()
    if raw:
        candidate = expand(raw)
        if candidate.is_dir():
            return candidate
        # The key can point at a folder that was deleted; prefer Desktop.
    return desktop


def resolve_watch_dir(path: Path, create: bool = False) -> Path:
    """Validate a watch folder, optionally creating it.

    Raises:
        NotADirectoryError: when the path exists but is not a directory.
        FileNotFoundError: when it does not exist and ``create`` is False.
    """
    resolved = expand(path)
    if resolved.exists():
        if not resolved.is_dir():
            raise NotADirectoryError(f"Not a directory: {resolved}")
        return resolved
    if create:
        resolved.mkdir(parents=True, exist_ok=True)
        return resolved
    raise FileNotFoundError(f"Screenshot folder does not exist: {resolved}")
