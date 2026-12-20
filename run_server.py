"""Launcher helper for start_khata.bat: starts FastAPI and opens browser."""
import os
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser

import uvicorn

from app.config import get_log_path, load_config

_IS_HEADLESS = sys.stdout is None or sys.stderr is None

# When launched silently via pythonw.exe (Open_Khata.vbs), stdout/stderr are None.
# Redirect them to khata.log so uvicorn & print() never crash.
if _IS_HEADLESS:
    try:
        _log_fh = open(str(get_log_path()), "a", encoding="utf-8", buffering=1)
    except Exception:
        _log_fh = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = _log_fh
    if sys.stderr is None:
        sys.stderr = _log_fh


def _is_already_running(url: str) -> bool:
    try:
        with urllib.request.urlopen(url + "/health", timeout=1):
            return True
    except Exception:
        return False


def _open_browser_when_ready(url: str, timeout: float = 20.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _is_already_running(url):
            break
        time.sleep(0.3)
    webbrowser.open(url)


if __name__ == "__main__":
    cfg = load_config()
    host = cfg.get("host", "127.0.0.1")
    port = int(cfg.get("port", 8000))
    open_host = "127.0.0.1" if host == "0.0.0.0" else host
    url = f"http://{open_host}:{port}"

    # If Khata is already running, just open it in the browser!
    if _is_already_running(url):
        print(f"Khata App is already running at {url}. Opening browser...")
        webbrowser.open(url)
        raise SystemExit(0)

    print("=" * 56)
    print("  KHATA APP — Starting Personal Ledger Server")
    print(f"  Database folder : {cfg['data_dir']}")
    print(f"  Backup folder   : {cfg['backup_dir']}")
    print(f"  Open in browser : {url}")
    if host == "0.0.0.0":
        print("  WARNING: LAN access enabled (0.0.0.0). Accessible on Wi-Fi.")
    print("  Keep this window open while using Khata.")
    print("  Close with Ctrl+C or stop_khata.bat to trigger auto backup.")
    print("=" * 56)

    threading.Thread(target=_open_browser_when_ready, args=(url,), daemon=True).start()
    try:
        uvicorn.run(
            "app.main:app",
            host=host,
            port=port,
            log_level="info",
            use_colors=False,
            log_config=None if _IS_HEADLESS else uvicorn.config.LOGGING_CONFIG,
        )
    except Exception:
        traceback.print_exc()
        raise
