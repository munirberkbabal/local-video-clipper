from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.downloader import (
    DownloadError,
    DownloadManager,
    get_video_info,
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


class DownloadRequest(UrlRequest):
    kind: Literal["audio", "video"]
    quality: str | None = None


class BatchRequest(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=MAX_BATCH_SIZE)
    kind: Literal["audio", "video"]
    quality: str | None = None


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' https: data:; "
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


@app.post("/api/download", status_code=202)
def start_download(payload: DownloadRequest) -> dict:
    try:
        job = manager.create(payload.url, payload.kind, payload.quality)
        return job.public()
    except DownloadError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/batch", status_code=202)
def start_batch(payload: BatchRequest) -> dict:
    for url in payload.urls:
        try:
            validate_youtube_url(url)
        except DownloadError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    jobs = [manager.create(url, payload.kind, payload.quality) for url in payload.urls]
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
