// src/registry/settings/ollamaSettings.jsx

import React, { useState } from "react";
import { listOllamaModels } from "../../services/api";
import { Field, SelectField, TextAreaField } from "./fields";
import {
  fieldWrap, lbl, miniBtn, miniBtnDisabled, infoBox, sectionNote,
} from "./styles";

const TASKS = [
  { value: "generate",          label: "Generate (chat model)" },
  { value: "retrieve",          label: "Retrieve (embedding model)" },
  { value: "retrieve_generate", label: "Retrieve + Generate" },
];

const LOCALITY = [
  { value: "local",    label: "Local (file / folder)" },
  { value: "nonlocal", label: "Non-Local (URL / path)" },
];

const SOURCE_TYPES = [
  { value: "",     label: "Auto-detect" },
  { value: "pdf",  label: "PDF" },
  { value: "docx", label: "DOCX" },
  { value: "pptx", label: "PPTX" },
  { value: "txt",  label: "TXT" },
  { value: "html", label: "HTML" },
  { value: "url",  label: "URL / Web page" },
];

const ENGINES = [
  { value: "server", label: "Ollama Server" },
  { value: "local",  label: "Ollama Local" },
];

// Keeps the last fetched list (per tab) while the panel is closed / re-opened.
const cachedModels = { server: null, local: null };

function ModelSelect({ label, value, onChange, models, fetched }) {
  const list = [...models];
  if (value && !list.includes(value)) list.unshift(value);
  return (
    <div style={fieldWrap}>
      <label style={lbl}>{label}</label>
      <div style={{ position: "relative", width: "100%" }}>
        <select
          value={value || ""}
          onChange={(e) => onChange(e.target.value)}
          style={{
            width: "100%", padding: "8px 32px 8px 10px", borderRadius: 8,
            background: "#0f172a", color: "#e2e8f0", border: "1px solid #1e293b",
            fontSize: 12, cursor: "pointer", outline: "none", appearance: "none",
            WebkitAppearance: "none", MozAppearance: "none",
            boxSizing: "border-box", fontFamily: "inherit",
          }}
        >
          <option value="">
            {list.length ? "— Select model —" : fetched ? "No models available" : "Click “Fetch local models”"}
          </option>
          {list.map((m) => (
            <option key={m} value={m}>{m}</option>
          ))}
        </select>
        <span
          style={{
            position: "absolute", right: 10, top: "50%", transform: "translateY(-50%)",
            color: "#475569", fontSize: 10, pointerEvents: "none",
          }}
        >
          ▼
        </span>
      </div>
    </div>
  );
}

