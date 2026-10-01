const form = document.querySelector("#lookup-form");
const urlInput = document.querySelector("#url");
const lookupButton = document.querySelector("#lookup-button");
const result = document.querySelector("#result");
const progressCard = document.querySelector("#progress-card");
const progressBar = document.querySelector("#progress-bar");
const progressValue = document.querySelector("#progress-value");
const progressDetail = document.querySelector("#progress-detail");
const statusLabel = document.querySelector("#status-label");
const fileLink = document.querySelector("#file-link");
let currentUrl = "";
let pollTimer = null;

function showError(message) {
  progressCard.classList.remove("hidden");
  progressCard.classList.add("shake");
  statusLabel.textContent = "Bir sorun oluştu";
  progressDetail.textContent = message;
  progressBar.style.width = "0%";
  progressValue.textContent = "!";
  fileLink.classList.add("hidden");
  setTimeout(() => progressCard.classList.remove("shake"), 400);
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || "İşlem tamamlanamadı.");
  return data;
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearTimeout(pollTimer);
  currentUrl = urlInput.value.trim();
  lookupButton.disabled = true;
  lookupButton.querySelector("span").textContent = "Aranıyor...";
  result.classList.add("hidden");
  progressCard.classList.add("hidden");

  try {
    const info = await api("/api/info", {
      method: "POST",
      body: JSON.stringify({ url: currentUrl }),
    });
    document.querySelector("#thumbnail").src = info.thumbnail;
    document.querySelector("#thumbnail").alt = `${info.title} küçük resmi`;
    document.querySelector("#duration").textContent = info.duration_text;
    document.querySelector("#title").textContent = info.title;
    document.querySelector("#uploader").textContent = info.uploader;
    result.classList.remove("hidden");
    result.scrollIntoView({ behavior: "smooth", block: "center" });
  } catch (error) {
    showError(error.message);
  } finally {
    lookupButton.disabled = false;
    lookupButton.querySelector("span").textContent = "Videoyu bul";
  }
});

document.querySelectorAll(".download-button").forEach((button) => {
  button.addEventListener("click", async () => {
    document.querySelectorAll(".download-button").forEach((item) => item.disabled = true);
    fileLink.classList.add("hidden");
    progressCard.classList.remove("hidden");
    statusLabel.textContent = "İndirme hazırlanıyor";
    progressDetail.textContent = "Video kaynağına bağlanılıyor...";
    progressBar.style.width = "0%";
    progressValue.textContent = "0%";
    try {
      const job = await api("/api/download", {
        method: "POST",
        body: JSON.stringify({ url: currentUrl, kind: button.dataset.kind }),
      });
      poll(job.id);
    } catch (error) {
      showError(error.message);
      document.querySelectorAll(".download-button").forEach((item) => item.disabled = false);
    }
  });
});

async function poll(jobId) {
  try {
    const job = await api(`/api/jobs/${jobId}`);
    const progress = Math.round(job.progress || 0);
    progressBar.style.width = `${progress}%`;
    progressValue.textContent = `${progress}%`;

    if (job.status === "processing") {
      statusLabel.textContent = "Dosya işleniyor";
      progressDetail.textContent = job.kind === "audio"
        ? "Ses MP3 biçimine dönüştürülüyor..."
        : "Video ve ses birleştiriliyor...";
    } else if (job.status === "downloading") {
      statusLabel.textContent = "İndiriliyor";
      progressDetail.textContent = job.eta ? `Yaklaşık ${job.eta} saniye kaldı` : "Dosyanız indiriliyor...";
    } else if (job.status === "complete") {
      statusLabel.textContent = "Dosyanız hazır";
      progressDetail.textContent = job.filename;
      fileLink.href = `/api/jobs/${job.id}/file`;
      fileLink.classList.remove("hidden");
      document.querySelectorAll(".download-button").forEach((item) => item.disabled = false);
      return;
    } else if (job.status === "error") {
      showError(job.error);
      document.querySelectorAll(".download-button").forEach((item) => item.disabled = false);
      return;
    }
    pollTimer = setTimeout(() => poll(jobId), 700);
  } catch (error) {
    showError(error.message);
    document.querySelectorAll(".download-button").forEach((item) => item.disabled = false);
  }
}
