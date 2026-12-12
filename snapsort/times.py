"""When was a screenshot taken?

The free plan organises the **50 most recent** screenshots, so "most recent"
has to be defined precisely and identically on every machine:

1. **The filename** — macOS puts the capture time in the name:
   ``Screenshot 2026-12-13 at 00.15.10.png``,
   ``Screen Shot 2026-12-13 at 00.15.10.png``,
   ``CleanShot 2026-12-13 at 00.15.10@2x.png``.
2. **The creation time** — ``st_birthtime`` on macOS, ``statx(STATX_BTIME)`` on
   Linux. This is when the file was created, which for screenshots is the
   capture time.
3. **The modification time** as a last resort.

``ctime`` is deliberately **never** used: on macOS/Linux it is "inode changed",
which moves whenever permissions, links or metadata are touched — quite the
opposite of "recent". Two files copied into a folder in one batch have almost
identical creation times, and the filename timestamp breaks the tie.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import re
import struct
import sys
from datetime import datetime
from functools import lru_cache
from pathlib import Path

#: ``Screenshot 2026-12-13 at 00.15.10.png`` (also ``Screen Shot``/``CleanShot``,
#: optional ``@2x``/``(2)`` decorations, ``.`` or ``:`` or ``-`` between H/M/S).
_FILENAME_TIME_RE = re.compile(
    r"(?P<date>\d{4}-\d{2}-\d{2})"
    r"(?:[ _]at[ _]|[ _T])"
    r"(?P<hour>\d{1,2})[.:\-_](?P<minute>\d{2})[.:\-_](?P<second>\d{2})",
    re.IGNORECASE,
)

#: Our own output names: ``Payment-failed_2026-12-13_0015.png``.
_SNAPSORT_NAME_RE = re.compile(
    r"(?P<date>\d{4}-\d{2}-\d{2})_(?P<hour>\d{2})(?P<minute>\d{2})(?:-(?P<seq>\d+))?$"
)

#: statx bits (see linux/stat.h).
_AT_FDCWD = -2
_STATX_BTIME = 0x00000800
_STATX_BASIC_STATS = 0x000007FF
_STATX_BTIME_OFFSET = 80  # tv_sec at byte 80 of struct statx


def filename_time(name: str) -> datetime | None:
    """Parse the capture time out of a screenshot filename, if present."""
    stem = Path(name).stem
    match = _FILENAME_TIME_RE.search(stem)
    if match is not None:
        try:
            return datetime(
                int(match.group("date")[:4]),
                int(match.group("date")[5:7]),
                int(match.group("date")[8:10]),
                int(match.group("hour")),
                int(match.group("minute")),
                int(match.group("second")),
            )
        except ValueError:
            return None
    # Our own rename format.
    match = _SNAPSORT_NAME_RE.search(stem)
    if match is not None:
        try:
            return datetime(
                int(match.group("date")[:4]),
                int(match.group("date")[5:7]),
                int(match.group("date")[8:10]),
                int(match.group("hour")),
                int(match.group("minute")),
            )
        except ValueError:
            return None
    return None


@lru_cache(maxsize=1)
def _libc():
    try:
        name = ctypes.util.find_library("c") or "libc.so.6"
        return ctypes.CDLL(name, use_errno=True)
    except OSError:  # pragma: no cover
        return None


def _birth_time_statx(path: Path) -> float | None:
    """Birth time through statx(2) on Linux (returns ``None`` if unsupported)."""
    libc = _libc()
    if libc is None or not hasattr(libc, "statx"):
        return None
    try:
        statx = libc.statx
    except AttributeError:  # pragma: no cover
        return None
    statx.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_uint, ctypes.c_void_p]
    statx.restype = ctypes.c_int
    buffer = ctypes.create_string_buffer(256)
    try:
        rc = statx(_AT_FDCWD, os.fsencode(str(path)), 0, _STATX_BTIME, buffer)
    except OSError:  # pragma: no cover
        return None
    if rc != 0:
        return None
    mask = struct.unpack_from("<I", buffer.raw, 0)[0]
    if not mask & _STATX_BTIME:
        return None
    seconds = struct.unpack_from("<q", buffer.raw, _STATX_BTIME_OFFSET)[0]
    return float(seconds) if seconds > 0 else None


def creation_time(path: Path) -> float | None:
    """The file's creation time, or ``None`` when the OS cannot provide it."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    birth = getattr(st, "st_birthtime", None)
    if birth:
        return float(birth)
    if sys.platform.startswith("linux"):
        statx_birth = _birth_time_statx(path)
        if statx_birth is not None:
            return statx_birth
    return None


def capture_time(path: Path) -> float:
    """Timestamp used for ordering and for the date suffix of new names.

    Order: filename timestamp -> creation time -> modification time.
    ``ctime`` is never consulted (see module docstring).
    """
    from_name = filename_time(path.name)
    if from_name is not None:
        return from_name.timestamp()
    created = creation_time(path)
    if created is not None:
        return created
    try:
        return os.stat(path).st_mtime
    except OSError:
        return 0.0


def capture_datetime(path: Path) -> datetime:
    return datetime.fromtimestamp(capture_time(path) or datetime.now().timestamp())


def sort_key(path: Path) -> tuple[float, str]:
    """Stable ordering key: capture time, then name (deterministic ties)."""
    return (capture_time(path), path.name)
