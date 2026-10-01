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

  const status = document.createElement("span");
  status.className = "ytdl-status";

  panel.append(label, audioGroup, videoGroup, status);

  audioBtn.addEventListener("click", () => startDownload(audioBtn, "audio", audioSelect, status));
  videoBtn.addEventListener("click", () => startDownload(videoBtn, "video", videoSelect, status));

  return panel;
}

function progressText(job) {
  const progress = Math.round(job.progress || 0);
  if (job.status === "queued") return "Sırada...";
  if (job.status === "downloading") return `İndiriliyor %${progress}`;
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
  button.disabled = true;
  setStatus(status, "Başlatılıyor...");
  try {
    const job = await apiFetch("/api/download", {
      method: "POST",
      body: { url, kind, quality: select.value },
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


