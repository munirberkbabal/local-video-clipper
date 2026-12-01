from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.downloader import DownloadError, DownloadManager, Job, validate_youtube_url
from app.main import app


@pytest.mark.parametrize(
    "url",
    [
        "https://youtube.com/watch?v=abc",
        "https://www.youtube.com/shorts/abc",
        "https://youtu.be/abc",
        "https://music.youtube.com/watch?v=abc",
    ],
)
def test_accepts_official_youtube_urls(url):
    assert validate_youtube_url(url) == url


@pytest.mark.parametrize(
    "url",
    [
        "http://youtube.com/watch?v=abc",
        "https://youtube.com.evil.example/watch?v=abc",
        "https://example.com/watch?v=abc",
        "https://instagram.com/reel/abc",
        "file:///etc/passwd",
        "not-a-url",
    ],
)
def test_rejects_unsafe_urls(url):
    with pytest.raises(DownloadError):
        validate_youtube_url(url)


def test_manager_cannot_escape_download_directory(tmp_path: Path):
    manager = DownloadManager(tmp_path)
    outside_file = tmp_path.parent / "escape.mp3"
    outside_file.write_bytes(b"not-a-real-mp3")
    manager._jobs["job"] = Job(
        id="job",
        kind="audio",
        status="complete",
        filename="../escape.mp3",
    )

    assert manager.file_path("job") is None


def test_completed_jobs_survive_manager_restart(tmp_path: Path):
    manager = DownloadManager(tmp_path)
    folder = tmp_path / "job1"
    folder.mkdir()
    (folder / "song [abc].mp3").write_bytes(b"audio")
    manager._jobs["job1"] = Job(id="job1", kind="audio")
    manager._update("job1", status="downloading")
    manager._update("job1", status="complete", progress=100.0, filename="song [abc].mp3")

    restarted = DownloadManager(tmp_path)

    job = restarted.get("job1")
    assert job is not None
    assert job.status == "complete"
    assert restarted.file_path("job1") == (folder / "song [abc].mp3").resolve()


def test_incomplete_job_with_file_is_recovered_on_restart(tmp_path: Path):
    manager = DownloadManager(tmp_path)
    folder = tmp_path / "job2"
    folder.mkdir()
    (folder / "song.mp3").write_bytes(b"audio")
    manager._jobs["job2"] = Job(id="job2", kind="audio")
    manager._update("job2", status="downloading", progress=42.0)

    restarted = DownloadManager(tmp_path)

    job = restarted.get("job2")
    assert job is not None
    assert job.status == "complete"
    assert restarted.file_path("job2") is not None


def test_incomplete_job_without_file_becomes_error_on_restart(tmp_path: Path):
    manager = DownloadManager(tmp_path)
    manager._jobs["job3"] = Job(id="job3", kind="audio")
    manager._update("job3", status="downloading", progress=10.0)

    restarted = DownloadManager(tmp_path)

    job = restarted.get("job3")
    assert job is not None
    assert job.status == "error"
    assert restarted.file_path("job3") is None


def test_file_path_falls_back_to_disk_when_name_missing(tmp_path: Path):
    manager = DownloadManager(tmp_path)
    folder = tmp_path / "job4"
    folder.mkdir()
    (folder / "late.mp3").write_bytes(b"audio")
    manager._jobs["job4"] = Job(id="job4", kind="audio", status="complete")

    assert manager.file_path("job4") == (folder / "late.mp3").resolve()


def test_detect_js_runtimes(monkeypatch):
    import app.downloader as downloader

    monkeypatch.setattr(
        downloader.shutil,
        "which",
        lambda name: "/usr/bin/node" if name == "node" else None,
    )
    assert downloader.detect_js_runtimes() == {"node": {}}


def test_detect_js_runtimes_none(monkeypatch):
    import app.downloader as downloader

    monkeypatch.setattr(downloader.shutil, "which", lambda name: None)
    assert downloader.detect_js_runtimes() == {}


