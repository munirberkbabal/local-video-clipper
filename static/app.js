const MAX_LINKS = 10;
const MIN_CLIP_SECONDS = 1;

const form = document.querySelector("#lookup-form");
const urlRows = document.querySelector("#url-rows");
const addUrlButton = document.querySelector("#add-url");
const batch = document.querySelector("#batch");
const batchTitle = document.querySelector("#batch-title");
const batchList = document.querySelector("#batch-list");
const formMessage = document.querySelector("#form-message");
const audioQuality = document.querySelector("#audio-quality");
const videoQuality = document.querySelector("#video-quality");

let items = [];
let pollTimer = null;
let busy = false;

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
  });
  let data = {};
  try {
    data = await response.json();
  } catch (error) {
    data = {};
  }
  if (!response.ok) {
    const detail = Array.isArray(data.detail) ? data.detail.map((entry) => entry.msg).join(" ") : data.detail;
    throw new Error(detail || "İşlem tamamlanamadı.");
  }
  return data;
}

// --- Zaman yardımcıları -----------------------------------------------------

// "83", "83.5", "1:23", "1:02:03", "1:23,5" biçimlerini saniyeye çevirir.
// Boş girdi için null, geçersiz girdi için NaN döner.
function parseTime(text) {
  const value = String(text || "").trim().replace(",", ".");
  if (!value) return null;
  if (!/^\d+(?:\.\d+)?$|^\d+(?::[0-5]?\d){1,2}(?:\.\d+)?$/.test(value)) return NaN;
  return value
    .split(":")
    .reduce((total, part) => total * 60 + parseFloat(part), 0);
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

function videoIdFromUrl(url) {
  try {
    const parsed = new URL(url);
    if (parsed.hostname === "youtu.be") return parsed.pathname.slice(1).split("/")[0] || null;
    const v = parsed.searchParams.get("v");
    if (v) return v;
    const match = parsed.pathname.match(/^\/(?:shorts|live|embed)\/([A-Za-z0-9_-]+)/);
    return match ? match[1] : null;
  } catch (error) {
    return null;
  }
}

// --- Bağlantı satırları -------------------------------------------------------

function countRows() {
  return urlRows.querySelectorAll(".url-row").length;
}

function updateAddButton() {
  addUrlButton.disabled = countRows() >= MAX_LINKS;
}

function addUrlRow(value = "") {
  if (countRows() >= MAX_LINKS) return null;
  const row = document.createElement("div");
  row.className = "url-row";

  const input = document.createElement("input");
  input.type = "url";
  input.className = "url-input";
  input.placeholder = "https://www.youtube.com/watch?v=...";
  input.autocomplete = "off";
  input.spellcheck = false;
  input.value = value;

  const remove = document.createElement("button");
  remove.type = "button";
  remove.className = "url-remove";
  remove.setAttribute("aria-label", "Bu bağlantıyı kaldır");
  remove.textContent = "\u00d7";
  remove.addEventListener("click", () => {
    row.remove();
    if (countRows() === 0) addUrlRow();
    updateAddButton();
  });

  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      form.requestSubmit();
    }
  });

  row.append(input, remove);
  urlRows.appendChild(row);
  updateAddButton();
  return input;
}

function collectUrls() {
  const seen = new Set();
  const list = [];
  urlRows.querySelectorAll(".url-input").forEach((input) => {
    const value = input.value.trim();
    if (!value || seen.has(value)) return;
    seen.add(value);
    list.push(value);
  });
  return list;
}

function setMessage(text, isError = false) {
  formMessage.textContent = text || "Bağlantıları satır satır yapıştırın. Oynatma listeleri ilk videoya indirgenir.";
  formMessage.classList.toggle("error", Boolean(isError));
}

function setButtonsEnabled(enabled) {
  busy = !enabled;
  document.querySelectorAll(".download-button, .trim-toggle").forEach((button) => {
    button.disabled = !enabled;
  });
  document.querySelectorAll(".trim-panel").forEach((panel) => {
    panel.classList.toggle("is-locked", !enabled);
  });
}

