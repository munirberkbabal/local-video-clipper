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

    def fake_create(url, kind, quality=None):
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

