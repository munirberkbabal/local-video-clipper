const MAX_LINKS = 10;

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
  if (!response.ok) throw new Error(data.detail || "İşlem tamamlanamadı.");
  return data;
}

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
  document.querySelectorAll(".download-button").forEach((button) => {
    button.disabled = !enabled;
  });
}

function buildItem(url) {
  const li = document.createElement("li");
  li.className = "batch-item";

  const thumb = document.createElement("div");
  thumb.className = "item-thumb";
  const img = document.createElement("img");
  img.alt = "";
  img.referrerPolicy = "no-referrer";
  const duration = document.createElement("span");
  duration.className = "item-duration";
  thumb.append(img, duration);

  const body = document.createElement("div");
  body.className = "item-body";
  const title = document.createElement("h3");
  title.className = "item-title is-url";
  title.textContent = url;
  const uploader = document.createElement("p");
  uploader.className = "item-uploader";
  const track = document.createElement("div");
  track.className = "item-track hidden";
  const bar = document.createElement("div");
  bar.className = "item-bar";
  track.append(bar);
  const status = document.createElement("div");
  status.className = "item-status";
  body.append(title, uploader, track, status);

  const side = document.createElement("div");
  side.className = "item-side";
  const link = document.createElement("a");
  link.className = "file-link hidden";
  link.textContent = "Kaydet";
  side.append(link);

  li.append(thumb, body, side);

  return { url, li, img, duration, title, uploader, track, bar, status, link, jobId: null, done: false };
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
  if (job.status === "queued") {
    item.track.classList.add("hidden");
    setStatus(item, "Sırada bekliyor...");
  } else if (job.status === "downloading") {
    item.track.classList.remove("hidden");
    item.bar.style.width = `${progress}%`;
    const eta = job.eta ? ` · ~${job.eta} sn` : "";
    setStatus(item, `İndiriliyor · %${progress}${eta}`);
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
  batchList.innerHTML = "";
  items = urls.map((url) => {
    const item = buildItem(url);
    batchList.appendChild(item.li);
    return item;
  });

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
  clearTimeout(pollTimer);
  setButtonsEnabled(false);
  const quality = kind === "audio" ? audioQuality.value : videoQuality.value;
  items.forEach((item) => {
    item.jobId = null;
    item.done = false;
    item.link.classList.add("hidden");
    item.track.classList.add("hidden");
    item.bar.style.width = "0%";
    setStatus(item, "Başlatılıyor...");
  });

  try {
    const data = await api("/api/batch", {
      method: "POST",
      body: JSON.stringify({ urls: items.map((item) => item.url), kind, quality }),
    });
    data.jobs.forEach((job, index) => {
      const item = items[index];
      if (!item) return;
      item.jobId = job.id;
      setStatus(item, "Sırada bekliyor...");
    });
    pollAll();
  } catch (error) {
    setMessage(error.message, true);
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