function el(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

// --- Yerel HTML5 video önizleyici -------------------------------------------
// YouTube'un gömülü oynatıcısı (iframe) birçok müzik videosunda engellendiği
// için önizleme yerel /api/preview akışından doğrudan HTML5 <video> ile yapılır.

function createPlayer(url, poster, handlers) {
  const video = document.createElement("video");
  video.controls = true;
  video.preload = "metadata";
  video.playsInline = true;
  if (poster) video.poster = poster;
  video.src = `/api/preview?url=${encodeURIComponent(url)}`;

  const player = {
    element: video,
    ready: false,
    get currentTime() {
      return Number.isFinite(video.currentTime) ? video.currentTime : null;
    },
    seek(seconds) {
      if (this.ready && Number.isFinite(seconds)) {
        video.currentTime = Math.max(0, seconds);
      }
    },
    play() {
      const promise = video.play();
      if (promise && typeof promise.catch === "function") promise.catch(() => {});
    },
    pause() {
      video.pause();
    },
    destroy() {
      video.pause();
      video.removeAttribute("src");
      video.load();
      video.remove();
    },
  };

  video.addEventListener("loadedmetadata", () => {
    player.ready = true;
    if (Number.isFinite(video.duration) && video.duration > 0 && handlers.onDuration) {
      handlers.onDuration(video.duration);
    }
    if (handlers.onReady) handlers.onReady();
  });

  video.addEventListener("timeupdate", () => {
    if (handlers.onTime && Number.isFinite(video.currentTime)) {
      handlers.onTime(video.currentTime);
    }
  });

  video.addEventListener("error", () => {
    if (handlers.onError) handlers.onError();
  });

  return player;
}

// --- Liste öğesi ve kesit düzenleyici ----------------------------------------

function buildItem(url) {
  const li = el("li", "batch-item");

  const thumb = el("div", "item-thumb");
  const img = document.createElement("img");
  img.alt = "";
  img.referrerPolicy = "no-referrer";
  const duration = el("span", "item-duration");
  thumb.append(img, duration);

  const body = el("div", "item-body");
  const title = el("h3", "item-title is-url", url);
  const uploader = el("p", "item-uploader");
  const clipBadge = el("span", "clip-badge hidden");
  const track = el("div", "item-track hidden");
  const bar = el("div", "item-bar");
  track.append(bar);
  const status = el("div", "item-status");
  body.append(title, uploader, clipBadge, track, status);

  const side = el("div", "item-side");
  const trimToggle = el("button", "trim-toggle", "\u2702 Kes");
  trimToggle.type = "button";
  trimToggle.title = "İndirmeden önce videonun bir bölümünü seç";
  const link = el("a", "file-link hidden", "Kaydet");
  side.append(trimToggle, link);

  const panel = el("div", "trim-panel hidden");

  li.append(thumb, body, side, panel);

  const item = {
    url,
    videoId: videoIdFromUrl(url),
    duration: null,
    start: 0,
    end: null,
    li,
    img,
    durationLabel: duration,
    title,
    uploader,
    clipBadge,
    track,
    bar,
    status,
    link,
    trimToggle,
    panel,
    editor: null,
    jobId: null,
    done: false,
  };

  trimToggle.addEventListener("click", () => toggleTrim(item));
  return item;
}

function applyInfo(item, info) {
  if (info.id) item.videoId = info.id;
  if (info.thumbnail) item.img.src = info.thumbnail;
  if (info.duration_text && info.duration_text !== "Bilinmiyor") item.durationLabel.textContent = info.duration_text;
  if (info.title) {
    item.title.textContent = info.title;
    item.title.classList.remove("is-url");
  }
  item.uploader.textContent = info.uploader || "";
  if (typeof info.duration === "number" && info.duration > 0) setDuration(item, info.duration);
}

function setDuration(item, seconds) {
  if (item.duration) return;
  item.duration = seconds;
  if (item.editor) item.editor.refreshRange();
}

// Öğenin geçerli kesit aralığı. Kesit yoksa null, hatalıysa {error} döner.
function clipOf(item) {
  const start = Math.max(0, item.start || 0);
  let end = item.end;
  if (end !== null && item.duration && end >= item.duration - 0.05) end = null;
  if (start <= 0 && end === null) return null;
  if (item.duration && start >= item.duration) {
    return { error: "Başlangıç zamanı video süresini aşıyor." };
  }
  if (end !== null && end - start < MIN_CLIP_SECONDS) {
    return { error: "Bitiş, başlangıçtan en az 1 saniye sonra olmalı." };
  }
  return { start: Math.round(start * 1000) / 1000, end: end === null ? null : Math.round(end * 1000) / 1000 };
}

function clipText(clip, duration) {
  const endValue = clip.end === null ? duration : clip.end;
  const endText = clip.end === null ? (duration ? formatTime(duration) : "son") : formatTime(clip.end);
  const length = endValue ? ` · ${formatTime(endValue - clip.start)}` : "";
  return `${formatTime(clip.start)} – ${endText}${length}`;
}

function updateClipBadge(item) {
  const clip = clipOf(item);
  const active = Boolean(clip);
  item.clipBadge.classList.toggle("hidden", !active);
  item.clipBadge.classList.toggle("error", Boolean(clip && clip.error));
  item.trimToggle.classList.toggle("is-active", active);
  if (!clip) return;
  item.clipBadge.textContent = clip.error ? `\u2702 ${clip.error}` : `\u2702 Kesit: ${clipText(clip, item.duration)}`;
}

function toggleTrim(item) {
  if (busy) return;
  const opening = item.panel.classList.contains("hidden");
  if (opening) {
    if (!item.editor) item.editor = buildEditor(item);
    item.panel.classList.remove("hidden");
    item.trimToggle.setAttribute("aria-expanded", "true");
  } else {
    item.panel.classList.add("hidden");
    item.trimToggle.setAttribute("aria-expanded", "false");
    if (item.editor) item.editor.pause();
  }
}

function buildEditor(item) {
  const preview = el("div", "trim-preview");
  const previewNote = el("p", "trim-preview-note");
  let player = null;

  const controls = el("div", "trim-controls");

  // Çift tutamaçlı aralık çubuğu
  const slider = el("div", "range-slider");
  const rangeTrack = el("div", "range-track");
  const rangeFill = el("div", "range-fill");
  const playhead = el("div", "range-playhead hidden");
  rangeTrack.append(rangeFill, playhead);
  const startRange = document.createElement("input");
  startRange.type = "range";
  startRange.className = "range-input range-start";
  startRange.setAttribute("aria-label", "Başlangıç");
  const endRange = document.createElement("input");
  endRange.type = "range";
  endRange.className = "range-input range-end";
  endRange.setAttribute("aria-label", "Bitiş");
  slider.append(rangeTrack, startRange, endRange);
  const scale = el("div", "range-scale");
  const scaleStart = el("span", "", "0:00");
  const scaleEnd = el("span", "", "");
  scale.append(scaleStart, scaleEnd);

  function timeField(labelText, placeholder) {
    const wrap = el("div", "time-field");
    const label = el("label", "", labelText);
    const row = el("div", "time-row");
    const input = document.createElement("input");
    input.type = "text";
    input.className = "time-input";
    input.inputMode = "decimal";
    input.placeholder = placeholder;
    input.autocomplete = "off";
    input.spellcheck = false;
    const fromPlayer = el("button", "ghost-button time-now", "\u23F1 Oynatıcıdan");
    fromPlayer.type = "button";
    fromPlayer.disabled = true;
    fromPlayer.title = "Oynatıcının şu anki konumunu kullan";
    row.append(input, fromPlayer);
    wrap.append(label, row);
    return { wrap, input, fromPlayer };
  }

  const startField = timeField("Başlangıç", "0:00");
  const endField = timeField("Bitiş", "son");
  const fields = el("div", "trim-fields");
  fields.append(startField.wrap, endField.wrap);

  const actions = el("div", "trim-actions");
  const previewButton = el("button", "ghost-button", "\u25B6 Seçimi önizle");
  previewButton.type = "button";
  const resetButton = el("button", "ghost-button", "Kesimi kaldır");
  resetButton.type = "button";
  const summary = el("span", "trim-summary");
  actions.append(previewButton, resetButton, summary);

  const hint = el(
    "p",
    "trim-hint",
    "Zamanı 1:23, 1:02:03 veya saniye olarak yazabilirsiniz. Bitiş boş kalırsa videonun sonuna kadar indirilir."
  );

  controls.append(slider, scale, fields, actions, hint);
  item.panel.append(preview, controls);

  let previewEnd = null;

  function step() {
    return item.duration && item.duration > 900 ? 1 : 0.1;
  }

  function refreshRange() {
    const hasDuration = Boolean(item.duration);
    slider.classList.toggle("hidden", !hasDuration);
    scale.classList.toggle("hidden", !hasDuration);
    if (!hasDuration) return;
    [startRange, endRange].forEach((range) => {
      range.min = "0";
      range.max = String(item.duration);
      range.step = String(step());
    });
    scaleEnd.textContent = formatTime(item.duration);
    render();
  }

  function render() {
    const end = item.end === null ? item.duration : item.end;
    startField.input.value = item.start > 0 ? formatTime(item.start) : "";
    endField.input.value = item.end === null ? "" : formatTime(item.end);
    startField.input.classList.remove("invalid");
    endField.input.classList.remove("invalid");
    if (item.duration) {
      startRange.value = String(item.start);
      endRange.value = String(end);
      const left = (item.start / item.duration) * 100;
      const right = ((end || item.duration) / item.duration) * 100;
      rangeFill.style.left = `${left}%`;
      rangeFill.style.width = `${Math.max(0, right - left)}%`;
      // Tutamaçlar üst üste geldiğinde sağdaki boşluğa göre doğru olanı öne al.
      startRange.style.zIndex = left > 50 ? "3" : "1";
      endRange.style.zIndex = "2";
    }
    const clip = clipOf(item);
    if (!clip) {
      summary.textContent = "Tüm video indirilecek.";
      summary.classList.remove("error");
    } else if (clip.error) {
      summary.textContent = clip.error;
      summary.classList.add("error");
    } else {
      summary.textContent = `Seçilen: ${clipText(clip, item.duration)}`;
      summary.classList.remove("error");
    }
    updateClipBadge(item);
  }

  function setStart(value, { seek = false } = {}) {
    const max = item.duration ? item.duration - MIN_CLIP_SECONDS : Infinity;
    item.start = Math.max(0, Math.min(value, max));
    const end = item.end === null ? item.duration : item.end;
    if (end && end - item.start < MIN_CLIP_SECONDS) {
      const pushed = item.start + MIN_CLIP_SECONDS;
      item.end = item.duration && pushed >= item.duration ? null : pushed;
    }
    render();
    if (seek) seekTo(item.start);
  }

  function setEnd(value, { seek = false } = {}) {
    if (value === null) {
      item.end = null;
      render();
      return;
    }
    let end = Math.max(MIN_CLIP_SECONDS, value);
    if (item.duration) end = Math.min(end, item.duration);
    if (end - item.start < MIN_CLIP_SECONDS) item.start = Math.max(0, end - MIN_CLIP_SECONDS);
    item.end = item.duration && end >= item.duration - 0.05 ? null : end;
    render();
    if (seek) seekTo(end);
  }

  function seekTo(seconds) {
    if (player && player.ready) player.seek(seconds);
  }

  // Aralık çubukları: sürüklerken anlık güncelle, bırakınca oynatıcıyı o kareye götür.
  startRange.addEventListener("input", () => setStart(parseFloat(startRange.value)));
  endRange.addEventListener("input", () => setEnd(parseFloat(endRange.value)));
  startRange.addEventListener("change", () => seekTo(item.start));
  endRange.addEventListener("change", () => seekTo(item.end === null ? item.duration : item.end));

  function bindTimeInput(field, apply) {
    const commit = () => {
      const value = parseTime(field.input.value);
      if (Number.isNaN(value)) {
        field.input.classList.add("invalid");
        summary.textContent = "Geçersiz zaman biçimi. Örnek: 1:23 veya 83";
        summary.classList.add("error");
        return;
      }
      apply(value);
    };
    field.input.addEventListener("change", commit);
    field.input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        commit();
      }
    });
  }

  bindTimeInput(startField, (value) => setStart(value === null ? 0 : value, { seek: true }));
  bindTimeInput(endField, (value) => setEnd(value, { seek: value !== null }));

  startField.fromPlayer.addEventListener("click", () => {
    if (player && player.currentTime !== null) setStart(player.currentTime);
  });
  endField.fromPlayer.addEventListener("click", () => {
    if (player && player.currentTime !== null) setEnd(player.currentTime);
  });

  previewButton.addEventListener("click", () => {
    if (!player || !player.ready) return;
    const clip = clipOf(item);
    const start = clip && !clip.error ? clip.start : 0;
    previewEnd = clip && !clip.error ? clip.end : null;
    player.seek(start);
    player.play();
  });

  resetButton.addEventListener("click", () => {
    item.start = 0;
    item.end = null;
    previewEnd = null;
    render();
  });

  previewButton.disabled = true;
  player = createPlayer(item.url, item.img.src || "", {
    onReady() {
      startField.fromPlayer.disabled = false;
      endField.fromPlayer.disabled = false;
      previewButton.disabled = false;
      previewNote.classList.add("hidden");
    },
    onDuration(seconds) {
      setDuration(item, seconds);
    },
    onTime(seconds) {
      if (item.duration) {
        playhead.classList.remove("hidden");
        playhead.style.left = `${Math.min(100, (seconds / item.duration) * 100)}%`;
      }
      // Önizleme seçimin sonuna gelince durdur.
      if (previewEnd !== null && seconds >= previewEnd) {
        previewEnd = null;
        player.pause();
      }
    },
    onError() {
      previewNote.textContent = "Önizleme yüklenemedi; başlangıç ve bitiş zamanlarını elle girebilirsiniz.";
      previewNote.classList.remove("hidden");
    },
  });
  preview.append(player.element);
  previewNote.textContent = "Önizleme yükleniyor...";
  preview.append(previewNote);

  refreshRange();
  render();

  return {
    refreshRange,
    pause() {
      previewEnd = null;
      if (player) player.pause();
    },
    destroy() {
      if (player) player.destroy();
    },
  };
}