export default function OllamaSettings({ localData, patch }) {
  const [infos, setInfos] = useState({ ...cachedModels });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const engine = localData.ollama_engine === "local" ? "local" : "server";
  const info = infos[engine];

  const task = localData.task || "generate";
  const locality = localData.source_locality || "nonlocal";
  const needsChat = task === "generate" || task === "retrieve_generate";
  const needsEmbed = task === "retrieve" || task === "retrieve_generate";

  const fetchModels = async () => {
    setLoading(true);
    setError("");
    try {
      const res = await listOllamaModels(engine);
      cachedModels[engine] = res;
      setInfos((prev) => ({ ...prev, [engine]: res }));
    } catch (err) {
      setError(err?.response?.data?.detail || "Failed to reach the backend.");
    } finally {
      setLoading(false);
    }
  };

  const all = info?.models || [];
  const chatModels = info?.chat_models?.length ? info.chat_models : all;
  const embedModels = info?.embedding_models?.length ? info.embedding_models : all;
  const fetched = !!info;
  const noModels = fetched && all.length === 0;

  return (
    <>
      <div style={{ display: "flex", gap: 6, marginBottom: 12 }}>
        {ENGINES.map((t) => (
          <button
            key={t.value}
            type="button"
            onClick={() => { setError(""); patch({ ollama_engine: t.value }); }}
            style={{
              flex: 1, padding: "7px 0", borderRadius: 7, border: "1px solid",
              fontSize: 11, fontWeight: 600, cursor: "pointer",
              background:  engine === t.value ? "#0284c7" : "#0f172a",
              color:       engine === t.value ? "#fff"    : "#64748b",
              borderColor: engine === t.value ? "#0284c7" : "#1e293b",
            }}
          >
            {t.label}
          </button>
        ))}
      </div>

      <div style={sectionNote}>
        {engine === "server"
          ? "Server: uses the Ollama app/server (ollama list + local HTTP API)."
          : "Local: uses the Python package. Install once with: pip install ollama"}
      </div>

      <SelectField
        label="Task"
        value={task}
        onChange={(val) => patch({ task: val })}
        options={TASKS}
      />

      <div style={fieldWrap}>
        <button
          type="button"
          onClick={fetchModels}
          disabled={loading}
          style={{ ...miniBtn, width: "100%", padding: "8px 10px", ...(loading ? miniBtnDisabled : {}) }}
        >
          {loading ? "Running ollama list…" : "⟳ Fetch local models"}
        </button>
        {error && <div style={infoBox(true)}>⚠ {error}</div>}
        {info?.message && <div style={infoBox(true)}>⚠ {info.message}</div>}
        {fetched && !info.error && all.length > 0 && (
          <div style={infoBox(false)}>
            ✓ {all.length} model(s) found · {info.source}
          </div>
        )}
      </div>

      {needsChat && (
        <ModelSelect
          label="Ollama Model"
          value={localData.chat_model}
          onChange={(val) => patch({ chat_model: val })}
          models={chatModels}
          fetched={fetched}
        />
      )}

      {needsEmbed && (
        <ModelSelect
          label="Embedding Model"
          value={localData.embedding_model}
          onChange={(val) => patch({ embedding_model: val })}
          models={embedModels}
          fetched={fetched}
        />
      )}

      {noModels && (
        <div style={sectionNote}>
          No local models available. You can still write the prompts below; download a model
          with <code>ollama pull &lt;model&gt;</code> and fetch again.
        </div>
      )}

      {needsEmbed && (
        <>
          <SelectField
            label="Data Source"
            value={locality}
            onChange={(val) => patch({ source_locality: val })}
            options={LOCALITY}
          />
          <Field
            label={locality === "local" ? "Path (file / folder / comma-separated)" : "Source (path or URL)"}
            value={localData.source}
            onChange={(val) => patch({ source: val, local_path: val })}
            placeholder={locality === "local" ? "/path/to/file.pdf  or  /path/to/folder" : "https://...  or  /abs/path/file.pdf"}
          />
          {locality === "nonlocal" && (
            <SelectField
              label="Source type"
              value={localData.source_type || ""}
              onChange={(val) => patch({ source_type: val })}
              options={SOURCE_TYPES}
            />
          )}
          <Field label="Chunk size" type="number" value={localData.chunk_size} onChange={(val) => patch({ chunk_size: val })} />
          <Field label="Chunk overlap" type="number" value={localData.chunk_overlap} onChange={(val) => patch({ chunk_overlap: val })} />
          <Field label="k (top docs)" type="number" value={localData.k} onChange={(val) => patch({ k: val })} />
        </>
      )}

      {needsChat && (
        <>
          <TextAreaField
            label="System Prompt"
            value={localData.system_prompt}
            onChange={(val) => patch({ system_prompt: val })}
            placeholder="Enter system prompt…"
            rows={4}
          />
          <TextAreaField
            label="User Prompt"
            value={localData.user_prompt}
            onChange={(val) => patch({ user_prompt: val })}
            placeholder="Enter user prompt… (use {question} for the question, {context} for retrieved context)"
            rows={4}
          />
          <Field
            label="Temperature"
            type="number"
            value={localData.temperature}
            onChange={(val) => patch({ temperature: val })}
          />
        </>
      )}
    </>
  );
}