def test_apply_js_runtimes_sets_option(monkeypatch):
    import app.downloader as downloader

    monkeypatch.setattr(
        downloader.shutil,
        "which",
        lambda name: "/usr/bin/deno" if name == "deno" else None,
    )
    options = {}
    downloader.apply_js_runtimes(options)
    assert options["js_runtimes"] == {"deno": {}}


def test_apply_js_runtimes_skipped_when_unavailable(monkeypatch):
    import app.downloader as downloader

    monkeypatch.setattr(downloader.shutil, "which", lambda name: None)
    options = {}
    downloader.apply_js_runtimes(options)
    assert "js_runtimes" not in options


def test_apply_player_clients_sets_option():
    import app.downloader as downloader

    options = {}
    downloader.apply_player_clients(options)
    assert options["extractor_args"]["youtube"]["player_client"] == list(
        downloader.YOUTUBE_PLAYER_CLIENTS
    )


def test_batch_rejects_empty_list():
    client = TestClient(app)
    response = client.post("/api/batch", json={"urls": [], "kind": "audio"})
    assert response.status_code == 422


def test_batch_rejects_more_than_ten():
    client = TestClient(app)
    urls = [f"https://youtu.be/abc{i}" for i in range(11)]
    response = client.post("/api/batch", json={"urls": urls, "kind": "audio"})
    assert response.status_code == 422


def test_batch_rejects_non_youtube_url():
    client = TestClient(app)
    response = client.post("/api/batch", json={"urls": ["https://example.com/v"], "kind": "audio"})
    assert response.status_code == 400


def test_batch_accepts_up_to_ten(monkeypatch):
    import app.main as main

    created = []

    def fake_create(url, kind, quality=None, start=None, end=None):
        job = Job(id=f"job{len(created)}", kind=kind, quality=quality or "")
        created.append((url, kind, quality))
        return job

    monkeypatch.setattr(main.manager, "create", fake_create)
    client = TestClient(main.app)
    urls = [f"https://youtu.be/abc{i}" for i in range(10)]
    response = client.post("/api/batch", json={"urls": urls, "kind": "audio", "quality": "320"})

    assert response.status_code == 202
    body = response.json()
    assert len(body["jobs"]) == 10
    assert [entry[0] for entry in created] == urls
    assert all(entry[1] == "audio" for entry in created)
    assert all(entry[2] == "320" for entry in created)


def test_normalize_quality():
    from app.downloader import normalize_quality

    assert normalize_quality("audio", None) == "192"
    assert normalize_quality("audio", "320") == "320"
    assert normalize_quality("audio", "999") == "192"
    assert normalize_quality("video", None) == "1080"
    assert normalize_quality("video", "720") == "720"
    assert normalize_quality("video", "abc") == "1080"


def test_cors_allows_youtube_origin():
    client = TestClient(app)
    response = client.post(
        "/api/info",
        json={"url": "https://example.com/video"},
        headers={"Origin": "https://www.youtube.com"},
    )
    assert response.headers.get("access-control-allow-origin") == "https://www.youtube.com"


def test_home_page_has_security_headers():
    client = TestClient(app)
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]


def test_api_rejects_non_youtube_url():
    client = TestClient(app)
    response = client.post("/api/info", json={"url": "https://example.com/video"})
    assert response.status_code == 400
    assert "YouTube" in response.json()["detail"]



# --- Kesit (klip) indirme ----------------------------------------------------


def test_normalize_clip_without_range_is_full_video():
    from app.downloader import normalize_clip

    assert normalize_clip(None, None) == (None, None)
    assert normalize_clip(0, None) == (None, None)
    assert normalize_clip("", "") == (None, None)


