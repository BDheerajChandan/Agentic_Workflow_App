// src/components/MessageBubble.jsx

import React from "react";
import ReactMarkdown from "react-markdown";
import InteractionCard from "./hitl/HitlCards";
import { API_BASE } from "../services/botApi";
import { imageUrl } from "../utils/uploadImage";

const fmtSize = (n) =>
  n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round((n || 0) / 1024))} KB`;

const mdComponents = {
  a: ({ node, ...props }) => <a {...props} target="_blank" rel="noreferrer noopener" />,
};

// Workflow replies that are JSON (e.g. Tesseract OCR results keyed by filename) are shown structured.
function parseJsonReply(content) {
  const s = (content || "").trim();
  if (!s || (s[0] !== "{" && s[0] !== "[")) return null;
  try {
    const v = JSON.parse(s);
    return v !== null && typeof v === "object" ? v : null;
  } catch {
    return null;
  }
}

const isPlainObject = (v) => v !== null && typeof v === "object" && !Array.isArray(v);

function JsonBlock({ value }) {
  const pretty = JSON.stringify(value, null, 2);
  const grouped =
    isPlainObject(value) &&
    Object.keys(value).length > 0 &&
    Object.values(value).every(isPlainObject);

  const copy = () => navigator.clipboard?.writeText(pretty).catch(() => {});
  const download = () => {
    const url = URL.createObjectURL(new Blob([pretty], { type: "application/json" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = "response.json";
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="json-wrap">
      <div className="json-actions">
        <span className="json-label">JSON{grouped ? ` · ${Object.keys(value).length} item(s)` : ""}</span>
        <button type="button" className="json-btn" onClick={copy}>Copy</button>
        <button type="button" className="json-btn" onClick={download}>Download</button>
      </div>
      {grouped ? (
        Object.entries(value).map(([key, v], i) => (
          <details key={key} className="json-item" open={i === 0}>
            <summary className="json-key">{key}</summary>
            <pre className="json-pre">{JSON.stringify(v, null, 2)}</pre>
          </details>
        ))
      ) : (
        <pre className="json-pre">{pretty}</pre>
      )}
    </div>
  );
}

export default function MessageBubble({ message, onRespond, onRetry }) {
  const isUser = message.role === "user";
  const interaction = message.meta?.interaction;
  const files = message.meta?.files;
  const images = message.meta?.images;
  const audio = message.meta?.audio;
  const isError = message.error || message.meta?.error;
  const time = message.created_at
    ? new Date(message.created_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
    : "";

  if (interaction) {
    return (
      <div className="bubble-row bubble-row-bot">
        <div className="bubble bubble-card">
          <InteractionCard
            interaction={interaction}
            onSubmit={(response) => onRespond(interaction.pause_id, { response })}
            onCancel={() => onRespond(interaction.pause_id, { cancelled: true })}
          />
        </div>
      </div>
    );
  }

  const attachmentNames = [
    ...(files || []).map((f) => f.file_name),
    ...(images || []).map((a) => a.filename || a.asset_id),
    ...(audio || []).map((a) => a.filename || a.asset_id),
  ].join(", ");
  const onlyAttachmentText = attachmentNames && message.content === attachmentNames;

  const waiting = message.streaming && !message.content;
  const json = !isUser && !isError && !message.streaming ? parseJsonReply(message.content) : null;
  const renderMarkdown = !isUser && !isError && !!message.content && !json;

  return (
    <div className={`bubble-row ${isUser ? "bubble-row-user" : "bubble-row-bot"}`}>
      <div className={`bubble ${isUser ? "bubble-user" : isError ? "bubble-error" : "bubble-bot"} ${json ? "bubble-wide" : ""}`}>
        <div className="bubble-role">{isUser ? "You" : isError ? "Error" : "Bot"}</div>

        {waiting && <div className="bubble-loading">Running workflow…</div>}

        {json ? (
          <JsonBlock value={json} />
        ) : (
          message.content && !onlyAttachmentText && (
            renderMarkdown ? (
              <div className="bubble-text bubble-md">
                <ReactMarkdown components={mdComponents}>{message.content}</ReactMarkdown>
              </div>
            ) : (
              <div className="bubble-text">{message.content}</div>
            )
          )
        )}

        {message.streaming && message.content && <span className="stream-caret">▍</span>}

        {images?.length > 0 && (
          <div className="bubble-images">
            {images.map((a) => (
              <a
                key={a.asset_id}
                href={imageUrl(API_BASE, a.asset_id)}
                target="_blank"
                rel="noreferrer noopener"
                className="bubble-thumb"
                title={a.width && a.height ? `${a.filename} (${a.width} x ${a.height})` : a.filename}
              >
                <img src={imageUrl(API_BASE, a.asset_id)} alt={a.filename || "image"} loading="lazy" />
                <span>{a.filename}</span>
              </a>
            ))}
          </div>
        )}

        {(files?.length > 0 || audio?.length > 0) && (
          <div className="bubble-files">
            {(files || []).map((f) => (
              <div key={f.file_id}>📄 {f.file_name} · {fmtSize(f.size_bytes)}</div>
            ))}
            {(audio || []).map((a) => (
              <div key={a.asset_id}>🎵 {a.filename || a.asset_id}{a.size_bytes ? ` · ${fmtSize(a.size_bytes)}` : ""}</div>
            ))}
          </div>
        )}

        {message.stopped && <div className="bubble-note">■ Generation stopped (partial response, not saved)</div>}

        {message.retryable && onRetry && (
          <button className="btn btn-ghost btn-sm retry-btn" onClick={() => onRetry(message.retry)}>
            ⟳ Retry
          </button>
        )}

        {time && !message.streaming && <div className="bubble-time">{time}</div>}
      </div>
    </div>
  );
}