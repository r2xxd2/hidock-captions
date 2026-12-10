import { pickHiDock } from "./hidock.js?v=2";
import { pickMicrophone } from "./microphone.js";
import { setupExport } from "./export.js";

const byId = id => document.getElementById(id);
const source = byId("source");
const provider = byId("provider");
const keyForm = byId("soniox-form");
const keyInput = byId("soniox-key");
const deleteKey = byId("delete-key");
const toggle = byId("toggle");
const workspace = byId("workspace");
const captions = byId("captions");
const sample = byId("sample");
const copy = byId("copy");
const pairs = new Map();
const draft = document.createElement("li");
draft.className = "draft";
draft.setAttribute("aria-hidden", "true");
const BATCH_BYTES = 6400;
const MAX_BACKLOG = 64_000;
let session = null;
let recordingId = null;
let keyRequest = false;
let savingKey = false;

try {
  if (localStorage.getItem("hidock-captions.provider") === "soniox") provider.value = "soniox";
} catch {
  // Settings still work when browser storage is unavailable.
}
keyForm.hidden = provider.value !== "soniox";

function status(label, state = "") {
  byId("connection-label").textContent = label;
  byId("connection").dataset.state = state;
}

function controls(phase, label) {
  toggle.disabled = phase === "busy";
  toggle.dataset.live = phase === "live";
  source.disabled = phase !== "idle";
  provider.disabled = phase !== "idle";
  byId("soniox-fields").disabled = phase !== "idle" || keyRequest;
  toggle.textContent = label;
  sample.disabled = phase !== "idle";
}

