"""Brew Desk macOS launcher: start the localhost server and open the browser."""
from __future__ import annotations

import signal
import subprocess
import sys
import threading
import webbrowser

from server import start_server


def main() -> None:
    httpd, url = start_server()
    print(f"Brew Desk running at {url}", flush=True)
    try:
        webbrowser.open(url)
    except Exception:
        subprocess.run(["open", url], check=False)
    stop = threading.Event()

    def handle_signal(signum, frame):
        stop.set()

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)
    try:
        stop.wait()
    finally:
        httpd.shutdown()
        httpd.server_close()


if __name__ == "__main__":
    main()
