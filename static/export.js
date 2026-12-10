const STORAGE = "hidock-captions";
const FOLDER_KEY = "save-directory";
const READ_WRITE = { mode: "readwrite" };

function folderPreference(mode, action) {
  return new Promise((resolve, reject) => {
    const open = indexedDB.open(STORAGE, 1);
    open.onupgradeneeded = () => open.result.createObjectStore("settings");
    open.onerror = () => reject(open.error);
    open.onsuccess = () => {
      const db = open.result;
      const transaction = db.transaction("settings", mode);
      const request = action(transaction.objectStore("settings"));
      transaction.oncomplete = () => {
        db.close();
        resolve(request.result);
      };
      transaction.onabort = () => {
        db.close();
        reject(transaction.error);
      };
    };
  });
}

export function exportNames(prefix, date) {
  const safePrefix = prefix.trim().replace(/[^\p{L}\p{M}\p{N} _.,()+-]/gu, "_")
    .slice(0, 60).replace(/[. ]+$/g, "");
  const day = [date.getFullYear(), date.getMonth() + 1, date.getDate()]
    .map(value => String(value).padStart(2, "0")).join("-");
  const time = [date.getHours(), date.getMinutes(), date.getSeconds()]
    .map(value => String(value).padStart(2, "0")).join("-");
  const base = safePrefix ? `${safePrefix}_${day}` : day;
  return { folder: `${base}_${time}`, text: `${base}.txt`, audio: `${base}.mp3` };
}

async function createSessionFolder(parent, base) {
  for (let index = 1; ; index++) {
    const name = index === 1 ? base : `${base}_${index}`;
    try {
      await parent.getDirectoryHandle(name);
    } catch (error) {
      if (error.name === "NotFoundError") {
        return [name, await parent.getDirectoryHandle(name, { create: true })];
      }
      if (error.name !== "TypeMismatchError") throw error;
    }
  }
}

async function writePair(parent, names, response, transcript) {
  const [folderName, folder] = await createSessionFolder(parent, names.folder);
  try {
    const audio = await folder.getFileHandle(names.audio, { create: true });
    await response.body.pipeTo(await audio.createWritable());
    const text = await folder.getFileHandle(names.text, { create: true });
    const content = new Blob([transcript + (transcript ? "\n" : "")], { type: "text/plain;charset=utf-8" });
    await content.stream().pipeTo(await text.createWritable());
    return folderName;
  } catch (error) {
    await Promise.allSettled([folder.removeEntry(names.audio), folder.removeEntry(names.text)]);
    await parent.removeEntry(folderName).catch(() => {});
    throw error;
  }
}

async function saveSession(parent, names, recording) {
  const response = await fetch(`/recordings/${recording.id}/mp3`, { method: "POST" });
  if (!response.ok || !response.body) {
    const detail = await response.json().catch(() => ({}));
    throw new Error(detail.message || "The local server could not export the MP3.");
  }
  try {
    return await navigator.locks.request("hidock-captions-export", () =>
      writePair(parent, names, response, recording.transcript)
    );
  } finally {
    if (!response.body.locked) await response.body.cancel().catch(() => {});
  }
}

export function setupExport(getRecording) {
  const openButton = document.getElementById("save");
  const dialog = document.getElementById("save-dialog");
  const form = document.getElementById("save-form");
  const prefix = document.getElementById("save-prefix");
  const path = document.getElementById("save-folder");
  const edit = document.getElementById("edit-save-folder");
  const submit = document.getElementById("save-files");
  const close = document.getElementById("close-save");
  const preview = document.getElementById("save-preview");
  const status = document.getElementById("save-status");
  const supported = typeof window.showDirectoryPicker === "function";
  let directory;
  let loading;
  let busy = false;

  function message(text, error = false) {
    status.textContent = text;
    status.dataset.error = String(error);
  }

  function refresh() {
    path.textContent = directory?.name || "No folder selected";
    path.title = directory?.name || "";
    edit.textContent = directory ? "Edit" : "Choose folder";
    edit.disabled = busy || !supported;
    submit.disabled = busy || !directory || !getRecording()?.id;
    prefix.disabled = busy;
    close.disabled = busy;
    preview.textContent = `${exportNames(prefix.value, new Date()).text} + MP3`;
  }

  openButton.addEventListener("click", async () => {
    message(supported
      ? getRecording()?.id ? "" : "Start a session before saving audio and text."
      : "Open this page in Chrome or Edge to choose a save folder.", !supported);
    prefix.value = "";
    dialog.showModal();
    if (supported && !loading) {
      busy = true;
      loading = folderPreference("readonly", store => store.get(FOLDER_KEY))
        .then(saved => { directory = saved; })
        .catch(() => message("The browser could not load the saved folder.", true))
        .finally(() => { busy = false; });
    }
    refresh();
    await loading;
    refresh();
  });

  edit.addEventListener("click", async () => {
    busy = true;
    refresh();
    try {
      directory = await window.showDirectoryPicker({
        ...READ_WRITE,
        id: "hidock-captions-exports",
        startIn: directory || "documents",
      });
      try {
        await folderPreference("readwrite", store => store.put(directory, FOLDER_KEY));
        message(getRecording()?.id ? "" : "Start a session before saving audio and text.");
      } catch {
        message("Folder selected for this tab. The browser could not remember it.", true);
      }
    } catch (error) {
      if (error.name !== "AbortError") message(error.message || "Could not select the folder.", true);
    } finally {
      busy = false;
      refresh();
    }
  });

  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (busy || !directory || !getRecording()?.id) return;
    busy = true;
    message("Saving…");
    refresh();
    try {
      if (await directory.requestPermission(READ_WRITE) !== "granted") {
        throw new Error("Allow Chrome to write to the selected folder, then try again.");
      }
      const recording = getRecording();
      const names = exportNames(prefix.value, new Date());
      const folder = await saveSession(directory, names, { id: recording.id, transcript: recording.transcript() });
      message(`Saved in ${directory.name}/${folder}`);
    } catch (error) {
      message(error.message || "Could not save the files.", true);
    } finally {
      busy = false;
      refresh();
    }
  });

  prefix.addEventListener("input", refresh);
  close.addEventListener("click", () => dialog.close());
  dialog.addEventListener("cancel", event => {
    if (busy) event.preventDefault();
  });
}
