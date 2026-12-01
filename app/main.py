from __future__ import annotations

from pathlib import Path
from typing import Literal
from urllib.error import HTTPError, URLError
from urllib.request import Request as UrlLibRequest, urlopen

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.downloader import (
    MAX_CLIP_TIMESTAMP,
    DownloadError,
    DownloadManager,
    get_preview_stream,
    get_video_info,
    normalize_clip,
    validate_youtube_url,
)

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
MAX_BATCH_SIZE = 10
manager = DownloadManager(BASE_DIR / "downloads")

app = FastAPI(
    title="YouTube Medya İndirici",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=["127.0.0.1", "localhost", "testserver"],
)
# YouTube sayfalarına eklenen tarayıcı eklentisinin yerel sunucuya erişebilmesi
# için yalnızca YouTube kaynaklarına izin verilir.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://www.youtube.com",
        "https://youtube.com",
        "https://m.youtube.com",
        "https://music.youtube.com",
        "https://www.youtube-nocookie.com",
    ],
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class UrlRequest(BaseModel):
    url: str = Field(min_length=10, max_length=2048)


class ClipSpec(BaseModel):
    """İndirilecek kesit (saniye). Boş bırakılan alanlar videonun başı/sonu demektir."""

    start: float | None = Field(default=None, ge=0, le=MAX_CLIP_TIMESTAMP)
    end: float | None = Field(default=None, ge=0, le=MAX_CLIP_TIMESTAMP)


class DownloadRequest(UrlRequest, ClipSpec):
    kind: Literal["audio", "video"]
    quality: str | None = None


class BatchRequest(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=MAX_BATCH_SIZE)
    kind: Literal["audio", "video"]
    quality: str | None = None
    # urls ile aynı sırada; kesilmeyecek bağlantılar için null.
    clips: list[ClipSpec | None] | None = Field(default=None, max_length=MAX_BATCH_SIZE)


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' https: data:; media-src 'self'; "
        "style-src 'self'; script-src 'self'; connect-src 'self'; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    # Yerel tek kullanıcılı uygulama: tarayıcının eski arayüz dosyalarını
    # önbellekten yükleyip bozuk görünmesini engelle.
    if request.url.path == "/" or request.url.path.startswith("/static"):
        response.headers["Cache-Control"] = "no-store, must-revalidate"
    return response


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.post("/api/info")
def video_info(payload: UrlRequest) -> dict:
    try:
        return get_video_info(payload.url)
    except DownloadError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/preview")
def preview_stream(
    request: Request,
    url: str = Query(min_length=10, max_length=2048),
) -> StreamingResponse:
    """Kesit seçerken gömme engeline takılmadan yerel <video> oynatıcıya Range destekli akış sunar."""
    range_header = request.headers.get("range")

    def open_upstream(force_refresh: bool = False):
        stream = get_preview_stream(url, force_refresh=force_refresh)
        headers = dict(stream["headers"])
        if range_header:
            headers["Range"] = range_header
        req = UrlLibRequest(stream["url"], headers=headers)
        return urlopen(req, timeout=20), stream["content_type"]

    try:
        try:
            upstream, content_type = open_upstream(force_refresh=False)
        except HTTPError as exc:
            # Önbellekteki YouTube bağlantısı süresi dolmuşsa bir kez yenile.
            if exc.code in (403, 410):
                upstream, content_type = open_upstream(force_refresh=True)
            else:
                raise
    except DownloadError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except HTTPError as exc:
        if exc.code == 416:
            raise HTTPException(status_code=416, detail="Geçersiz aralık.") from exc
        raise HTTPException(status_code=502, detail="Önizleme akışı alınamadı.") from exc
    except URLError as exc:
        raise HTTPException(status_code=502, detail="Önizleme akışına bağlanılamadı.") from exc

    status_code = getattr(upstream, "status", 200)
    response_headers: dict[str, str] = {
        "Accept-Ranges": "bytes",
        "Cache-Control": "no-store",
    }
    for header in ("Content-Length", "Content-Range"):
        value = upstream.headers.get(header)
        if value:
            response_headers[header] = value
    upstream_type = upstream.headers.get("Content-Type") or content_type

    def iterate():
        try:
            while True:
                chunk = upstream.read(65536)
                if not chunk:
                    break
                yield chunk
        finally:
            upstream.close()

    return StreamingResponse(
        iterate(),
        status_code=status_code,
        media_type=upstream_type,
        headers=response_headers,
    )


@app.post("/api/download", status_code=202)
def start_download(payload: DownloadRequest) -> dict:
    try:
        job = manager.create(
            payload.url,
            payload.kind,
            payload.quality,
            start=payload.start,
            end=payload.end,
        )
        return job.public()
    except DownloadError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/batch", status_code=202)
def start_batch(payload: BatchRequest) -> dict:
    clips = payload.clips or [None] * len(payload.urls)
    if len(clips) != len(payload.urls):
        raise HTTPException(status_code=400, detail="Kesit listesi bağlantı sayısıyla eşleşmiyor.")

    # Hiçbir görev başlatılmadan önce tüm girdileri doğrula.
    for index, (url, clip) in enumerate(zip(payload.urls, clips), start=1):
        try:
            validate_youtube_url(url)
            if clip:
                normalize_clip(clip.start, clip.end)
        except DownloadError as exc:
            raise HTTPException(status_code=400, detail=f"{index}. bağlantı: {exc}") from exc

    jobs = [
        manager.create(
            url,
            payload.kind,
            payload.quality,
            start=clip.start if clip else None,
            end=clip.end if clip else None,
        )
        for url, clip in zip(payload.urls, clips)
    ]
    return {"jobs": [job.public() for job in jobs]}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str) -> dict:
    job = manager.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="İndirme görevi bulunamadı.")
    return job.public()


@app.get("/api/jobs/{job_id}/file")
def download_file(job_id: str) -> FileResponse:
    path = manager.file_path(job_id)
    if not path:
        raise HTTPException(status_code=404, detail="Dosya henüz hazır değil.")
    return FileResponse(path, filename=path.name, media_type="application/octet-stream")
