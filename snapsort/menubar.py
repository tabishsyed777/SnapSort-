"""Optional menu-bar app (``pip install snapsort[menubar]`` then ``snapsort menubar``).

The menu bar (``rumps``) is a thin shell over :class:`~snapsort.services.SnapSortApp`:
it starts the watcher and the loopback search server, shows live counts, offers
"Open search", "Search…", "Undo last rename", "Reveal folder" and "Quit".
If ``rumps`` is missing the command explains how to install it and exits 2, the
watcher itself still works through ``snapsort run`` / the launchd agent.
"""

from __future__ import annotations

import logging
import sys
import webbrowser
from pathlib import Path

from .config import Config
from .pipeline import undo_last

log = logging.getLogger(__name__)


def run_menubar(cfg: Config) -> int:
    try:
        import rumps  # type: ignore
    except Exception:
        print(
            "The menu-bar app needs the `rumps` package:\n"
            "  pip install 'snapsort[menubar]'   (or: pip install rumps)\n"
            "Without it use `snapsort run` or `snapsort start`.",
            file=sys.stderr,
        )
        return 2

    from .services import SnapSortApp

    app_state = SnapSortApp(cfg, scan_interval=1.5)

    class SnapSortMenuBar(rumps.App):
        def __init__(self) -> None:
            super().__init__("SnapSort", title="◱", quit_button="Quit SnapSort")
            self.url = app_state.start_services(port=cfg.port)
            if app_state.watcher is not None:
                app_state.watcher.queue_backlog()
            self.menu = [
                rumps.MenuItem("Open search", callback=self.open_search),
                rumps.MenuItem("Search…", callback=self.prompt_search),
                None,
                rumps.MenuItem("Undo last rename", callback=self.undo_last),
                rumps.MenuItem("Undo last 5 renames", callback=self.undo_many),
                None,
                rumps.MenuItem("Reveal screenshot folder", callback=self.reveal_folder),
                None,
            ]
            self.status_item = rumps.MenuItem("Index: —", callback=None)
            self.menu.add(self.status_item)
            self.timer = rumps.Timer(self.refresh_status, 4)
            self.timer.start()

        # -- callbacks ------------------------------------------------
        def open_search(self, _sender=None) -> None:
            webbrowser.open(self.url)

        def prompt_search(self, _sender=None) -> None:
            window = rumps.Window(
                title="SnapSort search",
                message="Type a word that appears inside your screenshots:",
                default_text="",
                ok="Search",
                cancel="Cancel",
                dimensions=(320, 24),
            )
            response = window.run()
            if response.clicked and response.text.strip():
                from urllib.parse import quote

                webbrowser.open(f"{self.url}?q={quote(response.text.strip())}")

        def undo_last(self, _sender=None) -> None:
            self._undo(1)

        def undo_many(self, _sender=None) -> None:
            self._undo(5)

        def _undo(self, count: int) -> None:
            outcome = undo_last(app_state.index, count, lock=app_state.lock)
            if outcome.undone:
                names = ", ".join(restored for _, restored in outcome.undone)
                rumps.notification("SnapSort", "Names restored", names[:200])
            else:
                rumps.notification("SnapSort", "Nothing to undo", "No rename is available to undo.")
            self.refresh_status()

        def reveal_folder(self, _sender=None) -> None:
            folder = Path(app_state.watcher.watch_dir) if app_state.watcher else cfg.watch_dir
            if folder:
                import subprocess

                subprocess.run(["open", str(folder)], check=False)

        def refresh_status(self, _timer=None) -> None:
            stats = app_state.index.stats()
            plan = "Pro" if cfg.pro else f"Free {stats['planned']}/{cfg.free_limit}"
            self.title = "◱" if app_state.watcher and app_state.watcher.health().get("alive") else "◲"
            self.status_item.title = f"Indexed {stats['files']} · {plan}"

        def quit_application(self, _sender=None) -> None:  # pragma: no cover
            app_state.close()
            rumps.quit_application()

    SnapSortMenuBar().run()
    return 0
