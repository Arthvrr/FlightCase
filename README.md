# FlightCase

Une page pour télécharger une vidéo YouTube et la regarder hors ligne, en avion ou ailleurs.

## Installation, une seule fois

Il faut [Homebrew](https://brew.sh) et live-server. Dans ce dossier :

```bash
node moteur.js
```

La commande installe yt-dlp et ffmpeg, puis branche `moteur.js` dans live-server (réglage `middleware` de `~/.live-server.json`). Tes autres projets ne sont pas touchés : le moteur ne répond que dans ce dossier. Si tu déplaces le projet, relance-la.

## Utilisation

```bash
live-server
```

Colle un lien, choisis un format, clique sur la qualité voulue. Le fichier arrive dans `~/Downloads`, sans jamais en écraser un autre.

- **Vidéo** : MP4, MKV, WebM, dans toutes les qualités proposées par YouTube
- **Son** : MP3 (320, 192 ou 128 kb/s), M4A, Opus, FLAC, WAV

## Si YouTube refuse un téléchargement

YouTube change souvent. Mets yt-dlp à jour :

```bash
brew upgrade yt-dlp
```

## Les fichiers

- `index.html` : toute l'interface
- `moteur.js` : le téléchargement, qu'une page web ne peut pas faire seule
- `legacy/` : les anciennes versions. Ne relance pas les scripts `.py` à sa racine, ils peuvent effacer un `.webm` de ton dossier Téléchargements.

Le moteur ne répond qu'à la page ouverte sur cet ordinateur.

À utiliser pour tes propres vidéos, les contenus libres ou ceux dont tu as l'autorisation. Les conditions de YouTube interdisent en principe le téléchargement hors de ses propres outils.
