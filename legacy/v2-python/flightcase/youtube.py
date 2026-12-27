"""Tout ce qui parle à yt-dlp : liens, analyse, et construction de la commande."""

import json
import platform
import re
import subprocess
import sys
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal
from urllib.parse import parse_qs, urlparse

from . import config

YTDLP = [sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-warnings", "--color", "never"]

HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
         "www.youtube-nocookie.com", "youtu.be", "www.youtu.be"}
VIDEO_ID = re.compile(r"[\w-]{11}")
PLAYLIST_ID = re.compile(r"[\w-]{2,64}")


class FlightCaseError(Exception):
    """Erreur dont le message peut être montré tel quel."""


# --- Liens ---------------------------------------------------------------

@dataclass(frozen=True)
class Link:
    video: str | None = None
    playlist: str | None = None


def parse_link(raw: str) -> Link:
    """Extrait les identifiants d'un lien YouTube.

    Seuls ces identifiants sont réutilisés ensuite : le texte saisi n'atteint
    jamais la ligne de commande.
    """
    text = raw.strip()
    if "://" not in text:
        text = "https://" + text
    try:
        url = urlparse(text)
        host = (url.hostname or "").lower()
    except ValueError:
        host = ""
    if host not in HOSTS:
        raise FlightCaseError("Ce n'est pas un lien YouTube. Copie l'adresse de la vidéo et colle-la ici.")

    query = parse_qs(url.query)
    parts = [p for p in url.path.split("/") if p]
    video = None
    if host.endswith("youtu.be"):
        video = parts[0] if parts else None
    elif parts and parts[0] in {"shorts", "live", "embed", "v"} and len(parts) > 1:
        video = parts[1]
    elif parts == ["watch"]:
        video = query.get("v", [None])[0]
    playlist = query.get("list", [None])[0]

    if video and not VIDEO_ID.fullmatch(video):
        video = None
    if playlist and not PLAYLIST_ID.fullmatch(playlist):
        playlist = None
    # Les « mix » (RD…) sont générés à l'infini, WL et LL sont privées.
    if playlist and playlist.startswith(("RD", "WL", "LL")):
        playlist = None
    if not video and not playlist:
        raise FlightCaseError("Ce lien ne mène ni à une vidéo ni à une playlist publique.")
    return Link(video, playlist)


def video_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def playlist_url(playlist_id: str) -> str:
    return f"https://www.youtube.com/playlist?list={playlist_id}"


# --- Messages d'erreur ---------------------------------------------------

ERRORS = [
    (r"private video", "Cette vidéo est privée."),
    (r"members-only|join this channel", "Cette vidéo est réservée aux membres de la chaîne."),
    (r"confirm your age|age-restricted", "Cette vidéo est soumise à une limite d'âge et demande un compte."),
    (r"not a bot|HTTP Error 429", "YouTube limite les demandes depuis ta connexion. Réessaie dans quelques minutes."),
    (r"not available in your country|blocked it in your country", "Cette vidéo n'est pas disponible dans ton pays."),
    (r"premieres in|live event will begin", "Cette vidéo n'est pas encore sortie."),
    (r"video unavailable|has been removed|no longer available|does not exist",
     "Cette vidéo n'existe pas ou n'est plus disponible."),
    (r"HTTP Error 403|nsig|n challenge|signature|Requested format is not available",
     "YouTube a refusé le téléchargement. Relance FlightCase pour mettre yt-dlp à jour, puis réessaie."),
    (r"ffmpeg.*not (found|installed)|ffprobe.*not found", "ffmpeg est introuvable. Installe-le avec « brew install ffmpeg »."),
    (r"No space left", "Il n'y a plus assez d'espace sur le disque."),
    (r"getaddrinfo|resolve|Network is unreachable|timed out|Connection (refused|reset)|URLError|Tunnel",
     "Impossible de joindre YouTube. Vérifie ta connexion internet."),
]


def explain(output: str) -> str:
    for pattern, message in ERRORS:
        if re.search(pattern, output, re.I):
            return message
    lines = [l for l in output.splitlines() if l.startswith("ERROR:")]
    detail = re.sub(r"^ERROR:\s*(\[[^\]]+\]\s*)?", "", lines[-1]) if lines else ""
    return f"Le téléchargement a échoué : {detail[:200]}" if detail else "Le téléchargement a échoué."


# --- Analyse -------------------------------------------------------------

# Codecs du plus au moins souhaitable, par type de fichier.
CODECS_COMPAT = ("avc1", "hev1", "hvc1", "vp09", "vp9", "av01")
CODECS_MODERN = ("av01", "vp09", "vp9", "hev1", "hvc1", "avc1")
STANDARD = (144, 240, 360, 480, 720, 1080, 1440, 2160, 4320)


