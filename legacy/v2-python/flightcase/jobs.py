"""File de téléchargements : un sous-processus yt-dlp par élément."""

import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import config, youtube
from .youtube import FILE, META, PROGRESS, STEP, FlightCaseError, Options

ACTIVE = {"queued", "running"}
STEPS = {
    "Merger": "Assemblage",
    "ExtractAudio": "Conversion audio",
    "VideoRemuxer": "Assemblage",
    "EmbedThumbnail": "Ajout de la pochette",
    "EmbedSubtitle": "Ajout des sous-titres",
    "Metadata": "Ajout des informations",
}


@dataclass
class Job:
    video_id: str
    title: str
    channel: str
    options: Options
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    created: float = field(default_factory=time.time)
    status: str = "queued"  # queued, running, done, error, canceled
    step: str = ""
    progress: float = 0.0   # 0 à 1
    speed: float | None = None
    eta: float | None = None
    path: str | None = None
    size: int | None = None
    quality: str = ""
    error: str | None = None


class Progress:
    """Fusionne la progression des flux vidéo et audio en un seul pourcentage."""

    def __init__(self) -> None:
        self.weights: list[float] = []
        self.index = 0

    def start(self, sizes: list) -> None:
        known = all(sizes) and sizes
        self.weights = [float(s) for s in sizes] if known else [1.0] * max(1, len(sizes))

    def update(self, data: dict) -> float | None:
        if not self.weights or self.index >= len(self.weights):
            return None
        if data.get("status") == "finished":
            self.index += 1
            current = 0.0
        else:
            total = data.get("total_bytes") or data.get("total_bytes_estimate")
            fraction = min(1.0, (data.get("downloaded_bytes") or 0) / total) if total else 0.0
            current = fraction * self.weights[self.index]
        return (sum(self.weights[:self.index]) + current) / sum(self.weights)


def _json(text: str):
    try:
        return json.loads(text)
    except ValueError:
        return None


def unique_path(folder: Path, stem: str, suffix: str) -> Path:
    """N'écrase jamais un fichier existant : « Titre », « Titre 2 », « Titre 3 »…"""
    path, n = folder / f"{stem}{suffix}", 2
    while path.exists():
        path, n = folder / f"{stem} {n}{suffix}", n + 1
    return path


