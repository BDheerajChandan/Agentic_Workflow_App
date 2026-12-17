// src/registry/settings/audioExtractorSettings.jsx

import React, { useRef, useState } from "react";
import { SelectField, ModeToggle } from "./fields";
import { fieldWrap, infoBox, sectionNote } from "./styles";
import { BASE_URL } from "../../services/api";
import { uploadAudio } from "../../utils/uploadAudio";

const MODELS = ["tiny", "base", "small", "medium", "large", "turbo"].map((m) => ({
  value: m,
  label: m.charAt(0).toUpperCase() + m.slice(1),
}));
const ACCEPT = ".mp3,.wav,.m4a,.mpeg,.mpga";

const fmtSize = (b) =>
  b >= 1048576 ? `${(b / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1024))} KB`;

const btn = {
  padding: "7px 12px", borderRadius: 8, border: "1px solid rgba(255,255,255,0.15)",
  background: "rgba(255,255,255,0.06)", color: "inherit", cursor: "pointer", fontSize: 12,
};

export default function AudioExtractorSettings({ localData, patch }) {
  const mode = localData.config_mode || "static";
  const asset = localData.audio_asset || null;
  const inputRef = useRef(null);
  const [progress, setProgress] = useState(null);
  const [error, setError] = useState("");

  const onPick = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    if (!/\.(mp3|wav|m4a|mpeg|mpga)$/i.test(file.name)) {
      setError("Unsupported file type. Use MP3, WAV, M4A or MPEG.");
      return;
    }
    setError("");
    setProgress(0);
    try {
      const res = await uploadAudio(BASE_URL, file, setProgress);
      patch({
        audio_asset: { id: res.asset_id, filename: file.name, size_bytes: res.size_bytes },
      });
    } catch (err) {
      setError(err.message || "Upload failed.");
    } finally {
      setProgress(null);
    }
  };

  const errors = [
    mode === "static" && !asset?.id && "Upload an audio file.",
    error,
  ].filter(Boolean);

  return (
    <>
      <ModeToggle mode={mode} onChange={(val) => patch({ config_mode: val })} />

      {mode === "static" ? (
        <div style={fieldWrap}>
          <div style={sectionNote}>Upload Audio File (MP3, WAV, M4A, MPEG)</div>
          <input ref={inputRef} type="file" accept={ACCEPT} onChange={onPick} style={{ display: "none" }} />

          {progress !== null ? (
            <div style={sectionNote}>Uploading… {progress}%</div>
          ) : asset?.id ? (
            <>
              <div style={sectionNote}>
                Selected File: {asset.filename}
                {asset.size_bytes ? ` (${fmtSize(asset.size_bytes)})` : ""}
              </div>
              <div style={{ display: "flex", gap: 8 }}>
                <button type="button" style={btn} onClick={() => inputRef.current?.click()}>Replace</button>
                <button type="button" style={btn} onClick={() => patch({ audio_asset: null })}>Remove</button>
              </div>
            </>
          ) : (
            <button type="button" style={btn} onClick={() => inputRef.current?.click()}>
              Choose Audio File
            </button>
          )}
        </div>
      ) : (
        <div style={sectionNote}>
          Dynamic: the audio asset reference is resolved at run time from Input Value Mapping
          (target "Audio") or a connected node (e.g. another Audio Extractor's audio_asset_id).
          The uploaded static file is kept but not used.
        </div>
      )}

      <SelectField
        label="Whisper Model"
        value={localData.model || "small"}
        onChange={(val) => patch({ model: val })}
        options={MODELS}
      />

      {errors.map((e) => (
        <div key={e} style={infoBox(true)}>⚠ {e}</div>
      ))}
    </>
  );
}