def codec_preference(container: str, res: int | None) -> tuple[str, ...]:
    # YouTube ne fournit le H.264, lisible partout, que jusqu'à 1080p.
    return CODECS_COMPAT if container == "mp4" and (res is None or res <= 1080) else CODECS_MODERN


def _codec_rank(codec: str, preference: tuple[str, ...]) -> int:
    return next((i for i, p in enumerate(preference) if codec.startswith(p)), len(preference))


def _resolution(fmt: dict) -> int:
    """Petit côté de l'image, pour que les Shorts verticaux soient bien classés."""
    return min(fmt.get("width") or 0, fmt.get("height") or 0) or (fmt.get("height") or 0)


def _size(fmt: dict | None, duration: float) -> int | None:
    if not fmt:
        return None
    size = fmt.get("filesize") or fmt.get("filesize_approx")
    return int(size or (fmt.get("tbr") or 0) * 125 * duration) or None


def _label(formats: list[dict], res: int) -> int:
    """Nom commercial : une vidéo 1920×800 est vendue comme « 1080p »."""
    for fmt in formats:
        if match := re.match(r"(\d{3,4})p", fmt.get("format_note") or ""):
            return int(match[1])
    return min(STANDARD, key=lambda s: abs(s - res))


def summarize_qualities(info: dict) -> list[dict]:
    duration = info.get("duration") or 0
    formats = info.get("formats") or []
    videos = [f for f in formats if (f.get("vcodec") or "none") != "none" and _resolution(f)]
    audios = [f for f in formats if (f.get("acodec") or "none") != "none" and (f.get("vcodec") or "none") == "none"]

    def best_audio(exts: tuple[str, ...]) -> dict | None:
        pool = [a for a in audios if a.get("ext") in exts] or audios
        return max(pool, key=lambda a: a.get("abr") or a.get("tbr") or 0, default=None)

    result = []
    for res in sorted({_resolution(f) for f in videos}, reverse=True):
        same = [f for f in videos if _resolution(f) == res]
        files = {}
        for container in ("mp4", "mkv", "webm"):
            pool = [f for f in same if f.get("ext") == "webm"] if container == "webm" else same
            if not pool:
                continue
            preference = codec_preference(container, res)
            pick = min(pool, key=lambda f: (-(f.get("fps") or 0), _codec_rank(f["vcodec"], preference), -(f.get("tbr") or 0)))
            audio = best_audio(("m4a",) if container == "mp4" else ("webm",)) if (pick.get("acodec") or "none") == "none" else None
            video_size = _size(pick, duration)
            files[container] = {
                "size": video_size and video_size + (_size(audio, duration) or 0),
                "h264": pick["vcodec"].startswith("avc1"),
            }
        result.append({"res": res, "label": _label(same, res),
                       "fps": round(max(f.get("fps") or 0 for f in same)), "files": files})
    return result


def summarize_subtitles(info: dict) -> list[dict]:
    subs = [{"code": code, "name": tracks[0].get("name") or code, "auto": False}
            for code, tracks in (info.get("subtitles") or {}).items() if code != "live_chat" and tracks]
    # Parmi les sous-titres automatiques, on ne garde que la langue parlée
    # (« xx-orig ») : les traductions sont très souvent refusées par YouTube.
    subs += [{"code": code, "name": tracks[0].get("name") or code, "auto": True}
             for code, tracks in (info.get("automatic_captions") or {}).items() if code.endswith("-orig") and tracks]
    return subs


def _run_json(args: list[str]) -> dict:
    try:
        done = subprocess.run([*YTDLP, *args], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=90, env=config.child_env())
    except subprocess.TimeoutExpired:
        raise FlightCaseError("YouTube met trop de temps à répondre. Réessaie.") from None
    if done.returncode or not done.stdout.strip().startswith("{"):
        raise FlightCaseError(explain(done.stderr).replace("Le téléchargement a échoué", "L'analyse a échoué"))
    return json.loads(done.stdout)


def analyze(raw: str, prefer_playlist: bool = False) -> dict:
    link = parse_link(raw)
    if link.playlist and (prefer_playlist or not link.video):
        return _analyze_playlist(link.playlist)

    info = _run_json(["-J", "--no-playlist", "--", video_url(link.video)])
    if info.get("is_live") or info.get("live_status") in {"is_live", "is_upcoming"}:
        raise FlightCaseError("Ce direct est en cours ou pas encore commencé. Reviens quand il sera terminé.")
    return {
        "type": "video",
        "id": link.video,
        "title": info.get("title") or link.video,
        "channel": info.get("channel") or info.get("uploader") or "",
        "duration": info.get("duration"),
        "qualities": summarize_qualities(info),
        "subtitles": summarize_subtitles(info),
        "in_playlist": bool(link.playlist),
    }