function setStatus(item, text, tone) {
  item.status.textContent = text || "";
  item.status.classList.remove("error", "ok");
  if (tone) item.status.classList.add(tone);
}

function updateItem(item, job) {
  if (job.title) {
    item.title.textContent = job.title;
    item.title.classList.remove("is-url");
  }

  const progress = Math.round(job.progress || 0);
  item.bar.classList.remove("indeterminate");
  if (job.status === "queued") {
    item.track.classList.add("hidden");
    setStatus(item, "Sırada bekliyor...");
  } else if (job.status === "downloading") {
    item.track.classList.remove("hidden");
    if (job.is_clip && !job.total_bytes) {
      // Kesit indirmede FFmpeg ilerleme yüzdesi bildirmez.
      item.bar.classList.add("indeterminate");
      setStatus(
        item,
        job.kind === "video" ? "Kesit indiriliyor ve tam noktadan kesiliyor..." : "Kesit indiriliyor..."
      );
    } else {
      item.bar.style.width = `${progress}%`;
      const eta = job.eta ? ` · ~${job.eta} sn` : "";
      setStatus(item, `İndiriliyor · %${progress}${eta}`);
    }
  } else if (job.status === "processing") {
    item.track.classList.remove("hidden");
    item.bar.style.width = "99%";
    setStatus(item, job.kind === "audio" ? "MP3'e dönüştürülüyor..." : "Video ve ses birleştiriliyor...");
  } else if (job.status === "complete") {
    item.done = true;
    item.track.classList.remove("hidden");
    item.bar.style.width = "100%";
    setStatus(item, job.filename || "Dosya hazır", "ok");
    item.link.href = `/api/jobs/${job.id}/file`;
    item.link.classList.remove("hidden");
  } else if (job.status === "error") {
    item.done = true;
    item.track.classList.add("hidden");
    setStatus(item, job.error || "İndirilemedi.", "error");
  }
}

