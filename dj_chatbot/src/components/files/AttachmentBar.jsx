// src/components/files/AttachmentBar.jsx
// Attachment hook + button + list for the chat input.
// Documents -> /files/upload, images -> /image/upload, audio -> /audio/upload (all stored in PostgreSQL).

import React, { useEffect, useRef, useState } from "react";
import { uploadFiles } from "../../utils/uploadFiles";
import { uploadImage, IMAGE_EXT, extOf, imageUrl } from "../../utils/uploadImage";
import { uploadAudio, AUDIO_EXT } from "../../utils/uploadAudio";

const formatCache = new Map();
const loadFormats = (apiBase, path) => {
  const key = `${apiBase}${path}`;
  if (!formatCache.has(key)) {
    formatCache.set(
      key,
      fetch(key)
        .then((r) => r.json())
        .catch(() => { formatCache.delete(key); return null; })
    );
  }
  return formatCache.get(key);
};

const fmtSize = (n) =>
  n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round((n || 0) / 1024))} KB`;

// value/onChange are optional (controlled mode for documents).
export function useAttachments(apiBase, context = {}, value, onChange) {
  const [own, setOwn] = useState([]);
  const files = value ?? own;
  const setFiles = onChange ?? setOwn;
  const [images, setImages] = useState([]);
  const [audio, setAudio] = useState([]);

  const filesRef = useRef(files);
  filesRef.current = files;
  const imagesRef = useRef(images);
  imagesRef.current = images;
  const audioRef = useRef(audio);
  audioRef.current = audio;
  const ctxRef = useRef(context);
  ctxRef.current = context;
  const inputRef = useRef(null);

  const [fmt, setFmt] = useState(null);
  const [imgFmt, setImgFmt] = useState(null);
  const [audFmt, setAudFmt] = useState(null);
  const [progress, setProgress] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    loadFormats(apiBase, "/files/formats").then((f) => { if (!cancelled) setFmt(f); });
    loadFormats(apiBase, "/image/formats").then((f) => { if (!cancelled) setImgFmt(f); });
    loadFormats(apiBase, "/audio/formats").then((f) => { if (!cancelled) setAudFmt(f); });
    return () => { cancelled = true; };
  }, [apiBase]);

  const imageExts = imgFmt?.extensions || IMAGE_EXT;
  const audioExts = audFmt?.extensions || AUDIO_EXT;

  const onPick = async (e) => {
    const list = [...(e.target.files || [])];
    e.target.value = "";
    if (!list.length) return;
    setError("");

    const problems = [];
    const docs = [];
    const imgs = [];
    const auds = [];
    list.forEach((f) => {
      const ext = extOf(f.name);
      if (imageExts.includes(ext)) {
        if (imgFmt?.max_bytes && f.size > imgFmt.max_bytes) problems.push(`${f.name}: file too large`);
        else imgs.push(f);
      } else if (audioExts.includes(ext)) {
        if (audFmt?.max_bytes && f.size > audFmt.max_bytes) problems.push(`${f.name}: file too large`);
        else auds.push(f);
      } else if (fmt?.extensions && !fmt.extensions.includes(ext)) {
        problems.push(`${f.name}: unsupported type`);
      } else if (fmt?.max_bytes && f.size > fmt.max_bytes) {
        problems.push(`${f.name}: file too large`);
      } else {
        docs.push(f);
      }
    });
    if (fmt?.max_files && filesRef.current.length + docs.length > fmt.max_files) {
      setError(`At most ${fmt.max_files} documents can be attached.`);
      return;
    }

    setProgress(0);
    try {
      if (docs.length) {
        try {
          const res = await uploadFiles(apiBase, docs, ctxRef.current, setProgress);
          setFiles([...filesRef.current, ...res.files]);
          if (res.errors?.length) {
            problems.push(...res.errors.map((x) => `${x.file_name}: ${x.detail}`));
          }
        } catch (err) {
          problems.push(err.message || "Upload failed.");
        }
      }

      const addedImages = [];
      for (const f of imgs) {
        try {
          const r = await uploadImage(apiBase, f, setProgress);
          addedImages.push({
            asset_id: r.asset_id, filename: f.name, size_bytes: r.size_bytes,
            width: r.width, height: r.height,
          });
        } catch (err) {
          problems.push(`${f.name}: ${err.message}`);
        }
      }
      if (addedImages.length) {
        const known = new Set(imagesRef.current.map((a) => a.asset_id));
        setImages([...imagesRef.current, ...addedImages.filter((a) => !known.has(a.asset_id))]);
      }

      const addedAudio = [];
      for (const f of auds) {
        try {
          const r = await uploadAudio(apiBase, f, setProgress);
          addedAudio.push({ asset_id: r.asset_id, filename: f.name, size_bytes: r.size_bytes });
        } catch (err) {
          problems.push(`${f.name}: ${err.message}`);
        }
      }
      if (addedAudio.length) {
        const known = new Set(audioRef.current.map((a) => a.asset_id));
        setAudio([...audioRef.current, ...addedAudio.filter((a) => !known.has(a.asset_id))]);
      }
    } finally {
      setProgress(null);
      if (problems.length) setError(problems.join("; "));
    }
  };

  const remove = (id) => {
    setFiles(filesRef.current.filter((f) => f.file_id !== id));
    fetch(`${apiBase}/files/${id}`, { method: "DELETE" }).catch(() => {});
  };
  // Image / audio assets are content-addressed and may be shared, so they are only unlinked here.
  const removeImage = (id) => setImages(imagesRef.current.filter((a) => a.asset_id !== id));
  const removeAudio = (id) => setAudio(audioRef.current.filter((a) => a.asset_id !== id));

  const accept = [
    ...(fmt?.extensions || []),
    ...imageExts,
    ...audioExts,
  ];

  return {
    apiBase,
    files,
    images,
    audio,
    count: files.length + images.length + audio.length,
    progress,
    uploading: progress !== null,
    error,
    setError,
    inputRef,
    onPick,
    remove,
    removeImage,
    removeAudio,
    clear: () => { setFiles([]); setImages([]); setAudio([]); },
    accept: fmt?.extensions ? [...new Set(accept)].join(",") : undefined,
  };
}

export function AttachButton({ att, disabled, style }) {
  return (
    <>
      <input
        ref={att.inputRef}
        type="file"
        multiple
        accept={att.accept}
        style={{ display: "none" }}
        onChange={att.onPick}
      />
      <button
        type="button"
        title="Attach documents, images or audio"
        disabled={disabled || att.uploading}
        onClick={() => att.inputRef.current?.click()}
        style={{
          padding: "8px 12px", borderRadius: 10, border: "1px solid #334155",
          background: "transparent", color: "#94a3b8", fontSize: 14,
          cursor: disabled || att.uploading ? "not-allowed" : "pointer", flexShrink: 0,
          ...style,
        }}
      >
        {att.uploading ? `${att.progress}%` : "📎"}
      </button>
    </>
  );
}

const chip = {
  display: "inline-flex", alignItems: "center", gap: 6, padding: "3px 8px",
  borderRadius: 999, border: "1px solid #334155", background: "#0f172a",
  color: "#cbd5e1", fontSize: 11, maxWidth: 260,
};
const nameStyle = { overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" };
const xBtn = { background: "transparent", border: "none", color: "#fca5a5", cursor: "pointer", fontSize: 11 };

export function AttachmentList({ att, style }) {
  if (!att.count && !att.error && !att.uploading) return null;
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center", ...style }}>
      {att.files.map((f) => (
        <span key={f.file_id} style={chip} title={f.file_name}>
          <span style={nameStyle}>📄 {f.file_name}</span>
          <span style={{ color: "#64748b" }}>{fmtSize(f.size_bytes)}</span>
          <button type="button" onClick={() => att.remove(f.file_id)} style={xBtn} title="Remove">✕</button>
        </span>
      ))}
      {att.images.map((a) => (
        <span
          key={a.asset_id}
          style={chip}
          title={a.width && a.height ? `${a.filename} (${a.width} x ${a.height})` : a.filename}
        >
          <img
            src={imageUrl(att.apiBase, a.asset_id)}
            alt=""
            style={{ width: 22, height: 22, objectFit: "cover", borderRadius: 4, flexShrink: 0 }}
            onError={(e) => { e.currentTarget.style.display = "none"; }}
          />
          <span style={nameStyle}>🖼️ {a.filename}</span>
          <span style={{ color: "#64748b" }}>{fmtSize(a.size_bytes)}</span>
          <button type="button" onClick={() => att.removeImage(a.asset_id)} style={xBtn} title="Remove">✕</button>
        </span>
      ))}
      {att.audio.map((a) => (
        <span key={a.asset_id} style={chip} title={a.filename}>
          <span style={nameStyle}>🎵 {a.filename}</span>
          <span style={{ color: "#64748b" }}>{fmtSize(a.size_bytes)}</span>
          <button type="button" onClick={() => att.removeAudio(a.asset_id)} style={xBtn} title="Remove">✕</button>
        </span>
      ))}
      {att.uploading && <span style={{ color: "#94a3b8", fontSize: 11 }}>Uploading… {att.progress}%</span>}
      {att.error && (
        <span style={{ color: "#fca5a5", fontSize: 11, flexBasis: "100%" }}>⚠ {att.error}</span>
      )}
    </div>
  );
}