def _analyze_playlist(playlist_id: str) -> dict:
    info = _run_json(["-J", "--flat-playlist", "-I", f"1:{config.PLAYLIST_LIMIT}", "--", playlist_url(playlist_id)])
    entries = [
        {"id": e["id"], "title": e["title"], "channel": e.get("channel") or e.get("uploader") or "",
         "duration": e.get("duration")}
        for e in info.get("entries") or []
        if e and VIDEO_ID.fullmatch(e.get("id") or "") and e.get("title")
        and e["title"] not in {"[Private video]", "[Deleted video]"}
    ]
    if not entries:
        raise FlightCaseError("Cette playlist est vide ou privée.")
    return {"type": "playlist", "id": playlist_id, "title": info.get("title") or "Playlist",
            "channel": info.get("channel") or info.get("uploader") or "",
            "total": info.get("playlist_count") or len(entries), "entries": entries}


# --- Téléchargement ------------------------------------------------------

@dataclass(frozen=True)
class Options:
    format: Literal["mp4", "mkv", "webm", "mp3", "m4a", "opus", "flac", "wav"]
    res: int | None = None       # None = meilleure qualité disponible
    bitrate: int = 192           # MP3 uniquement
    subtitles: str | None = None
    embed: bool = True           # pochette, titre, chapitres
    convert_h264: bool = False   # réencode pour QuickTime / iPhone

    @property
    def is_video(self) -> bool:
        return self.format in {"mp4", "mkv", "webm"}


@lru_cache
def h264_encoder() -> str:
    """Encodeur H.264 : la puce média du Mac si possible, sinon le processeur."""
    ffmpeg = config.which("ffmpeg")
    listed = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True).stdout if ffmpeg else ""
    if "h264_videotoolbox" in listed:
        quality = "-q:v 65" if platform.machine() == "arm64" else "-b:v 20M"
        return f"-c:v h264_videotoolbox {quality} -pix_fmt yuv420p"
    return "-c:v libx264 -preset veryfast -crf 20 -pix_fmt yuv420p"


META, PROGRESS, STEP, FILE = "@@meta ", "@@progress ", "@@step ", "@@file "


def format_args(o: Options) -> list[str]:
    if not o.is_video:
        sort = {"m4a": "lang,acodec:aac", "opus": "lang,acodec:opus"}.get(o.format, "lang")
        args = ["-f", "ba/b", "-S", sort, "-x", "--audio-format", o.format]
        return args + (["--audio-quality", f"{o.bitrate}K"] if o.format == "mp3" else [])

    res = f"res:{o.res}" if o.res else "res"
    if o.format == "webm":
        return ["-f", "bv[ext=webm]+ba[ext=webm]/bv*+ba/b", "-S", f"lang,{res},fps,hdr:sdr",
                "--merge-output-format", "webm/mkv"]
    if o.format == "mkv":
        return ["-f", "bv*+ba/b", "-S", f"lang,{res},fps", "--merge-output-format", "mkv", "--remux-video", "mkv"]
    codec = "vcodec:h264" if codec_preference("mp4", o.res) is CODECS_COMPAT else "vcodec"
    args = ["-f", "bv*+ba/b", "-S", f"lang,{res},fps,{codec},hdr:sdr,acodec:aac",
            "--merge-output-format", "mp4", "--remux-video", "mp4"]
    if o.convert_h264:
        args += ["--ppa", f"Merger+ffmpeg_o:{h264_encoder()}"]
    return args


def download_command(url: str, o: Options, folder: str) -> list[str]:
    args = [*YTDLP, "--no-playlist", "--newline", "--no-quiet", "--progress", "--no-mtime",
            "--concurrent-fragments", "4", "--retries", "5",
            "--progress-template", "download:" + PROGRESS + "%(progress.{status,downloaded_bytes,total_bytes,total_bytes_estimate,speed,eta})j",
            "--progress-template", "postprocess:" + STEP + "%(progress.{status,postprocessor})j",
            "--print", "before_dl:" + META + "%(.{width,height,format_note,filesize,filesize_approx})j\t%(requested_formats.:.filesize)j\t%(requested_formats.:.filesize_approx)j",
            "--print", "after_move:" + FILE + "%(filepath)j",
            "-P", folder, "-o", "%(title).180B.%(ext)s"]
    if ffmpeg := config.which("ffmpeg"):
        args += ["--ffmpeg-location", ffmpeg]
    args += format_args(o)
    if o.embed:
        args += ["--embed-metadata"]
        if o.format not in {"webm", "wav"}:  # ces fichiers n'acceptent pas de pochette
            args += ["--embed-thumbnail", "--convert-thumbnails", "jpg"]
    if o.is_video and o.subtitles:
        args += ["--write-subs", "--write-auto-subs", "--sub-langs", re.escape(o.subtitles), "--embed-subs"]
    return [*args, "--", url]
