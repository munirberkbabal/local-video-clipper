# YouTube Medya İndirici

Yalnızca indirme izniniz olan veya size ait YouTube içeriklerini MP3 ya da MP4 olarak
indirmenizi sağlayan yerel web uygulaması. Aynı anda **en fazla 10 bağlantıyı**
toplu olarak sıraya alabilirsiniz.

## Başlatma

**Kolay Yöntem (Tek Tıkla Çalıştırma):**
Klasördeki `baslat.bat` dosyasına çift tıklayın. Sunucu ayağa kalkınca Chrome
(kuruluysa) otomatik olarak açılır.

**PowerShell ile:**
```powershell
.\start.ps1
```

Ardından tarayıcıdan `http://127.0.0.1:8000` adresini açın. İlk çalıştırmada gerekli
Python paketleri otomatik kurulur. FFmpeg ayrıca kurulmak zorunda değildir
(`imageio-ffmpeg` ile birlikte gelir).

## Gereksinimler

YouTube indirmelerinin çoğu için bir **JavaScript çalışma zamanı** (Node.js veya Deno)
gerekir. Bu olmadan yt-dlp imza doğrulamasını çözemez ve bazı videolar
`HTTP Error 403: Forbidden` hatası verir. Uygulama sistemde bulunan çalışma
zamanını (deno/node/bun/quickjs) otomatik algılar.

Ayrıca uygulama, yt-dlp'nin bazı ağlarda 403 döndüren varsayılan istemcisi
(`android_vr`) yerine güvenilir istemcileri (`android`, `web_embedded`, `mweb`)
kullanacak şekilde yapılandırılmıştır.

Node.js kurmak için: https://nodejs.org (LTS sürümü yeterlidir).

## Güvenlik tercihleri

- Sunucu yalnızca `127.0.0.1` üzerinde çalışır.
- Yalnızca resmi YouTube bağlantıları kabul edilir.
- Oynatma listeleri, canlı yayınlar ve 4 saatten uzun videolar indirilmez.
- Çerez, oturum veya DRM aşma özelliği yoktur.
- İndirmeler 2 GB ile sınırlandırılmıştır.

## Test

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m pip_audit -r requirements.txt
```

YouTube kullanım koşullarına ve içerik sahibinin haklarına uymak kullanıcının
sorumluluğundadır.

Kısaca: powershell -ExecutionPolicy Bypass -File .\start.ps1