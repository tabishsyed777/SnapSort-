"""Install SnapSort as a per-user launchd agent (macOS).

``snapsort start`` writes ``~/Library/LaunchAgents/com.snapsort.agent.plist`` and
loads it. The agent runs ``snapsort run`` at login and is restarted if it exits
unexpectedly. Nothing here needs root and nothing touches the network.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from .config import Config

LABEL = "com.snapsort.agent"


def plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def _python_executable() -> str:
    return sys.executable or "/usr/bin/python3"


def render_plist(cfg: Config) -> str:
    args = [
        _python_executable(),
        "-m",
        "snapsort",
        "run",
        "--no-browser",
        "--data-dir",
        str(cfg.data_dir),
        "--port",
        str(cfg.port),
    ]
    if cfg.watch_dir:
        args += ["--watch-dir", str(cfg.watch_dir)]
    if cfg.pro:
        args.append("--pro")
    arg_xml = "".join(f"\n        <string>{_xml_escape(a)}</string>" for a in args)
    log_dir = cfg.data_dir / "logs"
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
  <dict>
    <key>Label</key>
    <string>{LABEL}</string>
    <key>ProgramArguments</key>
    <array>{arg_xml}
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <dict>
      <key>SuccessfulExit</key>
      <false/>
    </dict>
    <key>ProcessType</key>
    <string>Interactive</string>
    <key>StandardOutPath</key>
    <string>{_xml_escape(str(log_dir / "agent.out.log"))}</string>
    <key>StandardErrorPath</key>
    <string>{_xml_escape(str(log_dir / "agent.err.log"))}</string>
    <key>EnvironmentVariables</key>
    <dict>
      <key>PYTHONUNBUFFERED</key>
      <string>1</string>
    </dict>
  </dict>
</plist>
"""


def _xml_escape(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def install_agent(cfg: Config) -> tuple[int, str]:
    if sys.platform != "darwin":
        return 1, "launchd is macOS only; run `snapsort run` (or `snapsort menubar`) instead."
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    (cfg.data_dir / "logs").mkdir(parents=True, exist_ok=True)
    save_path = plist_path()
    save_path.parent.mkdir(parents=True, exist_ok=True)
    save_path.write_text(render_plist(cfg), encoding="utf-8")
    # Modern macOS: bootout + bootstrap. Fall back to launchctl load.
    uid = os.getuid()
    subprocess.run(
        ["launchctl", "bootout", f"gui/{uid}/{LABEL}"],
        capture_output=True, check=False, timeout=20,
    )
    completed = subprocess.run(
        ["launchctl", "bootstrap", f"gui/{uid}", str(save_path)],
        capture_output=True, text=True, check=False, timeout=30,
    )
    if completed.returncode != 0:
        legacy = subprocess.run(
            ["launchctl", "load", "-w", str(save_path)],
            capture_output=True, text=True, check=False, timeout=30,
        )
        if legacy.returncode != 0:
            return 1, f"launchctl failed: {(completed.stderr or legacy.stderr).strip()}"
    return 0, f"SnapSort agent loaded ({LABEL})"


def unload_agent() -> tuple[int, str]:
    if sys.platform != "darwin":
        return 1, "launchd is macOS only."
    uid = os.getuid()
    completed = subprocess.run(
        ["launchctl", "bootout", f"gui/{uid}/{LABEL}"],
        capture_output=True, text=True, check=False, timeout=20,
    )
    if completed.returncode != 0:
        return 0, "SnapSort agent was not loaded."
    return 0, f"SnapSort agent stopped ({LABEL})"
