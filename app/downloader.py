from __future__ import annotations

import threading
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

import imageio_ffmpeg
import yt_dlp

DownloadKind = Literal["audio", "video"]

ALLOWED_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
    "youtube-nocookie.com",
    "www.youtube-nocookie.com",
}
PROJECT_ROOT = Path(__file__).resolve().parent.parent
IGNORED_SUFFIXES = {".part", ".ytdl", ".temp"}


class DownloadError(RuntimeError):
    pass


def validate_youtube_url(url: str) -> str:
    value = url.strip()
    try:
        parsed = urlparse(value)
        port = parsed.port
    except ValueError as exc:
        raise DownloadError("Geçersiz bağlantı.") from exc

    hostname = (parsed.hostname or "").lower().rstrip(".")
    if parsed.scheme != "https" or hostname not in ALLOWED_HOSTS or port not in (None, 443):
        raise DownloadError("Yalnızca güvenli YouTube bağlantıları kabul edilir.")
    return value


def _format_duration(seconds: Any) -> str:
    if not isinstance(seconds, (int, float)) or seconds < 0:
        return "Bilinmiyor"
    total = int(seconds)
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def _clean_error_message(exc: Exception) -> str:
    message = str(exc)
    if message.startswith("ERROR: "):
        message = message[7:]
    return message


def get_video_info(url: str) -> dict[str, Any]:
    safe_url = validate_youtube_url(url)
    options = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "skip_download": True,
        "socket_timeout": 20,
    }

    cookies_path = PROJECT_ROOT / "cookies.txt"
    if cookies_path.is_file():
        options["cookiefile"] = str(cookies_path)

    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(safe_url, download=False)
    except yt_dlp.utils.DownloadError as exc:
        raise DownloadError(f"Video bilgileri alınamadı: {_clean_error_message(exc)}") from exc

    if not info:
        raise DownloadError("Video bilgileri bulunamadı.")

    if info.get("_type") == "playlist":
        entries = list(info.get("entries", []))
        if entries and entries[0]:
            info = entries[0]
        else:
            raise DownloadError("Oynatma listesi boş veya video bilgileri alınamadı.")

    duration = info.get("duration")

    return {
        "id": str(info.get("id", "")),
        "title": str(info.get("title") or info.get("description") or "Başlıksız video"),
        "uploader": str(info.get("uploader") or info.get("channel") or info.get("uploader_id") or "Bilinmeyen kanal"),
        "duration": duration,
        "duration_text": _format_duration(duration),
        "thumbnail": str(info.get("thumbnail") or info.get("thumbnails", [{}])[0].get("url") or ""),
    }


@dataclass
class Job:
    id: str
    kind: DownloadKind
    status: Literal["queued", "downloading", "processing", "complete", "error"] = "queued"
    progress: float = 0.0
    title: str = ""
    filename: str = ""
    error: str = ""
    downloaded_bytes: int = 0
    total_bytes: int = 0
    speed: float | None = None
    eta: int | None = None

    def public(self) -> dict[str, Any]:
        return asdict(self)


class DownloadManager:
    def __init__(self, download_root: Path):
        self.download_root = download_root.resolve()
        self.download_root.mkdir(parents=True, exist_ok=True)
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    def create(self, url: str, kind: DownloadKind) -> Job:
        safe_url = validate_youtube_url(url)
        if kind not in ("audio", "video"):
            raise DownloadError("Geçersiz indirme biçimi.")

        job = Job(id=uuid.uuid4().hex, kind=kind)
        with self._lock:
            self._jobs[job.id] = job
        threading.Thread(target=self._run, args=(job.id, safe_url), daemon=True).start()
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def file_path(self, job_id: str) -> Path | None:
        job = self.get(job_id)
        if not job or job.status != "complete" or not job.filename:
            return None
        candidate = (self.download_root / job.id / job.filename).resolve()
        if candidate.parent != (self.download_root / job.id).resolve() or not candidate.is_file():
            return None
        return candidate

    def _update(self, job_id: str, **changes: Any) -> None:
        with self._lock:
            job = self._jobs[job_id]
            for key, value in changes.items():
                setattr(job, key, value)

    def _progress_hook(self, job_id: str, data: dict[str, Any]) -> None:
        status = data.get("status")
        if status == "downloading":
            downloaded = int(data.get("downloaded_bytes") or 0)
            total = int(data.get("total_bytes") or data.get("total_bytes_estimate") or 0)
            progress = min(99.0, downloaded * 100 / total) if total else 0.0
            self._update(
                job_id,
                status="downloading",
                progress=round(progress, 1),
                downloaded_bytes=downloaded,
                total_bytes=total,
                speed=data.get("speed"),
                eta=data.get("eta"),
            )
        elif status == "finished":
            self._update(job_id, status="processing", progress=99.0)

    def _options(self, job: Job, target_dir: Path) -> dict[str, Any]:
        options: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "socket_timeout": 30,
            "retries": 3,
            "fragment_retries": 3,
            "windowsfilenames": True,
            "trim_file_name": 180,
            "outtmpl": str(target_dir / "%(title)s [%(id)s].%(ext)s"),
            "ffmpeg_location": imageio_ffmpeg.get_ffmpeg_exe(),
            "progress_hooks": [lambda data: self._progress_hook(job.id, data)],
        }

        cookies_path = PROJECT_ROOT / "cookies.txt"
        if cookies_path.is_file():
            options["cookiefile"] = str(cookies_path)

        if job.kind == "audio":
            options.update(
                {
                    "format": "bestaudio/best",
                    "postprocessors": [
                        {
                            "key": "FFmpegExtractAudio",
                            "preferredcodec": "mp3",
                            "preferredquality": "192",
                        }
                    ],
                }
            )
        else:
            options.update(
                {
                    "format": (
                        "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/"
                        "best[height<=1080][ext=mp4]/best[height<=1080]"
                    ),
                    "merge_output_format": "mp4",
                }
            )
        return options

    def _run(self, job_id: str, url: str) -> None:
        job = self.get(job_id)
        if not job:
            return
        target_dir = self.download_root / job.id
        target_dir.mkdir(parents=True, exist_ok=True)

        try:
            self._update(job_id, status="downloading")
            with yt_dlp.YoutubeDL(self._options(job, target_dir)) as ydl:
                info = ydl.extract_info(url, download=True)
            
            # If a playlist, get the first entry's info for title
            if info and info.get("_type") == "playlist":
                entries = list(info.get("entries", []))
                if entries and entries[0]:
                    info = entries[0]

            candidates = [
                path
                for path in target_dir.iterdir()
                if path.is_file() and path.suffix.lower() not in IGNORED_SUFFIXES
            ]
            if not candidates:
                raise DownloadError("İndirilen dosya bulunamadı.")
            result = max(candidates, key=lambda path: path.stat().st_size)
            self._update(
                job_id,
                status="complete",
                progress=100.0,
                title=str(info.get("title") or ""),
                filename=result.name,
            )
        except (DownloadError, yt_dlp.utils.DownloadError) as exc:
            self._update(job_id, status="error", error=_clean_error_message(exc))
        except Exception as exc:
            self._update(job_id, status="error", error=f"Beklenmeyen bir hata oluştu: {str(exc)}")

