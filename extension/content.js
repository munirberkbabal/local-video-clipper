const AUDIO_QUALITIES = [["128", "128 kbps"], ["192", "192 kbps"], ["320", "320 kbps"]];
const VIDEO_QUALITIES = [["360", "360p"], ["480", "480p"], ["720", "720p"], ["1080", "1080p"]];

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function getVideoUrl() {
  const id = new URLSearchParams(location.search).get("v");
  return id ? `https://www.youtube.com/watch?v=${id}` : null;
}

function isWatchPage() {
  return location.pathname === "/watch" && Boolean(getVideoUrl());
}

function apiFetch(path, options = {}) {
  return new Promise((resolve, reject) => {
    chrome.runtime.sendMessage({ type: "api", path, options }, (response) => {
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
    });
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

function removePanels() {
  document.querySelectorAll(".ytdl-panel").forEach((element) => element.remove());
}

function inject() {
  if (!isWatchPage()) {
    removePanels();
    return;
  }
  if (document.querySelector(".ytdl-panel")) return;

  // Panel custom element'in (slot) içine değil, ondan sonraki normal
  // kapsayıcıya eklenir; böylece her zaman görünür olur.
  const metadata = document.querySelector("ytd-watch-metadata");
  if (metadata) {
    metadata.insertAdjacentElement("afterend", buildPanel());
    console.log("[Yerel İndirici] panel eklendi (ytd-watch-metadata)");
    return;
  }
  const above = document.querySelector("#above-the-fold");
  if (above) {
    above.insertAdjacentElement("afterend", buildPanel());
    console.log("[Yerel İndirici] panel eklendi (#above-the-fold)");
    return;
  }
  const primary = document.querySelector("#primary-inner");
  if (primary) {
    primary.insertBefore(buildPanel(), primary.firstChild);
    console.log("[Yerel İndirici] panel eklendi (#primary-inner)");
  }
}

let scheduled = false;
function scheduleInject() {
  if (scheduled) return;
  scheduled = true;
  setTimeout(() => {
    scheduled = false;
    inject();
  }, 400);
}

const observer = new MutationObserver(scheduleInject);
observer.observe(document.documentElement, { childList: true, subtree: true });
window.addEventListener("yt-navigate-finish", scheduleInject);
window.addEventListener("popstate", scheduleInject);
scheduleInject();

