// src/utils/uploadImage.js
// Streams one image to POST /image/upload (stored in PostgreSQL by the Workflow_App backend).

export const IMAGE_EXT = [".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"];

export const extOf = (name = "") => `.${String(name).split(".").pop().toLowerCase()}`;
export const isImageName = (name) => IMAGE_EXT.includes(extOf(name));
export const imageUrl = (apiBase, assetId) => `${apiBase}/image/${assetId}/content?display=true`;

export function uploadImage(apiBase, file, onProgress) {
  return new Promise((resolve, reject) => {
    const fd = new FormData();
    fd.append("file", file);

    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${apiBase}/image/upload`);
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