async function updateKey(method = "GET") {
  if (keyRequest) return;
  keyRequest = true;
  savingKey = method !== "GET";
  byId("soniox-fields").disabled = true;
  const label = byId("key-status");
  try {
    const response = await fetch("/settings/soniox-key", {
      method,
      body: method === "PUT" ? keyInput.value.trim() : undefined,
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.message || "The local server could not update the key.");
    deleteKey.hidden = !result.configured;
    keyInput.placeholder = result.configured ? "••••••••" : "";
    label.dataset.error = "false";
    label.textContent = result.configured ? "Key saved" : method === "DELETE" ? "Key deleted" : "";
    if (method !== "GET") keyInput.value = "";
  } catch (error) {
    label.dataset.error = "true";
    label.textContent = error.message;
  } finally {
    keyRequest = false;
    savingKey = false;
    byId("soniox-fields").disabled = Boolean(session);
  }
}

provider.addEventListener("change", () => {
  keyForm.hidden = provider.value !== "soniox";
  try {
    localStorage.setItem("hidock-captions.provider", provider.value);
  } catch {
    // The current selection still applies.
  }
  if (!keyForm.hidden) void updateKey();
});
byId("settings").addEventListener("toggle", event => {
  if (event.newState === "open" && !keyForm.hidden) void updateKey();
});
keyForm.addEventListener("submit", event => {
  event.preventDefault();
  void updateKey("PUT");
});
deleteKey.addEventListener("click", () => void updateKey("DELETE"));

function showError(message = "") {
  byId("error").textContent = message;
  byId("error").hidden = !message;
}

function showNotice(message = "") {
  byId("notice").textContent = message;
  byId("notice").hidden = !message;
}

function followTail(update) {
  const distance = workspace.scrollHeight - workspace.scrollTop - workspace.clientHeight;
  const following = distance < 24;
  update();
  if (following) workspace.scrollTop = workspace.scrollHeight;
}

function clearCaptions() {
  pairs.clear();
  recordingId = null;
  draft.textContent = "";
  draft.hidden = true;
  captions.replaceChildren(draft);
  captions.hidden = true;
  sample.hidden = false;
  copy.hidden = true;
  workspace.scrollTop = 0;
}

function showPartial(text) {
  followTail(() => {
    draft.textContent = text;
    draft.hidden = !text;
    captions.hidden = !text && !pairs.size;
    sample.hidden = !captions.hidden;
  });
}

function addOriginal(id, original, translate = true) {
  const row = document.createElement("li");
  const english = document.createElement("p");
  english.className = "original";
  english.textContent = original;
  const russian = document.createElement("p");
  russian.className = "translation";
  russian.lang = "ru";
  russian.dataset.state = "pending";
  russian.textContent = "Перевод…";
  russian.hidden = !translate;
  row.append(english, russian);
  pairs.set(id, { english, russian });
  followTail(() => {
    draft.before(row);
    captions.hidden = false;
    sample.hidden = true;
    copy.hidden = false;
  });
  byId("announcement").textContent = original;
}

function addTranslation(id, translated) {
  const pair = pairs.get(id);
  if (!pair) return;
  followTail(() => {
    if (translated) {
      delete pair.russian.dataset.state;
    } else {
      pair.russian.dataset.state = "failed";
    }
    pair.russian.textContent = translated || "Не удалось перевести предложение.";
  });
  if (translated) byId("announcement").textContent = translated;
}

function connect(current) {
  const url = new URL("/live", window.location.href);
  url.protocol = "ws:";
  url.searchParams.set("provider", current.provider);
  const socket = new WebSocket(url);
  current.socket = socket;

  return new Promise((resolve, reject) => {
    socket.addEventListener("message", event => {
      const update = JSON.parse(event.data);
      switch (update.type) {
        case "loading":
          status(update.message || "Connecting", "working");
          break;
        case "ready":
          current.translationAvailable = update.translationAvailable;
          current.recordingId = update.recordingId;
          showNotice(update.message);
          resolve();
          break;
        case "partial":
          showPartial(update.text);
          break;
        case "original":
          addOriginal(update.id, update.text, current.translationAvailable);
          break;
        case "translation":
          addTranslation(update.id, update.text);
          break;
        case "translation_error":
          addTranslation(update.id, "");
          break;
        case "error":
          current.error = update.message;
          reject(new Error(update.message));
          break;
        case "done":
          current.done = true;
          break;
      }
    });
    socket.addEventListener("close", () => {
      const error = current.error || "The local server disconnected.";
      reject(new Error(error));
      if (current.live) void finish(current, current.done ? "" : error);
    });
  });
}

function sendPcm(current, chunk) {
  if (!current.live || current.stopping) return;
  if (current.socket.readyState !== WebSocket.OPEN) return;
  if (current.socket.bufferedAmount > MAX_BACKLOG) {
    throw new Error("The server could not keep up with the audio stream.");
  }

  let offset = 0;
  while (offset < chunk.length) {
    const take = Math.min(BATCH_BYTES - current.used, chunk.length - offset);
    current.audio.set(chunk.subarray(offset, offset + take), current.used);
    current.used += take;
    offset += take;
    if (current.used === BATCH_BYTES) {
      current.socket.send(current.audio);
      current.used = 0;
    }
  }
}

async function start() {
  const current = { audio: new Uint8Array(BATCH_BYTES), used: 0, provider: provider.value };
  session = current;
  showError();
  showNotice();
  controls("busy", "Starting…");
  status("Connecting", "working");
  try {
    // Start audio selection from the click so the browser can ask for permission if needed.
    current.capture = await (source.value === "hidock" ? pickHiDock() : pickMicrophone());
    await connect(current);
    clearCaptions();
    recordingId = current.recordingId;
    current.live = true;
    await current.capture.start(
      audio => {
        try {
          sendPcm(current, audio);
        } catch (error) {
          void finish(current, error.message);
        }
      },
      error => { void finish(current, error.message); },
    );
    if (current.stopping) return;
    controls("live", "Stop");
    status("Live", "live");
  } catch (error) {
    current.live = false;
    await current.capture?.stop().catch(() => {});
    current.socket?.close();
    session = null;
    controls("idle", "Start");
    status("Ready");
    if (error.name !== "NotFoundError") showError(error.message);
  }
}

async function finish(current, error = "") {
  if (current.stopping) return;
  current.stopping = true;
  controls("busy", "Finishing…");
  status("Finishing", "working");
  try {
    await current.capture.stop();
  } catch (captureError) {
    error ||= captureError.message;
  }

  const socket = current.socket;
  if (socket?.readyState === WebSocket.OPEN) {
    if (current.used) socket.send(current.audio.subarray(0, current.used));
    const closed = new Promise(resolve => socket.addEventListener("close", resolve, { once: true }));
    socket.send("stop");
    // Closing on a processing stall keeps the control usable even if the server dies.
    const timer = setTimeout(() => socket.close(), 25_000);
    await closed;
    clearTimeout(timer);
    if (!current.done) error ||= current.error || "The session ended before the last translation finished.";
  }

  showPartial("");
  session = null;
  controls("idle", "Start");
  status("Ready");
  showError(error);
}

toggle.addEventListener("click", () => {
  if (session?.live) void finish(session);
  else if (!session && !savingKey) void start();
});
sample.addEventListener("click", () => {
  if (session) return;
  clearCaptions();
  const examples = [
    ["Let’s start with the first question.", "Давайте начнём с первого вопроса."],
    ["Can you walk me through the changes?", "Можешь рассказать, какие изменения внесли?"],
    ["I’ll send you the updated version later today.", "Сегодня я пришлю тебе обновлённую версию."],
  ];
  examples.forEach(([english, russian], id) => {
    addOriginal(id, english);
    addTranslation(id, russian);
  });
});
function transcriptText() {
  return Array.from(pairs.values(), ({ english, russian }) =>
    russian.dataset.state ? english.textContent : `${english.textContent}\n${russian.textContent}`
  ).join("\n\n");
}

setupExport(() => recordingId ? { id: recordingId, transcript: transcriptText } : null);
copy.addEventListener("click", async () => {
  const text = transcriptText();
  try {
    await navigator.clipboard.writeText(text);
    copy.textContent = "Copied";
    setTimeout(() => { copy.textContent = "Copy text"; }, 1200);
  } catch {
    showError("Clipboard access is unavailable. You can select and copy the text directly.");
  }
});
