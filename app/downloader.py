from __future__ import annotations

import json
import shutil
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

import imageio_ffmpeg
import yt_dlp
from yt_dlp.postprocessor.ffmpeg import FFmpegPostProcessor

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


# --- Kesit (klip) indirme ----------------------------------------------------
# Kullanıcı videonun yalnızca bir bölümünü indirmek isteyebilir. Başlangıç ve
# bitiş saniye cinsinden tutulur; yt-dlp bu aralığı FFmpeg ile doğrudan
# YouTube'dan keserek indirir (tüm video indirilmez).

MIN_CLIP_SECONDS = 1.0
MAX_CLIP_TIMESTAMP = 24 * 3600.0


def normalize_clip(start: Any, end: Any) -> tuple[float | None, float | None]:
    """Kesit aralığını doğrular ve (başlangıç, bitiş) olarak döndürür.

    Kesit yoksa (None, None) döner. Bitiş None ise videonun sonuna kadar
    indirilir.
    """

    def to_seconds(value: Any, label: str) -> float | None:
        if value is None or value == "":
            return None
        if isinstance(value, bool):
            raise DownloadError(f"Geçersiz {label} zamanı.")
        try:
            seconds = float(value)
        except (TypeError, ValueError) as exc:
            raise DownloadError(f"Geçersiz {label} zamanı.") from exc
        if seconds != seconds or seconds < 0 or seconds > MAX_CLIP_TIMESTAMP:
            raise DownloadError(f"Geçersiz {label} zamanı.")
        return round(seconds, 3)

    start_value = to_seconds(start, "başlangıç") or 0.0
    end_value = to_seconds(end, "bitiş")

    if end_value is not None and end_value - start_value < MIN_CLIP_SECONDS:
        raise DownloadError("Bitiş zamanı, başlangıçtan en az 1 saniye sonra olmalı.")
    if start_value == 0 and end_value is None:
        return None, None
    return start_value, end_value


def format_clip_label(seconds: float) -> str:
    """Dosya adında kullanılacak, Windows'ta geçerli zaman etiketi (ör. 1m05s)."""
    total = round(seconds, 1)
    whole = int(total)
    fraction = round(total - whole, 1)
    hours, remainder = divmod(whole, 3600)
    minutes, secs = divmod(remainder, 60)
    sec_text = f"{secs + fraction:04.1f}" if fraction else f"{secs:02d}"
    if hours:
        return f"{hours}h{minutes:02d}m{sec_text}s"
    if minutes:
        return f"{minutes}m{sec_text}s"
    return f"{secs + fraction:g}s"


class ClipRange:
    """yt-dlp ``download_ranges`` geri çağrısı: tek bir zaman aralığı üretir."""

    def __init__(self, start: float, end: float | None):
        self.start = start
        self.end = end

    def __call__(self, info_dict: dict[str, Any], ydl: Any):
        duration = info_dict.get("duration")
        if isinstance(duration, (int, float)) and duration > 0 and self.start >= duration:
            raise DownloadError(
                f"Başlangıç zamanı ({_format_duration(self.start)}) video süresini "
                f"({_format_duration(duration)}) aşıyor."
            )
        yield {
            "start_time": self.start,
            "end_time": self.end if self.end is not None else float("inf"),
        }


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


# Önizleme akışı önbelleği: HTML5 <video> tarayıcıda sarma (Range) istekleri
# gönderdiğinde her seferinde yt-dlp çalıştırmamak için çözülen URL kısa süre saklanır.
PREVIEW_CACHE_TTL = 15 * 60
PREVIEW_CACHE_MAX = 40
_preview_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_preview_lock = threading.Lock()