def test_normalize_clip_valid_ranges():
    from app.downloader import normalize_clip

    assert normalize_clip(12, 30) == (12.0, 30.0)
    assert normalize_clip(None, 30) == (0.0, 30.0)
    assert normalize_clip(45.5, None) == (45.5, None)
    assert normalize_clip("1.25", "3") == (1.25, 3.0)


@pytest.mark.parametrize(
    "start,end",
    [
        (10, 10),  # sıfır uzunluk
        (10, 10.5),  # 1 saniyeden kısa
        (30, 10),  # bitiş başlangıçtan önce
        (-1, 10),
        (0, -5),
        ("abc", 10),
        (True, 10),
        (float("nan"), 10),
        (0, 10**9),
    ],
)
def test_normalize_clip_rejects_invalid_ranges(start, end):
    from app.downloader import normalize_clip

    with pytest.raises(DownloadError):
        normalize_clip(start, end)


def test_format_clip_label_is_filename_safe():
    from app.downloader import format_clip_label

    assert format_clip_label(0) == "0s"
    assert format_clip_label(5) == "5s"
    assert format_clip_label(11.5) == "11.5s"
    assert format_clip_label(65) == "1m05s"
    assert format_clip_label(3723) == "1h02m03s"
    assert format_clip_label(65.5) == "1m05.5s"
    for label in ("0s", format_clip_label(3723.4)):
        assert not set(label) & set('<>:"/\\|?*')


def test_clip_range_yields_section_and_checks_duration():
    from app.downloader import ClipRange

    assert list(ClipRange(5, 12)({"duration": 60}, None)) == [{"start_time": 5, "end_time": 12}]
    assert list(ClipRange(5, None)({"duration": 60}, None)) == [
        {"start_time": 5, "end_time": float("inf")}
    ]
    with pytest.raises(DownloadError):
        list(ClipRange(90, None)({"duration": 60}, None))


def test_clip_job_options_use_download_ranges(tmp_path: Path):
    from app.downloader import ClipRange

    manager = DownloadManager(tmp_path)
    video = Job(id="v", kind="video", quality="720", start=5.0, end=65.0)
    options = manager._options(video, tmp_path)
    assert isinstance(options["download_ranges"], ClipRange)
    assert options["force_keyframes_at_cuts"] is True
    assert "(kesit 5s-1m05s)" in options["outtmpl"]

    audio = Job(id="a", kind="audio", quality="192", start=0.0, end=30.0)
    audio_options = manager._options(audio, tmp_path)
    assert isinstance(audio_options["download_ranges"], ClipRange)
    assert "force_keyframes_at_cuts" not in audio_options
    assert "(kesit 0s-30s)" in audio_options["outtmpl"]

    full = Job(id="f", kind="video", quality="720")
    full_options = manager._options(full, tmp_path)
    assert "download_ranges" not in full_options
    assert "kesit" not in full_options["outtmpl"]


def test_clip_fields_survive_restart(tmp_path: Path):
    manager = DownloadManager(tmp_path)
    folder = tmp_path / "clip1"
    folder.mkdir()
    (folder / "song (kesit 5s-10s).mp3").write_bytes(b"audio")
    manager._jobs["clip1"] = Job(id="clip1", kind="audio", start=5.0, end=10.0)
    manager._update("clip1", status="complete", progress=100.0, filename="song (kesit 5s-10s).mp3")

    job = DownloadManager(tmp_path).get("clip1")
    assert job is not None
    assert (job.start, job.end, job.is_clip) == (5.0, 10.0, True)
    assert job.public()["is_clip"] is True


def test_download_endpoint_passes_clip(monkeypatch):
    import app.main as main

    calls = []

    def fake_create(url, kind, quality=None, start=None, end=None):
        calls.append((url, kind, quality, start, end))
        return Job(id="job", kind=kind, start=start, end=end)

    monkeypatch.setattr(main.manager, "create", fake_create)
    client = TestClient(main.app)
    response = client.post(
        "/api/download",
        json={"url": "https://youtu.be/abc", "kind": "video", "quality": "720", "start": 12, "end": 30.5},
    )
    assert response.status_code == 202
    assert calls == [("https://youtu.be/abc", "video", "720", 12, 30.5)]
    assert response.json()["is_clip"] is True


