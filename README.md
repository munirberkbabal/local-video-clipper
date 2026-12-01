# Local Video Clipper & Media Archiver

Kendi yüklediğiniz, açık lisanslı (Creative Commons / kamu malı) veya kullanım izniniz bulunan YouTube videolarını **yerel bilgisayarınızda** önizleyip kesit (klip) almanızı ve MP3/MP4 olarak arşivlemenizi sağlayan web uygulaması ve Chrome eklentisi.

> **Kullanım Amacı ve Yasal Uyarı:** Bu proje eğitim, portföy ve izinli/açık lisanslı içeriklerin yerel arşivlenmesi amacıyla geliştirilmiştir. DRM veya erişim kısıtlarını aşan hiçbir mekanizma içermez. İndirilen içeriklerin telif haklarına ve platform kullanım koşullarına uymak tamamen kullanıcının sorumluluğundadır.

---

## Öne Çıkan Özellikler

- **İndirmeden Önce Kesit (Klip) Seçimi:**
  - Çift tutamaçlı zaman çubuğu (range slider) ve `1:23`, `1:02:03` ya da saniye biçiminde zaman girişi.
  - Yerel **HTTP `Range` (206 Partial Content)** destekli HTML5 `<video>` önizlemesi.
  - **⏱ Oynatıcıdan** ile videonun o anki konumunu tek tıkla başlangıç/bitiş olarak alma ve **▶ Seçimi önizle** ile yalnızca seçilen aralığı izleme.
  - Tüm videoyu indirmek yerine yalnızca seçilen aralığı FFmpeg ile doğrudan keserek indirme.
- **Toplu İşlem & Eşzamanlılık Kontrolü:** En fazla 10 bağlantı sıraya alınır; her bağlantı için ayrı kesit belirlenebilir ve görevler `Semaphore` ile en fazla 3 eşzamanlı işçiyle işlenir.
- **Kalite Seçenekleri:** MP3 (`128 / 192 / 320 kbps`) ve MP4 (`360p / 480p / 720p / 1080p`).
- **Durum Kalıcılığı:** Görev durumu `downloads/jobs.json` üzerinde atomik yazımla saklanır; sunucu yeniden başlatılsa bile tamamlanan dosyalar korunur.
- **Chrome Eklentisi (Manifest V3):** YouTube izleme sayfalarına yerel sunucuyla konuşan kompakt MP3/MP4 + **✂ Kes** paneli ekler.

---

## Mimari ve Teknik Detaylar

| Katman | Teknoloji / Yaklaşım |
| --- | --- |
| **Backend** | Python, FastAPI, Uvicorn |
| **Medya İşleme** | `yt-dlp` (`download_ranges` + `force_keyframes_at_cuts`), paketli FFmpeg (`imageio-ffmpeg`) |
| **Önizleme Akışı** | `GET /api/preview` — TTL önbellekli ve HTTP `Range` destekli `StreamingResponse` |
| **Arayüz** | Bağımlılıksız HTML / CSS / Vanilla JS |
| **Tarayıcı Eklentisi** | Chrome Extension Manifest V3 (`service_worker` + SPA uyumlu `content_script`) |
| **Testler** | `pytest` + FastAPI `TestClient` (50 birim ve API testi) |

### Güvenlik Tercihleri

- Sunucu yalnızca yerel arayüzde (`127.0.0.1`) dinler; `TrustedHostMiddleware` ile host doğrulaması yapılır.
- Sıkı `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` ve `Permissions-Policy` başlıkları uygulanır.
- Yalnızca `https` üzerinden resmi YouTube alan adları kabul edilir; dosya erişimlerinde dizin kaçışı (path traversal) engellenir.
- CORS yalnızca resmi YouTube kaynaklarına ve eklenti etkileşimi için gerekli yöntemlere sınırlıdır.

---

## Kurulum ve Çalıştırma

FFmpeg ayrıca kurulmak zorunda değildir (`imageio-ffmpeg` ile otomatik gelir). İmza çözümü için sistemde bir JavaScript çalışma zamanı (**Node.js** veya **Deno**) bulunması önerilir.

### Tek Tıkla (Windows)

Klasördeki `baslat.bat` dosyasına çift tıklayın. İlk çalıştırmada `.venv` oluşturulur, bağımlılıklar kurulur ve tarayıcı `http://127.0.0.1:8000` adresinde otomatik açılır.

### PowerShell ile

```powershell
.\start.ps1
```

### Manuel

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

---

## Chrome Eklentisi Kurulumu

1. Yerel sunucuyu başlatın (`baslat.bat` veya `.\start.ps1`).
2. Chrome'da `chrome://extensions` adresini açın ve **Geliştirici modu**'nu etkinleştirin.
3. **Paketlenmemiş öğe yükle**'ye tıklayıp projedeki `extension/` klasörünü seçin.
4. Bir YouTube video sayfası açtığınızda indirme ve **✂ Kes** paneli otomatik görünür.

---

## Test ve Güvenlik Taraması

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m pip_audit -r requirements.txt
```

---

## Lisans

Bu proje [MIT Lisansı](LICENSE) ile lisanslanmıştır.

---

**Created by Münir Berk BABAL**
