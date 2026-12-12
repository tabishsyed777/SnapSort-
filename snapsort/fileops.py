"""Filesystem primitives for SnapSort.

Design rules encoded here (see docs/SAFETY.md):

* **Never delete.** There is no unlink/rmtree/trash call on user files anywhere
  in this module except the one ``os.unlink`` that completes a successful
  two-step *rename* fallback (the data always exists under a new name).
* **Never overwrite.** Every rename goes through an *exclusive* primitive
  (``renamex_np(RENAME_EXCL)`` on macOS, ``renameat2(RENAME_NOREPLACE)`` on
  Linux). If the kernel cannot offer exclusivity a hard-link fallback is used
  which also fails when the destination exists. A numeric suffix is appended
  until a free name is found.
* **Ignore half-written files.** ``wait_until_settled`` polls size and mtime
  until the file has been quiet for a while *and* can be opened for reading.
* **Only look at screenshots.** ``is_screenshot_name`` enforces the
  ``Screenshot`` / ``Screen Shot`` / ``CleanShot`` prefix rule on basenames.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import errno
import hashlib
import os
import re
import stat as stat_module
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from .config import IMAGE_EXTENSIONS, SCREENSHOT_PREFIXES

# ---------------------------------------------------------------------------
# Naming rules
# ---------------------------------------------------------------------------


def is_screenshot_name(name: str) -> bool:
    """True when *name* (a basename) is a new screenshot SnapSort may touch.

    Only the three macOS capture prefixes qualify, so ``holiday photo.png`` and
    a user's own files are never considered. SnapSort's *own* renamed output
    (``Payment-failed_2026-12-13_0015.png``) deliberately does **not** match:
    once a file has been organised it is out of scope, which is what makes
    re-running the app an idempotent no-op.
    """
    base = os.path.basename(name)
    if not base or base.startswith("."):
        return False
    stem, ext = os.path.splitext(base)
    if ext.lower() not in IMAGE_EXTENSIONS:
        return False
    return any(stem.startswith(prefix) for prefix in SCREENSHOT_PREFIXES)


#: Our naming scheme: ``<Words>_YYYY-MM-DD_HHMM[-N]`` (see naming.dated_filename).
MANAGED_NAME_RE = re.compile(r"_\d{4}-\d{2}-\d{2}_\d{4}(?:-\d+)?$")


def has_snapsort_date_suffix(stem: str) -> bool:
    """True when the name already ends in ``_YYYY-MM-DD_HHMM`` (our scheme).

    Used by the backlog scan so a screenshot that was already organised is not
    processed a second time.
    """
    return bool(MANAGED_NAME_RE.search(stem))


def is_managed_file(name: str) -> bool:
    """A file SnapSort itself renamed (already organised, still indexed)."""
    stem, ext = os.path.splitext(os.path.basename(name))
    if ext.lower() not in IMAGE_EXTENSIONS:
        return False
    return bool(MANAGED_NAME_RE.search(stem))


def extension_of(name: str) -> str:
    """Return the lowercase extension including the dot (``.png``)."""
    return os.path.splitext(name)[1].lower()


@dataclass(frozen=True)
class Stats:
    size: int
    mtime_ns: int
    inode: int
    device: int

    @classmethod
    def from_stat(cls, st: os.stat_result) -> "Stats":
        return cls(
            size=st.st_size,
            mtime_ns=st.st_mtime_ns,
            inode=st.st_ino,
            device=st.st_dev,
        )


class FileMissing(Exception):
    """The file vanished (or was renamed) while we were looking at it."""


def is_safe_regular_file(path: Path | str) -> bool:
    """True only for a plain file we can open without ever blocking.

    ``os.open`` on a FIFO blocks until a writer appears, which would hang the
    watcher thread forever. Checking ``lstat`` first (and refusing symlinks,
    FIFOs, sockets and devices) makes every later open non-blocking.
    """
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return stat_module.S_ISREG(st.st_mode) and not os.path.islink(path)


def read_regular_file(path: Path, chunk: int = 1 << 20) -> bytes:
    """Read a regular file safely.

    * refuses symlinks and non-regular files (``O_NOFOLLOW``),
    * reads the whole file from one descriptor,
    * raises :class:`FileMissing` when the path disappears.
    """
    if not is_safe_regular_file(path):
        raise FileMissing(f"not a regular file: {path}")
    flags = os.O_RDONLY
    flags |= getattr(os, "O_NOFOLLOW", 0)
    flags |= getattr(os, "O_NONBLOCK", 0)  # belt and braces: never block on open
    try:
        fd = os.open(path, flags)
    except FileNotFoundError as exc:
        raise FileMissing(str(path)) from exc
    except OSError as exc:
        if exc.errno == errno.ELOOP:  # symlink: refuse
            raise FileMissing(f"refusing to follow symlink: {path}") from exc
        raise
    try:
        if not stat_module.S_ISREG(os.fstat(fd).st_mode):
            raise FileMissing(f"not a regular file: {path}")
        parts: list[bytes] = []
        while True:
            block = os.read(fd, chunk)
            if not block:
                break
            parts.append(block)
        return b"".join(parts)
    finally:
        os.close(fd)


# ---------------------------------------------------------------------------
# Waiting for a write to finish
# ---------------------------------------------------------------------------


@dataclass
class SettleResult:
    ok: bool
    reason: str          # settled | timeout | missing | not_regular | empty
    size: int = 0
    waited: float = 0.0


def wait_until_settled(
    path: Path,
    quiet_seconds: float = 1.0,
    poll_seconds: float = 0.2,
    timeout_seconds: float = 60.0,
    *,
    min_observations: int = 3,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> SettleResult:
    """Block until *path* has stopped changing and can be read.

    A screenshot is considered finished when its size/mtime/inode stayed
    unchanged for at least ``quiet_seconds`` **and** were seen at least
    ``min_observations`` times, and the file opens cleanly. The extra
    observations matter: a writer that pauses briefly (browser download, Photos
    export) must not be mistaken for a finished file. We never read the file
    here — the caller reads it exactly once afterwards — so a half-written
    capture cannot reach the OCR stage.
    """
    start = clock()
    last_signature: tuple[int, int, int] | None = None
    stable_since: float | None = None
    stable_seen = 0

    while True:
        now = clock()
        waited = now - start
        if waited > timeout_seconds:
            return SettleResult(False, "timeout", waited=waited)
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            # FSEvents/Finder can announce a file a few ms before it exists.
            # Wait for it instead of giving up immediately.
            last_signature = None
            stable_since = None
            sleep(poll_seconds)
            continue
        if not stat_module.S_ISREG(st.st_mode):
            return SettleResult(False, "not_regular", waited=waited)

        signature = (st.st_size, st.st_mtime_ns, st.st_ino)
        if signature != last_signature:
            last_signature = signature
            stable_since = now
            stable_seen = 1
        else:
            stable_seen += 1
        stable_for = 0.0 if stable_since is None else now - stable_since

        if stable_for >= quiet_seconds and stable_seen >= min_observations:
            if st.st_size == 0:
                # Zero-byte files can still be opened; give the writer a
                # little longer before declaring the file empty.
                if waited >= timeout_seconds:
                    return SettleResult(False, "empty", size=0, waited=waited)
            elif not is_safe_regular_file(path):
                return SettleResult(False, "not_regular", waited=waited)
            else:
                try:
                    fd = os.open(
                        path,
                        os.O_RDONLY
                        | getattr(os, "O_NOFOLLOW", 0)
                        | getattr(os, "O_NONBLOCK", 0),
                    )
                except OSError:
                    pass  # still locked or gone; keep waiting
                else:
                    os.close(fd)
                    return SettleResult(True, "settled", size=st.st_size, waited=waited)

        sleep(poll_seconds)


# ---------------------------------------------------------------------------
# Exclusive rename
# ---------------------------------------------------------------------------

_RENAME_EXCL = 4          # macOS <sys/stdio.h> RENAME_EXCL
_RENAME_NOREPLACE = 1     # Linux <stdio.h> RENAME_NOREPLACE
_AT_FDCWD = -2


def _load_libc() -> ctypes.CDLL | None:
    try:
        name = ctypes.util.find_library("c") or "libc.so.6"
        return ctypes.CDLL(name, use_errno=True)
    except OSError:
        return None


_libc = _load_libc()


def _symbol(name: str):
    """Fetch a libc symbol, or None when the platform does not have it.

    ``ctypes`` raises AttributeError (not OSError) for a missing symbol, which
    must fall through to the portable fallback rather than crash.
    """
    if _libc is None:
        return None
    try:
        return getattr(_libc, name)
    except AttributeError:  # pragma: no cover - depends on libc
        return None


def _rename_macos(src: bytes, dst: bytes) -> None:
    """Use renamex_np(2) with RENAME_EXCL so an existing destination is an error."""
    fn = _symbol("renamex_np")
    if fn is None:  # pragma: no cover
        raise OSError(errno.ENOSYS, "renamex_np unavailable")
    fn.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
    fn.restype = ctypes.c_int
    ctypes.set_errno(0)
    if fn(src, dst, _RENAME_EXCL) != 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), os.fsdecode(dst))


def _rename_linux(src: bytes, dst: bytes) -> None:
    """Use renameat2(2) with RENAME_NOREPLACE (glibc >= 2.28)."""
    fn = _symbol("renameat2")
    if fn is None:  # pragma: no cover
        raise OSError(errno.ENOSYS, "renameat2 unavailable")
    fn.argtypes = [
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    ]
    fn.restype = ctypes.c_int
    ctypes.set_errno(0)
    if fn(_AT_FDCWD, src, _AT_FDCWD, dst, _RENAME_NOREPLACE) != 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), os.fsdecode(dst))


def _rename_link_fallback(src: Path, dst: Path) -> None:
    """Portable no-clobber rename: link to the new name (fails if it exists), then unlink the old one.

    ``os.link`` is atomic with respect to ``EEXIST``, so this never overwrites.
    If the final ``unlink`` fails the data still exists under *both* names —
    duplicated, never lost.
    """
    os.link(src, dst, follow_symlinks=False)
    try:
        os.unlink(src)
    except OSError:
        # Keep the new hard link (duplicate) instead of losing anything.
        pass


def _is_cross_device(exc: OSError) -> bool:
    return exc.errno == errno.EXDEV


def rename_no_clobber(src: Path, dst: Path) -> None:
    """Atomically rename *src* to *dst*, failing (not overwriting) if *dst* exists.

    Raises:
        FileExistsError: when *dst* already exists.
        FileNotFoundError: when *src* disappeared.
        OSError: anything else (permissions, cross-device, etc.).
    """
    src_b, dst_b = os.fsencode(str(src)), os.fsencode(str(dst))
    if _libc is not None:
        try:
            if sys.platform == "darwin":
                _rename_macos(src_b, dst_b)
            elif sys.platform.startswith("linux"):
                _rename_linux(src_b, dst_b)
            else:  # pragma: no cover - other POSIX
                raise OSError(errno.ENOSYS, "exclusive rename unsupported")
            return
        except OSError as exc:
            if exc.errno == errno.EEXIST:
                raise FileExistsError(exc.errno, exc.strerror, str(dst)) from exc
            if exc.errno not in (errno.ENOSYS, errno.EINVAL, errno.ENOTSUP):
                if not _is_cross_device(exc):
                    raise
            # Exclusive rename is unavailable or crosses filesystems: fall
            # through to the link-based path (which never overwrites either).
    _rename_link_fallback(src, dst)


def unique_destination(
    directory: Path,
    stem: str,
    extension: str,
    reserved: Iterable[str] = (),
) -> Path:
    """Return a free path in *directory*: ``stem.ext``, then ``stem-2.ext``, ``stem-3.ext`` …

    *reserved* lists further basenames (case-insensitively) that must not be used,
    so two files processed in the same batch cannot claim the same name.
    """
    taken = {name.casefold() for name in reserved}
    if not extension.startswith("."):
        extension = "." + extension
    counter = 1
    while True:
        candidate = stem if counter == 1 else f"{stem}-{counter}"
        filename = f"{candidate}{extension}"
        if filename.casefold() not in taken and not os.path.lexists(directory / filename):
            return directory / filename
        counter += 1


# ---------------------------------------------------------------------------
# Helpers used by the watcher/pipeline
# ---------------------------------------------------------------------------


def file_timestamp(path: Path) -> float:
    """Capture time of a screenshot (filename timestamp, birth time, mtime).

    Delegates to :mod:`snapsort.times` so the whole app shares one definition of
    "most recent". ``ctime`` is never used — it is metadata-change time, not
    creation time.
    """
    from .times import capture_time

    return capture_time(path)


def sha256_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def list_screenshot_candidates(folder: Path) -> list[Path]:
    """All regular files in *folder* whose names match the screenshot prefixes."""
    try:
        entries = list(os.scandir(folder))
    except FileNotFoundError:
        return []
    found: list[Path] = []
    for entry in entries:
        try:
            if entry.is_file(follow_symlinks=False) and is_screenshot_name(entry.name):
                found.append(Path(entry.path))
        except OSError:
            continue
    return found
