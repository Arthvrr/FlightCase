# FlightCase

Télécharge des vidéos YouTube pour les regarder hors ligne, en avion ou ailleurs. L'application tourne sur ton ordinateur et s'utilise dans le navigateur.

## Démarrer

Il faut [Homebrew](https://brew.sh), puis une seule fois :

```bash
brew install python ffmpeg
```

Ensuite, double-clique sur `FlightCase.command` (ou lance `./FlightCase.command` dans le Terminal). Le premier lancement installe le reste, puis la page s'ouvre dans Safari sur http://localhost:4747. Garde la fenêtre du Terminal ouverte, `Ctrl+C` pour quitter.

### En faire une app dans le Dock

Dans Safari, ouvre http://localhost:4747 puis choisis **Fichier > Ajouter au Dock** (macOS Sonoma ou plus récent). FlightCase a alors sa propre fenêtre et son icône. `FlightCase.command` doit rester lancé pendant l'utilisation : il ouvrira directement l'app du Dock.

## Ce que ça fait

- **Liens** : vidéos, Shorts, directs terminés et playlists (200 vidéos au plus).
- **Vidéo** : MP4, MKV ou WebM, dans toutes les qualités proposées par YouTube, avec la taille estimée.
- **Son seul** : MP3 (128, 192 ou 320 kb/s), M4A, Opus, FLAC ou WAV.
- **En plus** : pochette, titre et chapitres, sous-titres, conversion H.264 pour QuickTime au-delà de 1080p.
- **File d'attente** : deux téléchargements à la fois, progression, annulation, nouvel essai, historique.

Les fichiers arrivent dans `~/Downloads`. Un fichier existant n'est jamais écrasé.

## Réglages

| Variable | Par défaut | Rôle |
| --- | --- | --- |
| `FLIGHTCASE_DIR` | `~/Downloads` | Dossier d'arrivée |
| `FLIGHTCASE_PARALLEL` | `2` | Téléchargements simultanés |
| `FLIGHTCASE_PORT` | `4747` | Port local |

Exemple : `FLIGHTCASE_DIR=~/Movies ./FlightCase.command`

## Si un téléchargement échoue

YouTube change régulièrement. FlightCase met yt-dlp à jour au lancement, une fois par jour. Pour forcer la mise à jour, supprime `.venv/.updated` et relance.

## Le code

```
index.html      la page
flightcase/
  __main__.py   démarre le serveur et ouvre le navigateur
  config.py     réglages
  youtube.py    liens, analyse, commande yt-dlp
  jobs.py       file de téléchargements
  server.py     API locale (FastAPI)
  static/       style et JavaScript de la page, sans compilation
tests/          lancent le vrai yt-dlp sur un flux local
legacy/         les anciens scripts Tkinter (ne plus les lancer : ils peuvent effacer un .webm)
```

Lancer les tests :

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

Le serveur n'écoute que sur `127.0.0.1` et refuse les demandes venant d'autres sites. Il n'est pas prévu pour être mis en ligne.

## Droits

À utiliser pour tes propres vidéos, les contenus libres ou ceux dont tu as l'autorisation. Les conditions d'utilisation de YouTube interdisent en principe le téléchargement hors de ses propres outils.