class JobManager:
    def __init__(self) -> None:
        self.jobs: dict[str, Job] = {}
        self._processes: dict[str, subprocess.Popen] = {}
        self._lock = threading.RLock()
        self._pool = ThreadPoolExecutor(config.PARALLEL, thread_name_prefix="job")
        self._history = config.DATA_DIR / "history.json"
        self._load()

    # Actions

    def add(self, video_id: str, title: str, channel: str, options: Options, created: float | None = None) -> Job:
        job = Job(video_id, title, channel, options, created=created or time.time())
        with self._lock:
            self.jobs[job.id] = job
        self._pool.submit(self._run, job)
        return job

    def list(self) -> list[dict]:
        with self._lock:
            jobs = [{**asdict(j), "missing": j.status == "done" and not Path(j.path or "").exists()}
                    for j in self.jobs.values()]
        return sorted(jobs, key=lambda j: j["created"], reverse=True)

    def get(self, job_id: str) -> Job:
        if job := self.jobs.get(job_id):
            return job
        raise FlightCaseError("Ce téléchargement n'existe plus.")

    def cancel(self, job_id: str) -> None:
        with self._lock:
            job = self.get(job_id)
            if job.status not in ACTIVE:
                return
            job.status, job.step, job.speed, job.eta = "canceled", "", None, None
            process = self._processes.get(job_id)
        if process:
            self._kill(process)
        self._save()

    def retry(self, job_id: str) -> None:
        with self._lock:
            old = self.get(job_id)
            if old.status in ACTIVE:
                return
            del self.jobs[job_id]
        self.add(old.video_id, old.title, old.channel, old.options)

    def forget(self, job_id: str | None = None) -> None:
        """Retire de la liste, sans toucher aux fichiers. Sans id : tout ce qui est terminé."""
        with self._lock:
            targets = [job_id] if job_id else list(self.jobs)
            for i in targets:
                if self.get(i).status not in ACTIVE:
                    del self.jobs[i]
        self._save()

    def shutdown(self) -> None:
        for job in list(self.jobs.values()):
            self.cancel(job.id)
        self._pool.shutdown(wait=True, cancel_futures=True)

    # Exécution

    @staticmethod
    def _kill(process: subprocess.Popen) -> None:
        """Arrête yt-dlp et le ffmpeg qu'il a pu lancer."""
        try:
            if os.name == "posix":
                os.killpg(process.pid, signal.SIGKILL)
            else:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True)
        except ProcessLookupError:
            pass

    def _run(self, job: Job) -> None:
        # Tout se passe dans un dossier temporaire : annulé ou raté, un
        # téléchargement ne laisse aucun morceau derrière lui.
        folder = Path(tempfile.mkdtemp(prefix="flightcase-"))
        try:
            produced = self._download(job, folder)
            if produced:
                self._deliver(job, produced)
        except Exception as error:  # le fil doit survivre pour les suivants
            message = str(error) if isinstance(error, FlightCaseError) else youtube.explain(f"ERROR: {error}")
            with self._lock:
                if job.status in ACTIVE:
                    job.status, job.error = "error", message
        finally:
            shutil.rmtree(folder, ignore_errors=True)
            job.step, job.speed, job.eta = "", None, None
            self._save()

    def _download(self, job: Job, folder: Path) -> Path | None:
        command = youtube.download_command(youtube.video_url(job.video_id), job.options, str(folder))
        with self._lock:
            if job.status != "queued":
                return None
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                       encoding="utf-8", errors="replace", env=config.child_env(),
                                       start_new_session=os.name == "posix")
            self._processes[job.id] = process
            job.status, job.step = "running", "Préparation"

        progress, log, produced = Progress(), [], None
        with process:
            for line in process.stdout:
                line = line.strip()
                if line.startswith(PROGRESS):
                    data = _json(line[len(PROGRESS):]) or {}
                    fraction = progress.update(data)
                    if fraction is not None:
                        job.progress, job.speed, job.eta = fraction, data.get("speed"), data.get("eta")
                        job.step = "Téléchargement"
                elif line.startswith(STEP):
                    data = _json(line[len(STEP):]) or {}
                    if data.get("status") == "started" and (name := STEPS.get(data.get("postprocessor"))):
                        if name == "Assemblage" and job.options.convert_h264:
                            name = "Conversion en H.264"
                        job.step, job.speed, job.eta = name, None, None
                elif line.startswith(META):
                    self._read_meta(job, progress, line[len(META):])
                elif line.startswith(FILE):
                    produced = _json(line[len(FILE):])
                elif line:
                    log = [*log[-40:], line]
        self._processes.pop(job.id, None)

        if job.status != "running":
            return None
        if process.returncode or not produced or not Path(produced).is_file():
            raise FlightCaseError(youtube.explain("\n".join(log)))
        return Path(produced)

    @staticmethod
    def _read_meta(job: Job, progress: Progress, text: str) -> None:
        base, sizes, approx = [_json(part) for part in (text.split("\t") + ["", ""])[:3]]
        base = base or {}
        if isinstance(sizes, list) or isinstance(approx, list):
            sizes, approx = sizes or [], approx or []
            count = max(len(sizes), len(approx))
            pad = lambda l: list(l) + [None] * (count - len(l))
            progress.start([a or b for a, b in zip(pad(sizes), pad(approx))])
        else:
            progress.start([base.get("filesize") or base.get("filesize_approx")])
        if job.options.is_video:
            named = re.match(r"(\d{3,4})p", base.get("format_note") or "")
            side = min(base.get("width") or 0, base.get("height") or 0)
            job.quality = f"{named[1]}p" if named else f"{side}p" if side else ""

    def _deliver(self, job: Job, produced: Path) -> None:
        config.DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
        stem = f"{produced.stem} ({job.quality})" if job.quality else produced.stem
        with self._lock:
            if job.status != "running":
                return
            target = unique_path(config.DOWNLOAD_DIR, stem, produced.suffix)
            shutil.move(produced, target)
            job.path, job.size = str(target), target.stat().st_size
            job.progress, job.status = 1.0, "done"

    # Historique

    def _save(self) -> None:
        with self._lock:
            finished = sorted((asdict(j) for j in self.jobs.values() if j.status not in ACTIVE),
                              key=lambda j: j["created"])[-100:]
            try:
                config.DATA_DIR.mkdir(parents=True, exist_ok=True)
                temporary = self._history.with_suffix(".tmp")
                temporary.write_text(json.dumps(finished, ensure_ascii=False), encoding="utf-8")
                temporary.replace(self._history)
            except OSError:
                pass  # l'historique est un confort, pas une nécessité

    def _load(self) -> None:
        try:
            for item in json.loads(self._history.read_text(encoding="utf-8")):
                job = Job(**{**item, "options": Options(**item["options"])})
                self.jobs[job.id] = job
        except (OSError, ValueError, TypeError, KeyError):
            pass