def get_preview_stream(url: str, *, force_refresh: bool = False) -> dict[str, Any]:
    """Kesit önizlemesi için düşük çözünürlüklü tek parça (ses+görüntü) akış URL'sini çözer."""
    safe_url = validate_youtube_url(url)
    now = time.monotonic()

    if not force_refresh:
        with _preview_lock:
            cached = _preview_cache.get(safe_url)
            if cached and cached[0] > now:
                return cached[1]

    options: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "skip_download": True,
        "socket_timeout": 20,
        # Format 18 (360p MP4, ses+görüntü) tarayıcıda doğrudan ve hızlı sarılır.
        "format": (
            "18/best[height<=480][ext=mp4][acodec!=none][vcodec!=none]/"
            "best[ext=mp4][acodec!=none][vcodec!=none]/best[acodec!=none][vcodec!=none]"
        ),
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
        raise DownloadError(f"Önizleme akışı alınamadı: {_clean_error_message(exc)}") from exc

    if not info:
        raise DownloadError("Önizleme akışı bulunamadı.")

    if info.get("_type") == "playlist":
        entries = list(info.get("entries", []))
        if entries and entries[0]:
            info = entries[0]
        else:
            raise DownloadError("Oynatma listesi boş veya önizleme alınamadı.")

    stream_url = info.get("url")
    if not stream_url:
        raise DownloadError("Bu video için doğrudan önizleme akışı bulunamadı.")

    ext = str(info.get("ext") or "mp4").lower()
    content_type = "video/webm" if ext == "webm" else "video/mp4"
    result = {
        "url": str(stream_url),
        "headers": dict(info.get("http_headers") or {}),
        "content_type": content_type,
    }

    with _preview_lock:
        if len(_preview_cache) >= PREVIEW_CACHE_MAX:
            expired = [key for key, (exp, _) in _preview_cache.items() if exp <= now]
            for key in expired:
                _preview_cache.pop(key, None)
            if len(_preview_cache) >= PREVIEW_CACHE_MAX:
                oldest = min(_preview_cache, key=lambda key: _preview_cache[key][0])
                _preview_cache.pop(oldest, None)
        _preview_cache[safe_url] = (now + PREVIEW_CACHE_TTL, result)

    return result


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
    start: float | None = None
    end: float | None = None

    @property
    def is_clip(self) -> bool:
        return self.start is not None or self.end is not None

    def public(self) -> dict[str, Any]:
        data = asdict(self)
        data["is_clip"] = self.is_clip
        return data


class DownloadManager:
    def __init__(self, download_root: Path):
        self.download_root = download_root.resolve()
        self.download_root.mkdir(parents=True, exist_ok=True)
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._semaphore = threading.Semaphore(MAX_CONCURRENT_DOWNLOADS)
        self._state_file = self.download_root / "jobs.json"
        self._load_jobs()

    def create(
        self,
        url: str,
        kind: DownloadKind,
        quality: str | None = None,
        start: float | None = None,
        end: float | None = None,
    ) -> Job:
        safe_url = validate_youtube_url(url)
        if kind not in ("audio", "video"):
            raise DownloadError("Geçersiz indirme biçimi.")
        clip_start, clip_end = normalize_clip(start, end)

        job = Job(
            id=uuid.uuid4().hex,
            kind=kind,
            quality=normalize_quality(kind, quality),
            start=clip_start,
            end=clip_end,
        )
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
        # Başlığı 120 karakterle sınırla ki [id] ve (kesit ...) eki kesilmesin.
        name_template = "%(title).120s [%(id)s]"
        if job.is_clip:
            start = job.start or 0.0
            end_label = format_clip_label(job.end) if job.end is not None else "son"
            name_template += f" (kesit {format_clip_label(start)}-{end_label})"

        options: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "socket_timeout": 30,
            "retries": 3,
            "fragment_retries": 3,
            "windowsfilenames": True,
            "trim_file_name": 180,
            "paths": {"home": str(target_dir)},
            "outtmpl": f"{name_template}.%(ext)s",
            "ffmpeg_location": imageio_ffmpeg.get_ffmpeg_exe(),
            "progress_hooks": [lambda data: self._progress_hook(job.id, data)],
        }
        apply_js_runtimes(options)
        apply_player_clients(options)

        cookies_path = PROJECT_ROOT / "cookies.txt"
        if cookies_path.is_file():
            options["cookiefile"] = str(cookies_path)

        if job.is_clip:
            # Yalnızca seçilen aralık FFmpeg ile indirilir.
            options["download_ranges"] = ClipRange(job.start or 0.0, job.end)
            if job.kind == "video":
                # Videoda anahtar kare sınırlarına takılmadan tam noktadan kesmek
                # için kesit yeniden kodlanır. Hız için hızlı ön ayar kullanılır.
                options["force_keyframes_at_cuts"] = True
                options["external_downloader_args"] = {
                    "ffmpeg_o": ["-preset", "veryfast", "-crf", "20", "-movflags", "+faststart"],
                }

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
                # yt-dlp, kesit indirmede FFmpeg'in varlığını ffmpeg_location
                # seçeneğine değil bu bağlam değişkenine bakarak denetler
                # (komut satırı aracı da aynısını yapar). Paketli FFmpeg'i
                # bu iş parçacığı için tanıt.
                FFmpegPostProcessor._ffmpeg_location.set(imageio_ffmpeg.get_ffmpeg_exe())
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

