# YouTube Medya İndirici

Yalnızca indirme izniniz olan veya size ait YouTube içeriklerini MP3 ya da MP4 olarak
indirmenizi sağlayan yerel web uygulaması. Her bağlantıyı ayrı bir kutuya ekleyip
**en fazla 10 bağlantıyı** toplu indirebilirsiniz. MP3'te 128/192/320 kbps,
MP4'te 360/480/720/1080p kalite seçenekleri sunulur.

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

## Tarayıcı eklentisi (YouTube'dan tek tıkla indirme)

`extension/` klasöründe bir Chrome eklentisi bulunur. Kurulduğunda YouTube video
sayfalarında (izleme sayfası) **MP3 / MP4 + kalite seçimi** içeren bir indirme paneli
görünür. Panel, bilgisayarınızda çalışan yerel sunucuya bağlanır.

Kurulum (Chrome):
1. Uygulamayı başlatın (`baslat.bat`).
2. Chrome'da `chrome://extensions` adresini açın.
3. Sağ üstte **Geliştirici modu**'nu açın.
4. **Paketlenmemiş öğe yükle**'ye tıklayıp bu projedeki `extension` klasörünü seçin.
5. Bir YouTube videosu açın; video başlığının altında "İndir: MP3 / MP4" paneli görünür.

Not: Panelin çalışması için yerel uygulamanın (sunucunun) açık olması gerekir.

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