// src/utils/uploadAudio.js
// Streams one audio file to POST /audio/upload (stored in PostgreSQL by the Workflow_App backend).

export const AUDIO_EXT = [".mp3", ".wav", ".m4a", ".mpeg", ".mpga"];

export const isAudioName = (name = "") =>
  AUDIO_EXT.includes(`.${String(name).split(".").pop().toLowerCase()}`);

export function uploadAudio(apiBase, file, onProgress) {
  return new Promise((resolve, reject) => {
    const fd = new FormData();
    fd.append("file", file);

    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${apiBase}/audio/upload`);
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) onProgress?.(Math.round((e.loaded / e.total) * 100));
    };
    xhr.onload = () => {
      let body = null;
      try { body = JSON.parse(xhr.responseText); } catch { /* ignore */ }
      if (xhr.status >= 200 && xhr.status < 300 && body) resolve(body);
      else reject(new Error(body?.detail || "Upload failed."));
    };
    xhr.onerror = () => reject(new Error("Could not reach the server."));
    xhr.send(fd);
  });
}