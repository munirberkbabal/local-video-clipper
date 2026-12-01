const AUDIO_QUALITIES = [["128", "128 kbps"], ["192", "192 kbps"], ["320", "320 kbps"]];
const VIDEO_QUALITIES = [["360", "360p"], ["480", "480p"], ["720", "720p"], ["1080", "1080p"]];

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function getVideoId() {
  const params = new URLSearchParams(location.search);
  const v = params.get("v");
  if (v) return v;
  const match =
    location.pathname.match(/^\/shorts\/([A-Za-z0-9_-]+)/) ||
    location.pathname.match(/^\/live\/([A-Za-z0-9_-]+)/) ||
    location.pathname.match(/^\/embed\/([A-Za-z0-9_-]+)/);
  return match ? match[1] : null;
}

function getVideoUrl() {
  const id = getVideoId();
  return id ? `https://www.youtube.com/watch?v=${id}` : null;
}

function isVideoPage() {
  if (!getVideoId()) return false;
  return (
    location.pathname === "/watch" ||
    location.pathname.startsWith("/shorts/") ||
    location.pathname.startsWith("/live/") ||
    location.pathname.startsWith("/embed/")
  );
}

function apiFetch(path, options = {}) {
  return new Promise((resolve, reject) => {
    const onResponse = (response) => {
      if (chrome.runtime.lastError || !response) {
        reject(new Error("Yerel indiriciye ulasilamadi. baslat.bat calisiyor mu?"));
        return;
      }
      if (!response.ok) {
        const detail = response.data && response.data.detail;
        reject(new Error(detail || "Istek basarisiz oldu."));
        return;
      }
      resolve(response.data);
    };
    try {
      chrome.runtime.sendMessage({ type: "api", path, options }, onResponse);
    } catch (error) {
      reject(new Error("Yerel indiriciye ulasilamadi. baslat.bat calisiyor mu?"));
    }
  });
}

function setStatus(element, text, tone) {
  element.textContent = text || "";
  element.classList.remove("ok", "error");
  if (tone) element.classList.add(tone);
}

function makeSelect(entries, selected) {
  const select = document.createElement("select");
  select.className = "ytdl-select";
  entries.forEach(([value, label]) => {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    select.appendChild(option);
  });
  select.value = selected;
  return select;
}

function buildPanel() {
  const panel = document.createElement("div");
  panel.className = "ytdl-panel";

  const label = document.createElement("span");
  label.className = "ytdl-label";
  label.textContent = "İndir:";

  const audioGroup = document.createElement("div");
  audioGroup.className = "ytdl-group";
  const audioSelect = makeSelect(AUDIO_QUALITIES, "192");
  const audioBtn = document.createElement("button");
  audioBtn.type = "button";
  audioBtn.className = "ytdl-btn ytdl-audio";
  audioBtn.textContent = "MP3";
  audioGroup.append(audioSelect, audioBtn);

  const videoGroup = document.createElement("div");
  videoGroup.className = "ytdl-group";
  const videoSelect = makeSelect(VIDEO_QUALITIES, "1080");
  const videoBtn = document.createElement("button");
  videoBtn.type = "button";
  videoBtn.className = "ytdl-btn ytdl-video";
  videoBtn.textContent = "MP4";
  videoGroup.append(videoSelect, videoBtn);

  const trimBtn = document.createElement("button");
  trimBtn.type = "button";
  trimBtn.className = "ytdl-btn ytdl-trim-toggle";
  trimBtn.textContent = "✂ Kes";
  trimBtn.title = "Yalnızca videonun bir bölümünü indir";

  const status = document.createElement("span");
  status.className = "ytdl-status";

  const trim = buildTrimRow();
  trimBtn.addEventListener("click", () => {
    clipState.open = !clipState.open;
    trim.sync();
  });
  trim.onChange = () => {
    trimBtn.classList.toggle("ytdl-active", Boolean(currentClip()));
    trimBtn.classList.toggle("ytdl-open", clipState.open);
  };
  trim.sync();

  panel.append(label, audioGroup, videoGroup, trimBtn, status, trim.row);

  audioBtn.addEventListener("click", () => startDownload(audioBtn, "audio", audioSelect, status));
  videoBtn.addEventListener("click", () => startDownload(videoBtn, "video", videoSelect, status));

  panel.ytdlTrim = trim;
  return panel;
}

// --- Kesit (klip) seçimi ---------------------------------------------------
// Başlangıç/bitiş, sayfadaki YouTube oynatıcısının o anki konumundan tek
// tıkla alınabilir ya da elle (1:23, 1:02:03, 83) yazılabilir.

const MIN_CLIP_SECONDS = 1;
const clipState = { videoId: null, open: false, start: null, end: null };

function getPlayerVideo() {
  return (
    document.querySelector("#movie_player video.html5-main-video") ||
    document.querySelector("video.html5-main-video") ||
    document.querySelector("video")
  );
}