def test_download_endpoint_rejects_bad_clip():
    client = TestClient(app)
    response = client.post(
        "/api/download",
        json={"url": "https://youtu.be/abc", "kind": "audio", "start": 30, "end": 10},
    )
    assert response.status_code == 400
    assert "Bitiş" in response.json()["detail"]


def test_batch_passes_clips_in_order(monkeypatch):
    import app.main as main

    calls = []

    def fake_create(url, kind, quality=None, start=None, end=None):
        calls.append((url, start, end))
        return Job(id=f"job{len(calls)}", kind=kind)

    monkeypatch.setattr(main.manager, "create", fake_create)
    client = TestClient(main.app)
    response = client.post(
        "/api/batch",
        json={
            "urls": ["https://youtu.be/a", "https://youtu.be/b"],
            "kind": "audio",
            "clips": [{"start": 5, "end": 20}, None],
        },
    )
    assert response.status_code == 202
    assert calls == [("https://youtu.be/a", 5, 20), ("https://youtu.be/b", None, None)]


def test_batch_rejects_mismatched_or_invalid_clips(monkeypatch):
    import app.main as main

    monkeypatch.setattr(main.manager, "create", lambda *args, **kwargs: pytest.fail("başlatılmamalı"))
    client = TestClient(main.app)
    mismatched = client.post(
        "/api/batch",
        json={"urls": ["https://youtu.be/a", "https://youtu.be/b"], "kind": "audio", "clips": [None]},
    )
    assert mismatched.status_code == 400

    invalid = client.post(
        "/api/batch",
        json={
            "urls": ["https://youtu.be/a", "https://youtu.be/b"],
            "kind": "audio",
            "clips": [None, {"start": 50, "end": 50.2}],
        },
    )
    assert invalid.status_code == 400
    assert invalid.json()["detail"].startswith("2. bağlantı")


def test_csp_allows_self_media_preview():
    client = TestClient(app)
    response = client.get("/")
    csp = response.headers["content-security-policy"]
    assert "media-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp


def test_preview_rejects_non_youtube_url():
    client = TestClient(app)
    response = client.get("/api/preview", params={"url": "https://example.com/video"})
    assert response.status_code == 400
    assert "YouTube" in response.json()["detail"]


def test_preview_streams_partial_range(monkeypatch):
    import io

    import app.main as main

    monkeypatch.setattr(
        main,
        "get_preview_stream",
        lambda url, force_refresh=False: {
            "url": "https://googlevideo.example/video",
            "headers": {"User-Agent": "test"},
            "content_type": "video/mp4",
        },
    )

    class FakeUpstream:
        status = 206
        headers = {
            "Content-Type": "video/mp4",
            "Content-Length": "4",
            "Content-Range": "bytes 0-3/10",
        }

        def __init__(self):
            self._buf = io.BytesIO(b"moov")
            self.closed = False

        def read(self, size=-1):
            return self._buf.read(size)

        def close(self):
            self.closed = True

    seen_ranges = []

    def fake_urlopen(req, timeout=20):
        seen_ranges.append(req.get_header("Range"))
        return FakeUpstream()

    monkeypatch.setattr(main, "urlopen", fake_urlopen)
    client = TestClient(main.app)
    response = client.get(
        "/api/preview",
        params={"url": "https://youtu.be/abc"},
        headers={"Range": "bytes=0-3"},
    )
    assert response.status_code == 206
    assert response.content == b"moov"
    assert response.headers["accept-ranges"] == "bytes"
    assert response.headers["content-range"] == "bytes 0-3/10"
    assert seen_ranges == ["bytes=0-3"]
