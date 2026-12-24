"""Music Fyujon — Standalone Desktop App Host (Dedicated Port 17420+).

Starts the FastAPI/uvicorn server on a collision-free local port (default 17420,
avoiding 8000/8080/3000/5000 used by other apps like Roach Watcher) and opens a
frameless standalone desktop app window (Edge/Chrome `--app` mode) whose exit
cleanly shuts down the backend server.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import Optional

import uvicorn

from src import REPO_ROOT

DEFAULT_PORT = 17420
MAX_PORT = 17499


def find_free_port(start_port: int = DEFAULT_PORT, end_port: int = MAX_PORT) -> int:
    """Return the first available localhost TCP port in `[start_port, end_port]`."""
    env_port = os.environ.get("FYUJON_PORT", "").strip()
    if env_port.isdigit():
        candidate = int(env_port)
        if _is_port_free(candidate):
            return candidate

    for port in range(int(start_port), int(end_port) + 1):
        if _is_port_free(port):
            return port
    # Last resort: OS-assigned ephemeral port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _is_port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.2)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _wait_until_ready(url: str, timeout_sec: float = 20.0) -> bool:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/api/projects", timeout=1.0) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.2)
    return False


def _find_chromium_app_browser() -> Optional[Path]:
    """Locate Edge or Chrome executable for standalone `--app` desktop window mode."""
    candidates: list[Path] = []
    if sys.platform == "win32":
        pf = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
        pfx86 = Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
        local_app = Path(os.environ.get("LOCALAPPDATA", ""))
        candidates.extend(
            [
                pfx86 / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                pf / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                pf / "Google" / "Chrome" / "Application" / "chrome.exe",
                pfx86 / "Google" / "Chrome" / "Application" / "chrome.exe",
                local_app / "Google" / "Chrome" / "Application" / "chrome.exe",
            ]
        )
    elif sys.platform == "darwin":
        candidates.extend(
            [
                Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
                Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
            ]
        )
    else:
        for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
            found = shutil.which(name)
            if found:
                candidates.append(Path(found))

    for c in candidates:
        if c.exists() and c.is_file():
            return c
    return None


def main() -> int:
    port = find_free_port()
    base_url = f"http://127.0.0.1:{port}"

    config = uvicorn.Config(
        "src.api:app",
        host="127.0.0.1",
        port=port,
        log_level="warning",
        access_log=False,
    )
    server = uvicorn.Server(config)
    srv_thread = threading.Thread(target=server.run, name="fyujon-uvicorn", daemon=True)
    srv_thread.start()

    try:
        from src.logger import log_event

        log_event("api", "desktop_start", {"port": port, "url": base_url})
    except Exception:
        pass

    _wait_until_ready(base_url, timeout_sec=20.0)

    browser_exe = _find_chromium_app_browser()
    if browser_exe is not None:
        profile_dir = REPO_ROOT / "logs" / "_desktop_profile"
        profile_dir.mkdir(parents=True, exist_ok=True)
        cmd = [
            str(browser_exe),
            f"--app={base_url}",
            "--window-size=1480,920",
            f"--user-data-dir={profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        proc = subprocess.Popen(cmd, cwd=str(REPO_ROOT))
        try:
            proc.wait()
        except KeyboardInterrupt:
            pass
    else:
        webbrowser.open(base_url)
        try:
            while srv_thread.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass

    server.should_exit = True
    try:
        from src.logger import log_event

        log_event("api", "desktop_stop", {"port": port})
    except Exception:
        pass
    srv_thread.join(timeout=3.0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
