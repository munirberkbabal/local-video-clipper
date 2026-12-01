# LocalClip — Local Video Clipper & Media Archiver

A local-first web application and Manifest V3 Chrome extension for previewing, frame-accurately trimming, and archiving your own, Creative Commons, or authorized YouTube videos as MP3 or MP4 — running entirely on `127.0.0.1`.

> **Intended Use & Disclaimer:** This project was built for educational, portfolio, and personal/authorized archiving purposes. It does not bypass DRM, paywalls, or authentication gates. Users are solely responsible for complying with copyright law and platform Terms of Service.

---

## Key Features

- **Pre-Download Clip Trimming:**
  - Dual-handle range slider plus flexible timestamp inputs (`1:23`, `1:02:03`, or seconds).
  - Native HTML5 `<video>` preview backed by a local **HTTP `Range` (206 Partial Content)** streaming proxy — works reliably even when third-party iframe embeds are disabled.
  - **⏱ From player** captures the exact current playback timestamp; **▶ Preview selection** plays only the selected range and stops automatically at the end marker.
  - Downloads only the selected segment via `yt-dlp` `download_ranges` + FFmpeg (no full-video download required), with frame-accurate re-encoding for MP4 clips.
- **Batch Processing with Concurrency Control:** Queue up to 10 links with independent trim ranges per item, processed concurrently up to 3 workers via `threading.Semaphore`.
- **Quality Presets:** MP3 (`128 / 192 / 320 kbps`) and MP4 (`360p / 480p / 720p / 1080p`).
- **Crash-Resilient Job State:** Atomic persistence to `downloads/jobs.json` recovers completed files across server restarts.
- **Chrome Extension (Manifest V3):** Injects a compact MP3/MP4 + **✂ Trim** bar directly onto YouTube watch pages with resilient SPA navigation detection and one-click **⏱ Now** timestamp capture.

---

## Architecture

| Layer | Stack / Design |
| --- | --- |
| **Backend** | Python, FastAPI, Uvicorn |
| **Media Pipeline** | `yt-dlp` (`download_ranges`, `force_keyframes_at_cuts`), bundled FFmpeg (`imageio-ffmpeg`) |
| **Preview Proxy** | `GET /api/preview` — TTL-cached stream resolver + HTTP `Range` `StreamingResponse` |
| **Frontend** | Zero-dependency HTML / CSS / Vanilla JS |
| **Browser Extension** | Chrome Extension Manifest V3 (`service_worker` + SPA-aware `content_script`) |
| **Test Suite** | `pytest` + FastAPI `TestClient` (50 unit & API tests) |

### Security Design

- Binds strictly to `127.0.0.1` with `TrustedHostMiddleware`.
- Enforces strict `Content-Security-Policy` (`default-src 'self'`, `media-src 'self'`, `frame-ancestors 'none'`), `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, and `Permissions-Policy`.
- Validates all URLs against an allowlist of official HTTPS YouTube hosts and prevents path traversal when serving downloaded files.
- Restricts CORS to official YouTube origins required by the extension.

---

## Getting Started

FFmpeg is bundled automatically via `imageio-ffmpeg`. A JavaScript runtime (**Node.js** or **Deno**) on `PATH` is recommended so `yt-dlp` can solve YouTube signature challenges reliably.

### One-Click Launch (Windows)

Double-click `start.bat`. On first run it creates `.venv`, installs dependencies, and opens `http://127.0.0.1:8000` in Chrome.

### PowerShell

```powershell
.\start.ps1
```

### Manual (Cross-Platform)

```bash
python -m venv .venv
# Activate .venv, then:
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

---

## Chrome Extension Setup

1. Start the local server (`start.bat` or `.\start.ps1`).
2. Open `chrome://extensions` in Chrome and enable **Developer mode**.
3. Click **Load unpacked** and select the `extension/` folder.
4. Open any YouTube video page to see the **LocalClip** MP3/MP4 + **✂ Trim** controls.

---

## Testing & Auditing

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m pip_audit -r requirements.txt
```

---

## License

Licensed under the [MIT License](LICENSE).

---

**Created by Münir Berk BABAL**
