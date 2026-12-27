"""Vrai yt-dlp et vrai ffmpeg, sur un flux DASH servi en local (sans YouTube)."""

import functools
import http.server
import json
import re
import subprocess
import threading
import time

import pytest
from fastapi.testclient import TestClient

from flightcase import config, youtube
from flightcase.server import app

pytestmark = pytest.mark.skipif(not config.which("ffmpeg"), reason="ffmpeg absent")
HEADERS = {"X-FlightCase": "1"}
ID = "dQw4w9WgXcQ"


class SlowHandler(http.server.SimpleHTTPRequestHandler):
    delay = 0.0

    def do_GET(self):
        time.sleep(self.delay)
        super().do_GET()

    def log_message(self, *_):
        pass


@pytest.fixture(scope="session")
def stream(tmp_path_factory):
    folder = tmp_path_factory.mktemp("dash")
    subprocess.run([config.which("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1280x720:d=4:r=24",
                    "-f", "lavfi", "-i", "sine=d=4",
                    "-map", "0:v", "-map", "0:v", "-map", "0:v", "-map", "1:a", "-map", "1:a",
                    "-c:v:0", "libx264", "-c:v:1", "libx264", "-s:v:1", "640x360", "-c:v:2", "libvpx-vp9",
                    "-deadline", "realtime", "-cpu-used", "8", "-pix_fmt", "yuv420p", "-g", "24",
                    "-c:a:0", "aac", "-c:a:1", "libopus", "-seg_duration", "1", "-dash_segment_type", "auto",
                    "-f", "dash", "video.mpd"], cwd=folder, check=True)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(SlowHandler, directory=folder))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/video.mpd"
    server.shutdown()


@pytest.fixture
def client(stream, monkeypatch):
    monkeypatch.setattr(youtube, "video_url", lambda _: stream)
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    SlowHandler.delay = 0
    with TestClient(app, base_url="http://127.0.0.1", headers=HEADERS) as c:
        c.post("/api/jobs/clear")
        yield c


def start(client, **options):
    body = {"items": [{"id": ID, "title": "Essai"}], **options}
    assert client.post("/api/jobs", json=body).status_code == 200


def wait(client, statuses, timeout=90):
    end = time.time() + timeout
    while time.time() < end:
        job = client.get("/api/jobs").json()[0]
        if job["status"] in statuses:
            return job
        time.sleep(0.05)
    raise AssertionError(job)


def probe(path):
    out = subprocess.run([config.which("ffprobe"), "-v", "error", "-show_streams", "-show_format", "-of", "json", path],
                         capture_output=True, text=True, check=True).stdout
    data = json.loads(out)
    return data["format"]["format_name"], [s["codec_name"] for s in data["streams"]], data["streams"]


@pytest.mark.parametrize("options, container, codecs", [
    ({"format": "mp4", "res": 720}, "mp4", ["h264", "aac"]),
    ({"format": "mp4", "res": 360}, "mp4", ["h264", "aac"]),
    ({"format": "mkv", "res": 720}, "matroska", ["vp9", "opus"]),
    ({"format": "webm"}, "matroska,webm", ["vp9", "opus"]),
    ({"format": "mp4", "res": 1440, "convert_h264": True}, "mp4", ["h264", "aac"]),
    ({"format": "mp3", "bitrate": 320}, "mp3", ["mp3"]),
    ({"format": "m4a"}, "mp4", ["aac"]),
    ({"format": "opus"}, "ogg", ["opus"]),
    ({"format": "flac"}, "flac", ["flac"]),
    ({"format": "wav"}, "wav", ["pcm_s16le"]),
])
def test_formats(client, options, container, codecs):
    start(client, **options)
    job = wait(client, {"done", "error"})
    assert job["status"] == "done", job["error"]
    assert job["progress"] == 1 and job["size"] > 0
    name, found, streams = probe(job["path"])
    assert container in name and found == codecs
    if options.get("res") == 360:
        assert streams[0]["height"] == 360 and job["path"].endswith("(360p).mp4")


def test_same_download_twice_keeps_both(client):
    start(client, format="m4a")
    first = wait(client, {"done"})["path"]
    start(client, format="m4a")
    assert wait(client, {"done"})["path"] != first


def test_cancel_leaves_nothing(client):
    before = set(config.DOWNLOAD_DIR.glob("*"))
    SlowHandler.delay = 1
    start(client, format="mp4", res=720)
    job = wait(client, {"running"})
    client.post(f"/api/jobs/{job['id']}/cancel")
    time.sleep(1)
    assert client.get("/api/jobs").json()[0]["status"] == "canceled"
    assert set(config.DOWNLOAD_DIR.glob("*")) == before


def test_failure_then_retry(client, monkeypatch, stream):
    monkeypatch.setattr(youtube, "video_url", lambda _: stream + ".absent")
    start(client, format="mp4")
    job = wait(client, {"error", "done"})
    assert job["status"] == "error" and job["error"]
    monkeypatch.setattr(youtube, "video_url", lambda _: stream)
    client.post(f"/api/jobs/{job['id']}/retry")
    assert wait(client, {"error", "done"})["status"] == "done"


def test_other_sites_are_refused(client):
    assert client.post("/api/jobs/clear", headers={"X-FlightCase": ""}).status_code == 403
    assert client.get("/api/status", headers={"Host": "evil.test"}).status_code == 400


def test_analyze_error_is_readable(client):
    answer = client.post("/api/analyze", json={"url": "https://vimeo.com/1"})
    assert answer.status_code == 400 and "YouTube" in answer.json()["error"]


def test_page_and_its_files_are_served(client):
    page = client.get("/")
    assert page.status_code == 200
    files = re.findall(r'(?:src|href)="([^"]+)"', page.text)
    assert len(files) >= 5
    for file in files:
        assert client.get(f"/{file}").status_code == 200, file