async function loadInfo(item) {
  try {
    const info = await api("/api/info", { method: "POST", body: JSON.stringify({ url: item.url }) });
    if (items.includes(item)) applyInfo(item, info);
  } catch (error) {
    if (items.includes(item) && !item.jobId) setStatus(item, error.message, "error");
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  clearTimeout(pollTimer);

  const urls = collectUrls();
  if (urls.length === 0) {
    setMessage("En az bir YouTube bağlantısı girin.", true);
    return;
  }
  if (urls.length > MAX_LINKS) {
    setMessage(`En fazla ${MAX_LINKS} bağlantı girebilirsiniz (şu an ${urls.length}).`, true);
    return;
  }

  setMessage("");
  items.forEach((item) => item.editor && item.editor.destroy());
  batchList.innerHTML = "";
  items = urls.map((url) => {
    const item = buildItem(url);
    batchList.appendChild(item.li);
    return item;
  });
  items.forEach(loadInfo);

  batchTitle.textContent = `${items.length} bağlantı`;
  batch.classList.remove("hidden");
  setButtonsEnabled(true);
  batch.scrollIntoView({ behavior: "smooth", block: "start" });
});

document.querySelectorAll(".download-button").forEach((button) => {
  button.addEventListener("click", () => startBatch(button.dataset.kind));
});

