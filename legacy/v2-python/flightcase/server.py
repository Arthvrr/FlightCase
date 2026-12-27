"""API HTTP locale et page web."""

import os
import subprocess
import time
from contextlib import asynccontextmanager
from importlib.metadata import version
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import __version__, config, youtube
from .jobs import JobManager
from .youtube import FlightCaseError, Options


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.jobs = JobManager()
    yield
    app.state.jobs.shutdown()


app = FastAPI(title="FlightCase", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None)
# Refuse les noms de domaine qui pointeraient vers 127.0.0.1 (DNS rebinding).
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

CSP = ("default-src 'self'; img-src 'self' data: https://i.ytimg.com; "
       "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")


@app.middleware("http")
async def protect(request: Request, call_next):
    # Un autre site ouvert dans le navigateur ne peut pas ajouter cet en-tête :
    # lui seul prouve que la demande vient bien de la page FlightCase.
    if request.method != "GET" and request.headers.get("x-flightcase") != "1":
        return JSONResponse({"error": "Demande refusée."}, 403)
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = CSP
    response.headers["Cache-Control"] = "no-cache"
    return response


@app.exception_handler(FlightCaseError)
async def on_error(_: Request, error: FlightCaseError):
    return JSONResponse({"error": str(error)}, 400)


class AnalyzeRequest(BaseModel):
    url: str = Field(max_length=2000)
    playlist: bool = False


class Item(BaseModel):
    id: str = Field(pattern=r"^[\w-]{11}$")
    title: str = Field(max_length=500)
    channel: str = Field("", max_length=500)


class DownloadRequest(BaseModel):
    items: list[Item] = Field(min_length=1, max_length=config.PLAYLIST_LIMIT)
    format: Literal["mp4", "mkv", "webm", "mp3", "m4a", "opus", "flac", "wav"]
    res: int | None = Field(None, ge=1, le=10000)
    bitrate: Literal[128, 192, 320] = 192
    subtitles: str | None = Field(None, pattern=r"^[\w-]{1,40}$")
    embed: bool = True
    convert_h264: bool = False


def jobs(request: Request) -> JobManager:
    return request.app.state.jobs


@app.get("/api/status")
def status():
    home = str(Path.home())
    folder = str(config.DOWNLOAD_DIR)
    return {"app": "flightcase", "version": __version__, "ytdlp": version("yt-dlp"),
            "ffmpeg": bool(config.which("ffmpeg") and config.which("ffprobe")),
            "folder": folder.replace(home, "~", 1) if folder.startswith(home) else folder}


@app.post("/api/analyze")
def analyze(body: AnalyzeRequest):
    return youtube.analyze(body.url, body.playlist)


@app.get("/api/jobs")
def list_jobs(request: Request):
    return jobs(request).list()


@app.post("/api/jobs")
def create_jobs(body: DownloadRequest, request: Request):
    options = Options(body.format, body.res, body.bitrate, body.subtitles, body.embed, body.convert_h264)
    now = time.time()
    for i, item in enumerate(body.items):  # la première vidéo reste en haut de la liste
        jobs(request).add(item.id, item.title, item.channel, options, created=now - i / 1000)
    return {"ok": True}


@app.post("/api/jobs/clear")
def clear_jobs(request: Request):
    manager = jobs(request)
    manager.forget()
    return {"ok": True}


@app.post("/api/jobs/{job_id}/{action}")
def act(job_id: str, action: Literal["cancel", "retry", "remove", "open", "reveal"], request: Request):
    manager = jobs(request)
    if action == "cancel":
        manager.cancel(job_id)
    elif action == "retry":
        manager.retry(job_id)
    elif action == "remove":
        manager.forget(job_id)
    else:
        path = manager.get(job_id).path
        if not path or not Path(path).exists():
            raise FlightCaseError("Le fichier a été déplacé ou supprimé.")
        show(path, reveal=action == "reveal")
    return {"ok": True}


def show(path: str, reveal: bool) -> None:
    """Ouvre le fichier, ou le montre dans le Finder / l'explorateur."""
    if os.name == "nt":
        subprocess.Popen(["explorer", f"/select,{path}"] if reveal else ["explorer", path])
    elif os.uname().sysname == "Darwin":
        subprocess.Popen(["open", *(["-R"] if reveal else []), path])
    else:
        subprocess.Popen(["xdg-open", str(Path(path).parent) if reveal else path])


PACKAGE = Path(__file__).parent


@app.get("/", include_in_schema=False)
def page():
    return FileResponse(PACKAGE.parent / "index.html")


# Même chemin que dans le projet : index.html trouve ses fichiers dans les deux cas.
app.mount("/flightcase/static", StaticFiles(directory=PACKAGE / "static"))
