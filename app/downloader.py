from __future__ import annotations

import json
import shutil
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

# yt-dlp, YouTube'un imza/nsig doğrulamasını çözmek için bir JavaScript çalışma
# zamanına ihtiyaç duyar ve varsayılan olarak yalnızca Deno'yu arar. Node gibi
# başka bir çalışma zamanı etkinleştirilmezse bazı videoların indirme bağlantısı
# 403 verir. Bu yüzden sistemde bulunan çalışma zamanlarını otomatik algılarız.
JS_RUNTIME_EXECUTABLES: dict[str, tuple[str, ...]] = {
    "deno": ("deno",),
    "node": ("node", "nodejs"),
    "bun": ("bun",),
    "quickjs": ("qjs", "quickjs"),
}

# yt-dlp'nin varsayılan istemcisi (android_vr) bazı ağlarda video verisi
# indirilirken 403 döndürebiliyor. Bu yüzden doğrudan medya indirmede güvenilir
# olan istemcileri öncelik sırasıyla kullanırız.
YOUTUBE_PLAYER_CLIENTS = ("android", "web_embedded", "mweb")

# Aynı anda çalışacak en fazla indirme sayısı. Toplu indirmede YouTube'u aşırı
# yüklememek ve 403 almamak için diğer görevler kuyrukta bekler.
MAX_CONCURRENT_DOWNLOADS = 3


def detect_js_runtimes() -> dict[str, dict[str, Any]]:
    runtimes: dict[str, dict[str, Any]] = {}
    for runtime, executables in JS_RUNTIME_EXECUTABLES.items():
        if any(shutil.which(executable) for executable in executables):
            runtimes[runtime] = {}
    return runtimes


def apply_js_runtimes(options: dict[str, Any]) -> None:
    runtimes = detect_js_runtimes()
    if runtimes:
        options["js_runtimes"] = runtimes


def apply_player_clients(options: dict[str, Any]) -> None:
    extractor_args = options.setdefault("extractor_args", {})
    youtube_args = extractor_args.setdefault("youtube", {})
    youtube_args["player_client"] = list(YOUTUBE_PLAYER_CLIENTS)


AUDIO_QUALITIES = ("128", "192", "320")
VIDEO_QUALITIES = ("360", "480", "720", "1080")
DEFAULT_AUDIO_QUALITY = "192"
DEFAULT_VIDEO_QUALITY = "1080"


def normalize_quality(kind: DownloadKind, quality: str | None) -> str:
    value = str(quality) if quality is not None else ""
    if kind == "audio":
        return value if value in AUDIO_QUALITIES else DEFAULT_AUDIO_QUALITY
    return value if value in VIDEO_QUALITIES else DEFAULT_VIDEO_QUALITY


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
    apply_js_runtimes(options)
    apply_player_clients(options)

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
    quality: str = ""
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
        self._semaphore = threading.Semaphore(MAX_CONCURRENT_DOWNLOADS)
        self._state_file = self.download_root / "jobs.json"
        self._load_jobs()

    def create(self, url: str, kind: DownloadKind, quality: str | None = None) -> Job:
        safe_url = validate_youtube_url(url)
        if kind not in ("audio", "video"):
            raise DownloadError("Geçersiz indirme biçimi.")

        job = Job(id=uuid.uuid4().hex, kind=kind, quality=normalize_quality(kind, quality))
        with self._lock:
            self._jobs[job.id] = job
        self._persist()
        threading.Thread(target=self._run, args=(job.id, safe_url), daemon=True).start()
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def _job_dir(self, job_id: str) -> Path | None:
        folder = (self.download_root / job_id).resolve()
        if folder.parent != self.download_root or not folder.is_dir():
            return None
        return folder

    def _find_file(self, job_id: str) -> Path | None:
        folder = self._job_dir(job_id)
        if not folder:
            return None
        candidates = [
            path
            for path in folder.iterdir()
            if path.is_file() and path.suffix.lower() not in IGNORED_SUFFIXES
        ]
        if not candidates:
            return None
        return max(candidates, key=lambda path: path.stat().st_size)

    def file_path(self, job_id: str) -> Path | None:
        job = self.get(job_id)
        if not job or job.status != "complete":
            return None
        if job.filename:
            candidate = (self.download_root / job.id / job.filename).resolve()
            folder = self._job_dir(job.id)
            if folder and candidate.parent == folder and candidate.is_file():
                return candidate
        # Görev kaydı eksik olsa bile diskteki hazır dosyayı bul.
        return self._find_file(job.id)

    def _update(self, job_id: str, **changes: Any) -> None:
        status_changed = False
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            previous_status = job.status
            for key, value in changes.items():
                setattr(job, key, value)
            status_changed = job.status != previous_status
        if status_changed:
            self._persist()

    def _persist(self) -> None:
        with self._lock:
            payload = {"jobs": [asdict(job) for job in self._jobs.values()]}
        temp_file = self._state_file.with_name(self._state_file.name + ".tmp")
        try:
            temp_file.write_text(
                json.dumps(payload, ensure_ascii=False),
                encoding="utf-8",
            )
            temp_file.replace(self._state_file)
        except OSError:
            pass

    def _load_jobs(self) -> None:
        if not self._state_file.is_file():
            return
        try:
            payload = json.loads(self._state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return

        fields = set(Job.__dataclass_fields__)
        for raw in payload.get("jobs", []):
            if not isinstance(raw, dict) or "id" not in raw:
                continue
            data = {key: value for key, value in raw.items() if key in fields}
            try:
                job = Job(**data)
            except TypeError:
                continue
            if job.status not in ("complete", "error"):
                existing = self._find_file(job.id)
                if existing:
                    job.status = "complete"
                    job.progress = 100.0
                    job.filename = existing.name
                    job.error = ""
                else:
                    job.status = "error"
                    job.error = "Sunucu yeniden başlatıldı; indirme tamamlanamadı."
            self._jobs[job.id] = job

    def _progress_hook(self, job_id: str, data: dict[str, Any]) -> None:
        status = data.get("status")
        if status == "downloading":
            downloaded = int(data.get("downloaded_bytes") or 0)
            total = int(data.get("total_bytes") or data.get("total_bytes_estimate") or 0)
            progress = min(99.0, downloaded * 100 / total) if total else 0.0
            changes: dict[str, Any] = {
                "status": "downloading",
                "progress": round(progress, 1),
                "downloaded_bytes": downloaded,
                "total_bytes": total,
                "speed": data.get("speed"),
                "eta": data.get("eta"),
            }
            title = (data.get("info_dict") or {}).get("title")
            if title:
                changes["title"] = str(title)
            self._update(job_id, **changes)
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
        apply_js_runtimes(options)
        apply_player_clients(options)

        cookies_path = PROJECT_ROOT / "cookies.txt"
        if cookies_path.is_file():
            options["cookiefile"] = str(cookies_path)

        if job.kind == "audio":
            audio_quality = job.quality or DEFAULT_AUDIO_QUALITY
            options.update(
                {
                    "format": "bestaudio/best",
                    "postprocessors": [
                        {
                            "key": "FFmpegExtractAudio",
                            "preferredcodec": "mp3",
                            "preferredquality": audio_quality,
                        }
                    ],
                }
            )
        else:
            height = job.quality or DEFAULT_VIDEO_QUALITY
            options.update(
                {
                    "format": (
                        f"bestvideo[height<={height}][ext=mp4]+bestaudio[ext=m4a]/"
                        f"best[height<={height}][ext=mp4]/best[height<={height}]"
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
            with self._semaphore:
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