function parseTime(text) {
  const value = String(text || "").trim().replace(",", ".");
  if (!value) return null;
  if (!/^\d+(?:\.\d+)?$|^\d+(?::[0-5]?\d){1,2}(?:\.\d+)?$/.test(value)) return NaN;
  return value.split(":").reduce((total, part) => total * 60 + parseFloat(part), 0);
}

function formatTime(seconds) {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return "";
  const rounded = Math.round(seconds * 10) / 10;
  const whole = Math.floor(rounded);
  const tenth = Math.round((rounded - whole) * 10);
  const hours = Math.floor(whole / 3600);
  const minutes = Math.floor((whole % 3600) / 60);
  const secs = whole % 60;
  const secText = String(secs).padStart(2, "0") + (tenth ? `.${tenth}` : "");
  return hours ? `${hours}:${String(minutes).padStart(2, "0")}:${secText}` : `${minutes}:${secText}`;
}

function resetClipIfVideoChanged() {
  const id = getVideoId();
  if (clipState.videoId !== id) {
    clipState.videoId = id;
    clipState.start = null;
    clipState.end = null;
  }
}

// Geçerli kesit: kesit yoksa null, hatalıysa {error}.
function currentClip() {
  resetClipIfVideoChanged();
  if (!clipState.open) return null;
  const start = clipState.start || 0;
  const end = clipState.end;
  if (start <= 0 && end === null) return null;
  const video = getPlayerVideo();
  const duration = video && Number.isFinite(video.duration) ? video.duration : null;
  if (duration && start >= duration) return { error: "Başlangıç video süresini aşıyor." };
  if (end !== null && end - start < MIN_CLIP_SECONDS) {
    return { error: "Bitiş, başlangıçtan en az 1 sn sonra olmalı." };
  }
  return { start, end: end !== null && duration && end >= duration - 0.05 ? null : end };
}

function buildTrimRow() {
  const row = document.createElement("div");
  row.className = "ytdl-trim";

  function field(labelText, placeholder, key) {
    const wrap = document.createElement("div");
    wrap.className = "ytdl-group";
    const label = document.createElement("span");
    label.className = "ytdl-trim-label";
    label.textContent = labelText;
    const input = document.createElement("input");
    input.type = "text";
    input.className = "ytdl-time";
    input.placeholder = placeholder;
    input.spellcheck = false;
    input.autocomplete = "off";
    const now = document.createElement("button");
    now.type = "button";
    now.className = "ytdl-btn ytdl-now";
    now.textContent = "⏱ Şimdi";
    now.title = "Videonun şu anki konumunu kullan";

    const commit = () => {
      const value = parseTime(input.value);
      if (Number.isNaN(value)) {
        input.classList.add("ytdl-invalid");
        return;
      }
      input.classList.remove("ytdl-invalid");
      clipState[key] = value;
      api.sync();
    };
    input.addEventListener("change", commit);
    // YouTube kısayol tuşlarının yazarken tetiklenmesini engelle.
    input.addEventListener("keydown", (event) => {
      event.stopPropagation();
      if (event.key === "Enter") {
        event.preventDefault();
        commit();
      }
    });
    input.addEventListener("keyup", (event) => event.stopPropagation());
    input.addEventListener("keypress", (event) => event.stopPropagation());
    now.addEventListener("click", () => {
      const video = getPlayerVideo();
      if (!video) return;
      clipState[key] = Math.round(video.currentTime * 10) / 10;
      input.classList.remove("ytdl-invalid");
      api.sync();
    });

    wrap.append(label, input, now);
    return { wrap, input, key };
  }

  const startField = field("Başlangıç", "0:00", "start");
  const endField = field("Bitiş", "son", "end");

  const reset = document.createElement("button");
  reset.type = "button";
  reset.className = "ytdl-btn ytdl-now";
  reset.textContent = "Sıfırla";
  reset.addEventListener("click", () => {
    clipState.start = null;
    clipState.end = null;
    api.sync();
  });

  const summary = document.createElement("span");
  summary.className = "ytdl-trim-summary";

  row.append(startField.wrap, endField.wrap, reset, summary);

  const api = {
    row,
    onChange: null,
    sync() {
      resetClipIfVideoChanged();
      row.classList.toggle("ytdl-hidden", !clipState.open);
      [startField, endField].forEach((entry) => {
        if (document.activeElement !== entry.input) {
          entry.input.value = clipState[entry.key] ? formatTime(clipState[entry.key]) : "";
        }
      });
      const clip = currentClip();
      summary.classList.toggle("error", Boolean(clip && clip.error));
      if (!clip) {
        summary.textContent = "Tüm video indirilecek.";
      } else if (clip.error) {
        summary.textContent = clip.error;
      } else {
        const endText = clip.end === null ? "son" : formatTime(clip.end);
        summary.textContent = `Seçilen: ${formatTime(clip.start)} – ${endText}`;
      }
      if (api.onChange) api.onChange();
    },
  };
  return api;
}

