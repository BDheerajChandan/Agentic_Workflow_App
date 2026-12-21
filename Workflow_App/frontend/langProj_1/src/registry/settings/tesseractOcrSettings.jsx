// src/registry/settings/tesseractOcrSettings.jsx

import React, { useCallback, useEffect, useRef, useState } from "react";
import { SelectField, ModeToggle, NativeSelect } from "./fields";
import { fieldWrap, lbl, inp, infoBox, sectionNote, miniBtn, miniBtnDanger, checkRow } from "./styles";
import { BASE_URL } from "../../services/api";
import { uploadImage, IMAGE_ACCEPT, isImageName, imageUrl } from "../../utils/uploadImage";
import { downloadBlob } from "../../utils/download";
import { mergePreprocess, mergeStroke, mergeSkew, mergePixel } from "./tesseractDefaults";

const PSM_OPTIONS = [
  { value: 3, label: "Automatic (PSM 3)" },
  { value: 4, label: "Single column of text (PSM 4)" },
  { value: 6, label: "Uniform block of text (PSM 6)" },
  { value: 7, label: "Single text line (PSM 7)" },
  { value: 8, label: "Single word (PSM 8)" },
  { value: 11, label: "Sparse text (PSM 11)" },
  { value: 12, label: "Sparse text with OSD (PSM 12)" },
  { value: 13, label: "Raw line (PSM 13)" },
];

const ORIENTATION_OPTIONS = [
  { value: "region_wise_auto", label: "Region-wise Auto" },
  { value: "whole_page_osd", label: "Whole-page OSD" },
  { value: "off", label: "Off" },
];

const fmtSize = (b) =>
  b >= 1048576 ? `${(b / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round((b || 0) / 1024))} KB`;

const btn = {
  padding: "7px 12px", borderRadius: 8, border: "1px solid rgba(255,255,255,0.15)",
  background: "rgba(255,255,255,0.06)", color: "inherit", cursor: "pointer", fontSize: 12,
};

const chip = {
  display: "inline-flex", alignItems: "center", gap: 6, padding: "3px 8px",
  borderRadius: 999, border: "1px solid #334155", background: "#0f172a",
  color: "#cbd5e1", fontSize: 11, maxWidth: "100%",
};

const previewBox = {
  width: "100%", minHeight: 80, maxHeight: 200, display: "flex", alignItems: "center",
  justifyContent: "center", background: "#0f172a", border: "1px solid #1e293b",
  borderRadius: 8, overflow: "hidden", marginBottom: 8,
};

const previewImg = { maxWidth: "100%", maxHeight: 200, objectFit: "contain", display: "block" };

// ───────────────────────── small building blocks ─────────────────────────

function Section({ title, children, defaultOpen = false }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div style={{ ...fieldWrap, border: "1px solid #1e293b", borderRadius: 8 }}>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        style={{ ...miniBtn, width: "100%", textAlign: "left", border: "none", padding: "8px 10px" }}
      >
        {open ? "▼" : "▶"} {title}
      </button>
      {open && <div style={{ padding: "4px 10px 10px" }}>{children}</div>}
    </div>
  );
}

function NumInput({ label, value, onChange, min, max, step = 1 }) {
  return (
    <div style={{ marginTop: 6 }}>
      <label style={{ ...lbl, marginBottom: 3 }}>{label}</label>
      <input
        type="number"
        value={value ?? ""}
        min={min}
        max={max}
        step={step}
        onChange={(e) => onChange(e.target.value === "" ? "" : Number(e.target.value))}
        style={inp}
      />
    </div>
  );
}

function Opt({ label, enabled, onToggle, children }) {
  return (
    <div style={{ marginTop: 8 }}>
      <label style={checkRow}>
        <input type="checkbox" checked={!!enabled} onChange={(e) => onToggle(e.target.checked)} />
        {label}
      </label>
      {enabled && children ? <div style={{ paddingLeft: 22 }}>{children}</div> : null}
    </div>
  );
}

