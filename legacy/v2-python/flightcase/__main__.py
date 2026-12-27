"""Démarre le serveur local et ouvre le navigateur."""

import json
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

import uvicorn

from . import config

URL = f"http://localhost:{config.PORT}"
# Créée par Safari : Fichier > Ajouter au Dock.
DOCK_APP = Path("~/Applications/FlightCase.app").expanduser()


def already_running() -> bool:
    try:
        with urllib.request.urlopen(f"{URL}/api/status", timeout=1) as response:
            return json.load(response).get("app") == "flightcase"
    except (OSError, ValueError, AttributeError):
        return False


def open_page() -> None:
    """Ouvre l'app du Dock si elle existe, sinon Safari, sinon le navigateur par défaut."""
    if sys.platform == "darwin":
        command = ["open", str(DOCK_APP)] if DOCK_APP.exists() else ["open", "-a", "Safari", URL]
        if subprocess.run(command, capture_output=True).returncode == 0:
            return
    webbrowser.open(URL)


def open_when_ready() -> None:
    for _ in range(50):
        if already_running():
            open_page()
            return
        time.sleep(0.2)


def main() -> None:
    if already_running():
        print(f"FlightCase tourne déjà : {URL}")
        open_page()
        return
    print(f"\n  FlightCase est ouvert : {URL}\n  Garde cette fenêtre ouverte. Ctrl+C pour quitter.\n")
    threading.Thread(target=open_when_ready, daemon=True).start()
    uvicorn.run("flightcase.server:app", host=config.HOST, port=config.PORT, log_level="warning",
                timeout_graceful_shutdown=2)


if __name__ == "__main__":
    main()
