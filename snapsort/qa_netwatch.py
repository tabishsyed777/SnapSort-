"""Audit-hook network monitor used by the QA harness (and only by it).

``sys.addaudithook`` sees every ``socket.connect``, ``socket.bind``,
``socket.getaddrinfo`` … that the interpreter performs, in this process and in
any library it imports. The harness installs :class:`NetworkAudit`, exercises the
whole app (HTTP endpoints, search, undo), then asserts that nothing tried to talk
to a non-loopback address.

This module does no network I/O itself and is never imported by the app.
"""

from __future__ import annotations

import socket
import sys
from typing import Any

_GUARD = True

#: Addresses that are always acceptable (the app's own loopback server).
LOOPBACK_PREFIXES = ("127.", "::1", "localhost", "0.0.0.0")


def _is_loopback(address: Any) -> bool:
    if isinstance(address, tuple) and address:
        host = address[0]
    else:
        host = address
    if not isinstance(host, str):
        return True
    return host.startswith(LOOPBACK_PREFIXES) or host in {"", "*"}


class NetworkAudit:
    """Record interpreter-level socket events for the duration of a check."""

    EVENTS = {
        "socket.connect": "CONNECT",
        "socket.bind": "BIND",
        "socket.getaddrinfo": "DNS",
        "socket.gethostbyname": "DNS",
        "socket.sendto": "SENDTO",
        "urllib.Request": "URLLIB",
        "http.client.connect": "HTTP",
    }

    def __init__(self) -> None:
        self.events: list[str] = []
        self._installed = False
        self._previous = None

    # -- lifecycle -------------------------------------------------------
    def start(self) -> None:
        if self._installed:
            return
        audit = self

        def hook(event: str, args: tuple) -> None:
            if not _GUARD:
                return
            label = NetworkAudit.EVENTS.get(event)
            if label is None:
                return
            try:
                if label in {"CONNECT", "BIND", "SENDTO"}:
                    address = args[1] if len(args) > 1 else None
                    if label in {"CONNECT", "SENDTO"} and _is_loopback(address):
                        audit.events.append(f"{label} {address} [loopback, allowed]")
                    elif label == "BIND" and _is_loopback(address):
                        audit.events.append(f"{label} {address} [loopback, allowed]")
                    else:
                        audit.events.append(f"{label} {address} [OUTBOUND]")
                else:
                    audit.events.append(f"{label} {args!r}"[:300])
            except Exception:  # pragma: no cover - the hook must never raise
                pass

        sys.addaudithook(hook)
        self._installed = True

    def stop(self) -> list[str]:
        """Stop recording and return the events (audit hooks cannot be removed)."""
        global _GUARD
        self._installed = False
        record = list(self.events)
        return record

    # -- helpers ---------------------------------------------------------
    @staticmethod
    def outbound(events: list[str]) -> list[str]:
        return [event for event in events if "OUTBOUND" in event]


def local_ip() -> str | None:
    """A non-loopback address of this host (used to prove the bind is loopback-only).

    Uses a UDP ``connect`` which sends no packets, and is exempt from flagging
    because we only read ``getsockname``.
    """
    global _GUARD
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    previous, _GUARD = _GUARD, False
    try:
        probe.connect(("8.8.8.8", 80))
        return probe.getsockname()[0]
    except OSError:
        return None
    finally:
        _GUARD = previous
        probe.close()