async function startBatch(kind) {
  if (items.length === 0) return;

  const clips = items.map(clipOf);
  const invalidIndex = clips.findIndex((clip) => clip && clip.error);
  if (invalidIndex !== -1) {
    const item = items[invalidIndex];
    setMessage(`${invalidIndex + 1}. bağlantının kesiti hatalı: ${clips[invalidIndex].error}`, true);
    if (item.panel.classList.contains("hidden")) toggleTrim(item);
    item.li.scrollIntoView({ behavior: "smooth", block: "center" });
    return;
  }

  clearTimeout(pollTimer);
  setMessage("");
  setButtonsEnabled(false);
  const quality = kind === "audio" ? audioQuality.value : videoQuality.value;
  items.forEach((item) => {
    item.jobId = null;
    item.done = false;
    if (item.editor) item.editor.pause();
    item.link.classList.add("hidden");
    item.track.classList.add("hidden");
    item.bar.style.width = "0%";
    setStatus(item, "Başlatılıyor...");
  });

  const payload = { urls: items.map((item) => item.url), kind, quality };
  if (clips.some(Boolean)) payload.clips = clips;

  try {
    const data = await api("/api/batch", { method: "POST", body: JSON.stringify(payload) });
    data.jobs.forEach((job, index) => {
      const item = items[index];
      if (!item) return;
      item.jobId = job.id;
      setStatus(item, "Sırada bekliyor...");
    });
    pollAll();
  } catch (error) {
    setMessage(error.message, true);
    items.forEach((item) => setStatus(item, ""));
    setButtonsEnabled(true);
  }
}

async function pollAll() {
  const pending = items.filter((item) => item.jobId && !item.done);
  if (pending.length === 0) {
    setButtonsEnabled(true);
    return;
  }
  await Promise.all(
    pending.map(async (item) => {
      try {
        const job = await api(`/api/jobs/${item.jobId}`);
        updateItem(item, job);
      } catch (error) {
        item.done = true;
        setStatus(item, error.message, "error");
      }
    })
  );
  pollTimer = setTimeout(pollAll, 800);
}

addUrlRow();
addUrlButton.addEventListener("click", () => {
  const input = addUrlRow();
  if (input) input.focus();
});
