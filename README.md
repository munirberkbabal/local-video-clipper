# YouTube Medya İndirici

Yalnızca indirme izniniz olan veya size ait YouTube içeriklerini MP3 ya da MP4 olarak
indirmenizi sağlayan yerel web uygulaması.

## Başlatma

**Kolay Yöntem (Tek Tıkla Çalıştırma):**
Klasördeki `baslat.bat` dosyasına çift tıklayın.

**PowerShell ile:**
```powershell
.\start.ps1
```

Ardından tarayıcıdan `http://127.0.0.1:8000` adresini açın. İlk çalıştırmada gerekli
Python paketleri otomatik kurulur. FFmpeg ayrıca kurulmak zorunda değildir.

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