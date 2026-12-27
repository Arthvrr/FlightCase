import pytest

from flightcase import youtube
from flightcase.jobs import Progress, unique_path
from flightcase.youtube import FlightCaseError, Link, Options, parse_link

ID = "dQw4w9WgXcQ"


@pytest.mark.parametrize("url", [
    f"https://www.youtube.com/watch?v={ID}", f"youtube.com/watch?v={ID}&t=42s", f"https://youtu.be/{ID}?si=abc",
    f"https://m.youtube.com/shorts/{ID}", f"https://www.youtube.com/live/{ID}", f"  https://music.youtube.com/watch?v={ID} ",
    f"https://www.youtube.com/watch?v={ID}&list=RD{ID}",
])
def test_video_links(url):
    assert parse_link(url) == Link(video=ID)


def test_playlist_links():
    assert parse_link("https://www.youtube.com/playlist?list=PL123abc") == Link(playlist="PL123abc")
    assert parse_link(f"https://www.youtube.com/watch?v={ID}&list=PL123abc") == Link(ID, "PL123abc")


@pytest.mark.parametrize("url", [
    "", "bonjour", "https://vimeo.com/1", "https://youtube.com.evil.test/watch?v=" + ID, "https://youtube.com/@chaine",
    "https://youtube.com/watch?v=--exec=rm", "file:///etc/passwd", "http://[",
])
def test_rejected_links(url):
    with pytest.raises(FlightCaseError):
        parse_link(url)


def fmt(ext, w, h, vcodec, size, note="", fps=30):
    return dict(ext=ext, width=w, height=h, vcodec=vcodec, acodec="none", filesize=size, format_note=note, fps=fps)


def test_qualities():
    info = {"duration": 60, "formats": [
        fmt("mp4", 1920, 800, "avc1.64", 100, "1080p"), fmt("webm", 1920, 800, "vp9", 60, "1080p"),
        fmt("mp4", 3840, 1600, "av01.0", 300, "2160p"), fmt("webm", 3840, 1600, "vp9", 400, "2160p"),
        dict(ext="m4a", vcodec="none", acodec="mp4a.40.2", filesize=10, abr=128),
        dict(ext="webm", vcodec="none", acodec="opus", filesize=12, abr=140),
        dict(ext="mhtml", vcodec="none", acodec="none", width=48, height=27),
    ]}
    top, hd = youtube.summarize_qualities(info)
    assert (top["label"], top["res"], hd["label"], hd["res"]) == (2160, 1600, 1080, 800)
    assert top["files"]["mp4"] == {"size": 310, "h264": False}
    assert hd["files"]["mp4"] == {"size": 110, "h264": True}
    assert hd["files"]["webm"]["size"] == 72


def test_vertical_video_uses_short_side():
    info = {"formats": [fmt("mp4", 1080, 1920, "avc1", 5, "1080p")]}
    assert youtube.summarize_qualities(info)[0]["res"] == 1080


def test_subtitles_keep_only_spoken_auto_language():
    info = {"subtitles": {"fr": [{"name": "Français"}], "live_chat": [{}]},
            "automatic_captions": {"en-orig": [{"name": "English (Original)"}], "de": [{"name": "German"}]}}
    assert [s["code"] for s in youtube.summarize_subtitles(info)] == ["fr", "en-orig"]


def test_progress_is_weighted_by_size():
    p = Progress()
    p.start([90, 10])
    assert p.update({"status": "downloading", "downloaded_bytes": 45, "total_bytes": 90}) == pytest.approx(0.45)
    assert p.update({"status": "finished"}) == pytest.approx(0.9)
    assert p.update({"status": "finished"}) == pytest.approx(1.0)
    assert p.update({"status": "finished"}) is None


def test_unique_path(tmp_path):
    (tmp_path / "a.mp4").touch()
    assert unique_path(tmp_path, "a", ".mp4").name == "a 2.mp4"


def test_errors_are_readable():
    assert "privée" in youtube.explain("ERROR: [youtube] x: Private video. Sign in")
    assert youtube.explain("ERROR: [youtube] x: Bizarre").endswith("Bizarre")


def test_command_ends_options_before_url():
    command = youtube.download_command("URL", Options("mp3", bitrate=320), "/tmp")
    assert command[-2:] == ["--", "URL"] and "320K" in command
