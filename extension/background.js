const API = "http://127.0.0.1:8000";

async function handle(message) {
  const options = message.options || {};
  const init = {
    method: options.method || "GET",
    headers: { "Content-Type": "application/json" },
  };
  if (options.body !== undefined && options.body !== null) {
    init.body = JSON.stringify(options.body);
  }
  const response = await fetch(`${API}${message.path}`, init);
  let data = null;
  try {
    data = await response.json();
  } catch (error) {
    data = null;
  }
  return { ok: response.ok, status: response.status, data };
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message && message.type === "api") {
    handle(message)
      .then(sendResponse)
      .catch((error) => sendResponse({ ok: false, data: { detail: String(error) } }));
    return true;
  }
  return false;
});
