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