function progressText(job) {
  const progress = Math.round(job.progress || 0);
  if (job.status === "queued") return "Sırada...";
  if (job.status === "downloading") {
    // Kesit indirmede FFmpeg yüzde bildirmez.
    if (job.is_clip && !job.total_bytes) return "Kesit indiriliyor...";
    return `İndiriliyor %${progress}`;
  }
  if (job.status === "processing") return "Dönüştürülüyor...";
  return "";
}

async function waitForJob(jobId, status) {
  for (;;) {
    const job = await apiFetch(`/api/jobs/${jobId}`);
    setStatus(status, progressText(job));
    if (job.status === "complete") return job;
    if (job.status === "error") throw new Error(job.error || "İndirilemedi.");
    await sleep(800);
  }
}

function triggerDownload(jobId) {
  const anchor = document.createElement("a");
  anchor.href = `http://127.0.0.1:8000/api/jobs/${jobId}/file`;
  anchor.rel = "noopener";
  anchor.style.display = "none";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
}

async function startDownload(button, kind, select, status) {
  const url = getVideoUrl();
  if (!url) return;
  const clip = currentClip();
  if (clip && clip.error) {
    setStatus(status, clip.error, "error");
    return;
  }
  button.disabled = true;
  setStatus(status, clip ? "Kesit başlatılıyor..." : "Başlatılıyor...");
  try {
    const body = { url, kind, quality: select.value };
    if (clip) {
      body.start = clip.start;
      body.end = clip.end;
    }
    const job = await apiFetch("/api/download", {
      method: "POST",
      body,
    });
    const done = await waitForJob(job.id, status);
    setStatus(status, "Hazır ✓", "ok");
    triggerDownload(done.id);
  } catch (error) {
    setStatus(status, error.message, "error");
  } finally {
    button.disabled = false;
    setTimeout(() => setStatus(status, ""), 7000);
  }
}

// --- Dayanıklı panel enjeksiyonu -----------------------------------------
// Panel her zaman bir yere oturtulur: birden fazla konum denenir, olmazsa
// sabit (floating) panel gösterilir. SPA gezinme olayları, DOM izleme ve
// 1 saniyelik güvenlik döngüsüyle sürekli kontrol edilir.

const ANCHOR_SELECTORS = [
  "ytd-watch-metadata",
  "#above-the-fold",
  "#primary-inner",
  "#columns #primary",
  "ytd-watch-flexy #primary",
  "#player",
  "#secondary-inner",
];

let panel = null;

function findAnchor() {
  for (const selector of ANCHOR_SELECTORS) {
    const element = document.querySelector(selector);
    if (element) return element;
  }
  return null;
}

function placePanel(anchor) {
  if (!anchor) return false;
  if (anchor.id === "primary-inner") {
    if (panel.parentElement !== anchor || anchor.firstElementChild !== panel) {
      anchor.insertBefore(panel, anchor.firstChild);
    }
  } else if (panel.previousElementSibling !== anchor) {
    anchor.insertAdjacentElement("afterend", panel);
  }
  panel.classList.remove("ytdl-floating");
  return true;
}

function ensurePanel() {
  try {
    if (!isVideoPage()) {
      if (panel && panel.isConnected) panel.remove();
      return;
    }
    if (!panel || !panel.isConnected) {
      panel = buildPanel();
      console.log("[Yerel İndirici] panel hazır:", location.href);
    } else if (clipState.videoId !== getVideoId() && panel.ytdlTrim) {
      // SPA ile başka videoya geçildi: eski kesit seçimini temizle.
      panel.ytdlTrim.sync();
    }
    if (placePanel(findAnchor())) return;
    if (document.body && panel.parentElement !== document.body) {
      document.body.appendChild(panel);
    }
    panel.classList.add("ytdl-floating");
  } catch (error) {
    // Sessizce yut; sonraki denemede tekrar çalışır.
  }
}

let debounceTimer = null;
function scheduleEnsure() {
  if (debounceTimer) return;
  debounceTimer = setTimeout(() => {
    debounceTimer = null;
    ensurePanel();
  }, 200);
}

// 1) DOM değişikliklerini izle
const observer = new MutationObserver(scheduleEnsure);
observer.observe(document.documentElement, { childList: true, subtree: true });

// 2) YouTube SPA gezinme olayları
[
  "yt-navigate-start",
  "yt-navigate-finish",
  "yt-page-data-updated",
  "yt-player-updated",
  "yt-action",
  "popstate",
  "hashchange",
  "resize",
  "focus",
].forEach((eventName) => window.addEventListener(eventName, scheduleEnsure));

document.addEventListener("visibilitychange", scheduleEnsure);

// 3) history.pushState / replaceState çağrılarını da izle
["pushState", "replaceState"].forEach((method) => {
  const original = history[method];
  history[method] = function patched(...args) {
    const result = original.apply(this, args);
    scheduleEnsure();
    return result;
  };
});

// 4) Güvenlik ağı: her saniye kontrol et
setInterval(ensurePanel, 1000);

// 5) Hazır olma anları
document.addEventListener("DOMContentLoaded", ensurePanel);
window.addEventListener("load", ensurePanel);
ensurePanel();