// ───────────────────────── language picker (installed languages only) ─────────────────────────

async function fetchLanguages() {
  try {
    const res = await fetch(`${BASE_URL}/tesseract/languages`);
    const body = await res.json();
    if (body.status !== "success") {
      return { ok: false, message: body.message || "Could not detect the installed Tesseract languages." };
    }
    return { ok: true, langs: body.languages, hint: body.hint || "" };
  } catch {
    return { ok: false, message: "Could not reach the server." };
  }
}

function LanguagePicker({ selected, onChange }) {
  const [langs, setLangs] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [hint, setHint] = useState("");

  const apply = useCallback((res, prune) => {
    setLoading(false);
    if (!res.ok) {
      setError(res.message);
      setHint("");
      return;
    }
    setError("");
    setLangs(res.langs);
    setHint(res.hint);
    if (prune) {
      const codes = new Set(res.langs.map((l) => l.code));
      const kept = selected.filter((c) => codes.has(c));
      if (kept.length !== selected.length) {
        onChange(kept.length ? kept : codes.has("eng") ? ["eng"] : res.langs.slice(0, 1).map((l) => l.code));
      }
    }
  }, [selected, onChange]);

  const refresh = () => {
    setLoading(true);
    fetchLanguages().then((res) => apply(res, true));
  };

  useEffect(() => {
    let cancelled = false;
    fetchLanguages().then((res) => { if (!cancelled) apply(res, false); });
    return () => { cancelled = true; };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const nameOf = (code) => {
    const hit = (langs || []).find((l) => l.code === code);
    return hit && hit.name !== code ? `${hit.name} (${code})` : code;
  };
  const installed = new Set((langs || []).map((l) => l.code));
  const addable = (langs || [])
    .filter((l) => !selected.includes(l.code))
    .map((l) => ({ value: l.code, label: l.name !== l.code ? `${l.name} (${l.code})` : l.code }));

  return (
    <div style={fieldWrap}>
      <label style={lbl}>OCR Language</label>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 6 }}>
        {selected.map((code) => {
          const missing = langs && !installed.has(code);
          return (
            <span key={code} style={{ ...chip, ...(missing ? { borderColor: "rgba(239,68,68,0.5)", color: "#fca5a5" } : {}) }}>
              {missing ? "⚠ " : ""}{nameOf(code)}
              {selected.length > 1 && (
                <button
                  type="button" title="Remove"
                  onClick={() => onChange(selected.filter((c) => c !== code))}
                  style={{ background: "transparent", border: "none", color: "#fca5a5", cursor: "pointer", fontSize: 11 }}
                >
                  ✕
                </button>
              )}
            </span>
          );
        })}
      </div>

      <div style={{ display: "flex", gap: 6 }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <NativeSelect
            value=""
            onChange={(v) => v && onChange([...selected, v])}
            options={[
              { value: "", label: addable.length ? "Add language…" : langs ? "No more languages" : "Loading…" },
              ...addable,
            ]}
          />
        </div>
        <button type="button" style={miniBtn} disabled={loading} onClick={refresh} title="Refresh installed languages">
          {loading ? "…" : "↻"}
        </button>
      </div>

      {langs && <div style={{ ...sectionNote, marginTop: 6, marginBottom: 0 }}>Available languages: {langs.length}</div>}
      {langs && selected.some((c) => !installed.has(c)) && (
        <div style={infoBox(true)}>⚠ Some selected languages are not installed. Press ↻ to drop them.</div>
      )}
      {hint && <div style={infoBox(false)}>{hint}</div>}
      {error && <div style={infoBox(true)}>⚠ {error}</div>}
    </div>
  );
}

function OriginalPreview({ asset }) {
  const [failed, setFailed] = useState(false);
  return failed ? (
    <span style={{ fontSize: 11, color: "#64748b", padding: 8 }}>Preview not available for this format.</span>
  ) : (
    <img src={imageUrl(BASE_URL, asset.id)} alt={asset.filename} style={previewImg} onError={() => setFailed(true)} />
  );
}

// ───────────────────────── main settings ─────────────────────────

export default function TesseractOcrSettings({ localData, patch }) {
  const mode = localData.config_mode || "static";
  const assets = (
    Array.isArray(localData.image_assets) && localData.image_assets.length
      ? localData.image_assets
      : localData.image_asset ? [localData.image_asset] : []
  ).map((a) => ({ ...a, id: a.id || a.asset_id })).filter((a) => a.id);
  const languages = Array.isArray(localData.languages) && localData.languages.length ? localData.languages : ["eng"];
  const pre = mergePreprocess(localData.preprocess);
  const stroke = mergeStroke(localData.stroke);
  const skew = mergeSkew(localData.skew);
  const pixel = mergePixel(localData.pixel_analysis);
  const orientation = localData.orientation_mode || "off";

  const inputRef = useRef(null);
  const [selectedId, setSelectedId] = useState(null);
  const asset = assets.find((a) => a.id === selectedId) || assets[0] || null;
  const [progress, setProgress] = useState(null);
  const [error, setError] = useState("");
  const [proc, setProc] = useState({ url: "", blob: null, loading: false, error: "" });
  const [overlay, setOverlay] = useState({ url: "", blob: null, loading: false, error: "" });

  useEffect(() => () => { if (proc.url) URL.revokeObjectURL(proc.url); }, [proc.url]);
  useEffect(() => () => { if (overlay.url) URL.revokeObjectURL(overlay.url); }, [overlay.url]);

  const setPre = (key, upd) => patch({ preprocess: { ...pre, [key]: { ...pre[key], ...upd } } });
  const setStroke = (upd) => patch({ stroke: { ...stroke, ...upd } });
  const setSkew = (upd) => patch({ skew: { ...skew, ...upd } });
  const setPixel = (upd) => patch({ pixel_analysis: { ...pixel, ...upd } });
  const threshold = pre.otsu.enabled ? "otsu" : pre.adaptive.enabled ? "adaptive" : "none";
  const setThreshold = (v) =>
    patch({ preprocess: { ...pre, otsu: { ...pre.otsu, enabled: v === "otsu" }, adaptive: { ...pre.adaptive, enabled: v === "adaptive" } } });
  const runConfig = () => ({
    languages, psm: localData.psm ?? 3, orientation_mode: orientation, osd_orientation: localData.osd_orientation !== false,
    preprocess: pre, stroke, skew, pixel_analysis: pixel, timeout_seconds: localData.timeout_seconds,
  });
  const clearProcessed = () => {
    setProc({ url: "", blob: null, loading: false, error: "" });
    setOverlay({ url: "", blob: null, loading: false, error: "" });
  };
  const onLanguages = useCallback((next) => patch({ languages: next }), []); // eslint-disable-line react-hooks/exhaustive-deps

  const saveAssets = (list) =>
    patch({ image_assets: list, image_asset: list[0] || null });

  const onPick = async (e) => {
    const files = Array.from(e.target.files || []);
    e.target.value = "";
    if (!files.length) return;
    const problems = [];
    const added = [];
    setProgress(0);
    for (const file of files) {
      if (!isImageName(file.name)) {
        problems.push(`${file.name}: unsupported type (use PNG, JPG, JPEG, BMP, TIF, TIFF or WEBP).`);
        continue;
      }
      try {
        const res = await uploadImage(BASE_URL, file, setProgress);
        added.push({
          id: res.asset_id, asset_id: res.asset_id, filename: file.name,
          size_bytes: res.size_bytes, width: res.width, height: res.height,
        });
      } catch (err) {
        problems.push(`${file.name}: ${err.message || "upload failed."}`);
      }
    }
    setError(problems.join(" "));
    setProgress(null);
    if (added.length) {
      const known = new Set(assets.map((a) => a.id));
      saveAssets([...assets, ...added.filter((a) => !known.has(a.id))]);
      setSelectedId(added[0].id);
      clearProcessed();
    }
  };

  const removeAsset = (id) => {
    saveAssets(assets.filter((a) => a.id !== id));
    if (selectedId === id) setSelectedId(null);
    clearProcessed();
  };

  const requestPreview = async (view) => {
    const res = await fetch(`${BASE_URL}/image/preview`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ asset_id: asset.id, view, config: runConfig() }),
    });
    if (!res.ok) {
      const body = await res.json().catch(() => null);
      throw new Error(body?.detail || "Could not generate the preview.");
    }
    return res.blob();
  };

  const previewProcessed = async () => {
    if (!asset?.id) return;
    setProc((p) => ({ ...p, loading: true, error: "" }));
    try {
      const blob = await requestPreview("processed");
      setProc({ url: URL.createObjectURL(blob), blob, loading: false, error: "" });
    } catch (err) {
      setProc({ url: "", blob: null, loading: false, error: err.message || "Preview failed." });
    }
  };

  const previewOverlay = async () => {
    if (!asset?.id) return;
    setOverlay((p) => ({ ...p, loading: true, error: "" }));
    try {
      const blob = await requestPreview("overlay");
      setOverlay({ url: URL.createObjectURL(blob), blob, loading: false, error: "" });
    } catch (err) {
      setOverlay({ url: "", blob: null, loading: false, error: err.message || "Overlay failed." });
    }
  };

  const exportCsv = async () => {
    if (!asset?.id) return;
    setOverlay((p) => ({ ...p, error: "" }));
    try {
      const res = await fetch(`${BASE_URL}/image/pixel-csv`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ asset_id: asset.id, config: runConfig() }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.detail || "Could not export the pixel analysis.");
      }
      downloadBlob("pixel_analysis.csv", await res.blob());
    } catch (err) {
      setOverlay((p) => ({ ...p, error: err.message || "Export failed." }));
    }
  };

  const errors = [
    mode === "static" && !assets.length && "Upload at least one image.",
    pre.adaptive.enabled && Number(pre.adaptive.block_size) % 2 === 0 && "Adaptive block size must be odd.",
    stroke.enabled && (stroke.min_width === "" || stroke.max_width === "") && "Enter minimum and maximum stroke width.",
    stroke.enabled && Number(stroke.max_width) <= Number(stroke.min_width) && "Maximum stroke width must be greater than the minimum.",
    skew.enabled && Number(skew.angle_min) >= Number(skew.angle_max) && "Angle min must be less than angle max.",
    skew.enabled && Number(skew.angle_step) <= 0 && "Angle step must be positive.",
    pixel.enabled && [pixel.box_width, pixel.box_height, pixel.stride_x, pixel.stride_y].some((v) => !(Number(v) > 0)) && "Pixel box size and stride must be greater than zero.",
    error,
  ].filter(Boolean);

  return (
    <>
      <ModeToggle mode={mode} onChange={(val) => patch({ config_mode: val })} />

            {mode === "static" ? (
        <div style={fieldWrap}>
          <div style={sectionNote}>Upload one or more images (PNG, JPG, JPEG, BMP, TIF, TIFF, WEBP). Each image is OCR'd separately.</div>
          <input ref={inputRef} type="file" accept={IMAGE_ACCEPT} multiple onChange={onPick} style={{ display: "none" }} />

          {asset && (
            <>
              <div style={previewBox}>
                <OriginalPreview key={asset.id} asset={asset} />
              </div>
              <div style={sectionNote}>
                Selected Image: {asset.filename}
                {asset.width && asset.height ? ` · ${asset.width} x ${asset.height}` : ""}
                {asset.size_bytes ? ` · ${fmtSize(asset.size_bytes)}` : ""}
              </div>
            </>
          )}

          {assets.length > 0 && (
            <div style={{ display: "flex", flexDirection: "column", gap: 4, marginBottom: 8 }}>
              {assets.map((a, i) => (
                <div
                  key={a.id}
                  onClick={() => setSelectedId(a.id)}
                  style={{
                    ...chip, cursor: "pointer", justifyContent: "space-between",
                    borderColor: a.id === asset?.id ? "#a78bfa" : "#334155",
                  }}
                >
                  <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                    {i + 1}. {a.filename}
                  </span>
                  <button
                    type="button" title="Remove"
                    onClick={(e) => { e.stopPropagation(); removeAsset(a.id); }}
                    style={{ background: "transparent", border: "none", color: "#fca5a5", cursor: "pointer", fontSize: 11 }}
                  >
                    ✕
                  </button>
                </div>
              ))}
            </div>
          )}

          {progress !== null && <div style={sectionNote}>Uploading… {progress}%</div>}
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button type="button" style={btn} disabled={progress !== null} onClick={() => inputRef.current?.click()}>
              {assets.length ? "Add Images" : "Choose Images"}
            </button>
            {assets.length > 1 && (
              <button type="button" style={btn} onClick={() => { saveAssets([]); setSelectedId(null); clearProcessed(); }}>Remove All</button>
            )}
            {asset && (
              <a style={{ ...btn, textDecoration: "none" }} href={`${BASE_URL}/image/${asset.id}/content?download=true`}>Save Original</a>
            )}
          </div>
          {assets.length > 1 && (
            <div style={{ ...sectionNote, marginTop: 6, marginBottom: 0 }}>
              Previews and CSV export use the selected image; a run processes all {assets.length}.
            </div>
          )}
        </div>
      ) : (
        <div style={sectionNote}>
          Dynamic: the image is resolved at run time from Input Value Mapping (target "Image"), an image attached to the
          Start node or Playground, or a connected node. Several images are processed one by one. The uploaded static images are kept but not used.
        </div>
      )}

      <LanguagePicker selected={languages} onChange={onLanguages} />

      <SelectField
        label="Page Segmentation Mode"
        value={String(localData.psm ?? 3)}
        onChange={(val) => patch({ psm: Number(val) })}
        options={PSM_OPTIONS.map((o) => ({ value: String(o.value), label: o.label }))}
      />

      <Section title="Preprocessing (Advanced)">
        <Opt label="Upscale (skipped for images ≥ 2000 px)" enabled={pre.upscale.enabled} onToggle={(v) => setPre("upscale", { enabled: v })}>
          <NumInput label="Factor (1–4)" value={pre.upscale.factor} min={1} max={4} step={0.5} onChange={(v) => setPre("upscale", { factor: v })} />
        </Opt>
        <Opt label="Grayscale" enabled={pre.grayscale.enabled} onToggle={(v) => setPre("grayscale", { enabled: v })} />
        <Opt label="Denoise" enabled={pre.denoise.enabled} onToggle={(v) => setPre("denoise", { enabled: v })}>
          <NumInput label="Strength (1–30)" value={pre.denoise.strength} min={1} max={30} onChange={(v) => setPre("denoise", { strength: v })} />
        </Opt>
        <Opt label="Sharpen" enabled={pre.sharpen.enabled} onToggle={(v) => setPre("sharpen", { enabled: v })}>
          <NumInput label="Strength (0.1–5)" value={pre.sharpen.strength} min={0.1} max={5} step={0.1} onChange={(v) => setPre("sharpen", { strength: v })} />
        </Opt>
        <Opt label="Contrast enhancement" enabled={pre.contrast.enabled} onToggle={(v) => setPre("contrast", { enabled: v })}>
          <NumInput label="Factor (1–3)" value={pre.contrast.factor} min={1} max={3} step={0.1} onChange={(v) => setPre("contrast", { factor: v })} />
        </Opt>
        <Opt label="CLAHE" enabled={pre.clahe.enabled} onToggle={(v) => setPre("clahe", { enabled: v })}>
          <NumInput label="Clip limit (1–10)" value={pre.clahe.clip_limit} min={1} max={10} step={0.5} onChange={(v) => setPre("clahe", { clip_limit: v })} />
          <NumInput label="Tile size (2–32)" value={pre.clahe.tile_size} min={2} max={32} onChange={(v) => setPre("clahe", { tile_size: v })} />
        </Opt>
        <div style={{ marginTop: 8 }}>
          <SelectField
            label="Threshold"
            value={threshold}
            onChange={setThreshold}
            options={[{ value: "none", label: "None" }, { value: "otsu", label: "Otsu" }, { value: "adaptive", label: "Adaptive" }]}
          />
          {threshold === "adaptive" && (
            <>
              <NumInput label="Block size (odd, 3–99)" value={pre.adaptive.block_size} min={3} max={99} step={2} onChange={(v) => setPre("adaptive", { block_size: v })} />
              <NumInput label="Constant (-50–50)" value={pre.adaptive.constant} min={-50} max={50} onChange={(v) => setPre("adaptive", { constant: v })} />
            </>
          )}
        </div>
        <div style={{ ...sectionNote, marginTop: 10, marginBottom: 0 }}>
          Applied to an in-memory copy only. The original image is never changed.
        </div>
      </Section>

      <Section title="Orientation / Skew">
        <SelectField label="Orientation Mode" value={orientation} onChange={(val) => patch({ orientation_mode: val })} options={ORIENTATION_OPTIONS} />
        <label style={checkRow}>
          <input type="checkbox" checked={localData.osd_orientation !== false} onChange={(e) => patch({ osd_orientation: e.target.checked })} />
          OSD orientation (Whole-page mode)
        </label>
        <div style={{ ...sectionNote, marginTop: 6 }}>
          Region-wise Auto rotates each text region to its most readable angle and reflows the regions top-to-bottom.
          Whole-page OSD rotates the page using Tesseract orientation detection (needs osd.traineddata).
        </div>
        <Opt label="Fine skew detection" enabled={skew.enabled} onToggle={(v) => setSkew({ enabled: v })}>
          <NumInput label="Angle min (°)" value={skew.angle_min} min={-180} max={180} onChange={(v) => setSkew({ angle_min: v })} />
          <NumInput label="Angle max (°)" value={skew.angle_max} min={-180} max={180} onChange={(v) => setSkew({ angle_max: v })} />
          <NumInput label="Angle step (°)" value={skew.angle_step} min={0.01} max={90} step={0.1} onChange={(v) => setSkew({ angle_step: v })} />
        </Opt>
      </Section>

      <Section title="Pixel Box / Stride Analysis">
        <Opt label="Pixel box analysis" enabled={pixel.enabled} onToggle={(v) => setPixel({ enabled: v })}>
          <NumInput label="Box width (px)" value={pixel.box_width} min={1} onChange={(v) => setPixel({ box_width: v })} />
          <NumInput label="Box height (px)" value={pixel.box_height} min={1} onChange={(v) => setPixel({ box_height: v })} />
          <NumInput label="Stride X (px)" value={pixel.stride_x} min={1} onChange={(v) => setPixel({ stride_x: v })} />
          <NumInput label="Stride Y (px)" value={pixel.stride_y} min={1} onChange={(v) => setPixel({ stride_y: v })} />
          <NumInput label="Pixel threshold (0–255)" value={pixel.pixel_threshold} min={0} max={255} onChange={(v) => setPixel({ pixel_threshold: v })} />
          <NumInput label="Min box density (%)" value={pixel.density_threshold} min={0} max={100} step={0.5} onChange={(v) => setPixel({ density_threshold: v })} />
          <div style={{ marginTop: 8 }}>
            <label style={checkRow}>
              <input type="checkbox" checked={!!pixel.show_boxes} onChange={(e) => setPixel({ show_boxes: e.target.checked })} />
              Show box overlay
            </label>
          </div>
        </Opt>
        <div style={{ ...sectionNote, marginTop: 8 }}>
          Results are returned as "Pixel Box Analysis" (box coordinates on the oriented image, before preprocessing).
        </div>
        {mode === "static" && asset?.id && pixel.enabled && (
          <>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <button type="button" style={btn} disabled={overlay.loading} onClick={previewOverlay}>
                {overlay.loading ? "Analysing…" : "Preview overlay"}
              </button>
              <button type="button" style={btn} onClick={exportCsv}>Export Pixel CSV</button>
              {overlay.url && <button type="button" style={{ ...btn, ...miniBtnDanger }} onClick={() => setOverlay({ url: "", blob: null, loading: false, error: "" })}>Clear</button>}
            </div>
            {overlay.url && (
              <>
                <div style={{ ...lbl, marginTop: 10 }}>Overlay preview</div>
                <div style={previewBox}><img src={overlay.url} alt="Pixel boxes" style={previewImg} /></div>
              </>
            )}
            {overlay.error && <div style={infoBox(true)}>⚠ {overlay.error}</div>}
          </>
        )}
      </Section>

      <Section title="Bold Character Stroke Width">
        <Opt label="Enable" enabled={stroke.enabled} onToggle={(v) => setStroke({ enabled: v })}>
          <NumInput label="Minimum Stroke Width (px)" value={stroke.min_width} min={0} max={200} step={0.5} onChange={(v) => setStroke({ min_width: v })} />
          <NumInput label="Maximum Stroke Width (px)" value={stroke.max_width} min={0.5} max={200} step={0.5} onChange={(v) => setStroke({ max_width: v })} />
          <div style={{ marginTop: 8 }}>
            <label style={checkRow}>
              <input type="checkbox" checked={!!stroke.normalize} onChange={(e) => setStroke({ normalize: e.target.checked })} />
              Normalize After Processing
            </label>
          </div>
        </Opt>
        <div style={{ ...sectionNote, marginTop: 10, marginBottom: 0 }}>
          Estimates stroke width (distance transform) per text region. With Normalize on, regions whose width is inside the range are thinned before orientation detection and OCR; otherwise width is only measured.
        </div>
      </Section>

      <Section title="Processed Image">
        <label style={checkRow}>
          <input type="checkbox" checked={!!localData.save_processed_image} onChange={(e) => patch({ save_processed_image: e.target.checked })} />
          Save processed image on run
        </label>
        <div style={{ ...sectionNote, marginTop: 6 }}>
          Stored in PostgreSQL as a new asset (output: Processed Image Asset ID). The original is never replaced.
        </div>
        {mode === "static" && asset?.id && (
          <>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <button type="button" style={btn} disabled={proc.loading} onClick={previewProcessed}>
                {proc.loading ? "Processing…" : "Preview processed image"}
              </button>
              {proc.blob && (
                <button type="button" style={btn} onClick={() => downloadBlob(`${asset.filename.replace(/\.[^.]+$/, "")}_processed.png`, proc.blob)}>
                  Download
                </button>
              )}
              {proc.url && <button type="button" style={{ ...btn, ...miniBtnDanger }} onClick={clearProcessed}>Clear</button>}
            </div>
            {proc.url && (
              <>
                <div style={{ ...lbl, marginTop: 10 }}>Processed preview</div>
                <div style={previewBox}><img src={proc.url} alt="Processed" style={previewImg} /></div>
              </>
            )}
            {proc.error && <div style={infoBox(true)}>⚠ {proc.error}</div>}
          </>
        )}
        <NumInput label="OCR timeout (seconds)" value={localData.timeout_seconds ?? 120} min={5} max={600} onChange={(v) => patch({ timeout_seconds: v })} />
      </Section>

      <div style={sectionNote}>
        Changes apply to the node immediately; use Save in the toolbar to persist the workflow.
      </div>

      {errors.map((e) => (
        <div key={e} style={infoBox(true)}>⚠ {e}</div>
      ))}
    </>
  );
}