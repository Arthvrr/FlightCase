#!/bin/bash
# Lance FlightCase. Double-clic dans le Finder, ou ./FlightCase.command
cd "$(dirname "$0")" || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"

stop() { echo; echo "  $1"; echo; read -r -p "  Appuie sur Entrée pour fermer." _; exit 1; }

if [ ! -x .venv/bin/python ] || ! .venv/bin/python -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
  python=""
  for candidate in python3.14 python3.13 python3.12 python3.11 python3; do
    if "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
      python="$candidate"; break
    fi
  done
  [ -n "$python" ] || stop "Python 3.11 ou plus récent est nécessaire : brew install python"
  echo "  Première installation, environ une minute..."
  "$python" -m venv --clear .venv || stop "Impossible de créer l'environnement Python."
fi

# YouTube change souvent : yt-dlp est mis à jour une fois par jour au lancement.
stamp=.venv/.updated
if [ ! -f "$stamp" ] || [ requirements.txt -nt "$stamp" ] || [ -n "$(find "$stamp" -mtime +0)" ]; then
  echo "  Mise à jour de yt-dlp..."
  if .venv/bin/python -m pip install --quiet --disable-pip-version-check --upgrade -r requirements.txt; then
    touch "$stamp"
  elif [ ! -f "$stamp" ]; then
    stop "L'installation a échoué. Vérifie ta connexion internet et relance."
  else
    echo "  Mise à jour impossible (hors ligne ?), on continue avec la version actuelle."
  fi
fi

command -v ffmpeg >/dev/null || echo "  ffmpeg est introuvable. Installe-le : brew install ffmpeg"
exec .venv/bin/python -m flightcase
