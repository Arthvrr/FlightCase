"""Réglages, modifiables par variables d'environnement."""

import os
import shutil
import sys
from pathlib import Path

HOST = "127.0.0.1"  # jamais exposé au réseau
PORT = int(os.environ.get("FLIGHTCASE_PORT", "4747"))
DOWNLOAD_DIR = Path(os.environ.get("FLIGHTCASE_DIR", "~/Downloads")).expanduser()
DATA_DIR = Path(os.environ.get("FLIGHTCASE_HOME", "~/.flightcase")).expanduser()
PARALLEL = max(1, int(os.environ.get("FLIGHTCASE_PARALLEL", "2")))
PLAYLIST_LIMIT = 200


def child_env() -> dict[str, str]:
    """Environnement des sous-processus.

    Ajoute le venv (où pip installe deno) et les dossiers Homebrew, absents du
    PATH quand l'app est lancée depuis le Finder.
    """
    extra = [str(Path(sys.executable).parent), "/opt/homebrew/bin", "/usr/local/bin"]
    path = os.pathsep.join(extra + [os.environ.get("PATH", "")])
    return {**os.environ, "PATH": path, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}


def which(name: str) -> str | None:
    return shutil.which(name, path=child_env()["PATH"])
