// src/registry/settings/ExpandableText.jsx
// Maximize (full-window editor) support for every text field in the Settings panel.

import React, { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { lbl } from "./styles";

const maxBtn = {
  padding: "2px 7px", borderRadius: 6,
  border: "1px solid #1e293b", background: "#0f172a",
  color: "#94a3b8", fontSize: 12, lineHeight: 1.2, cursor: "pointer", flexShrink: 0,
};

export function MaximizeButton({ onClick, style }) {
  return (
    <button
      type="button"
      title="Maximize"
      onClick={onClick}
      style={{ ...maxBtn, ...style }}
    >
      ⛶
    </button>
  );
}

export function TextEditorModal({ label, value, onChange, placeholder, onClose }) {
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return createPortal(
    <div
      style={{
        position: "fixed", inset: 0, zIndex: 5000,
        background: "rgba(2,6,23,0.75)",
        display: "flex", alignItems: "center", justifyContent: "center",
      }}
      onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}
    >
      <div
        style={{
          width: "min(1000px, 92vw)", height: "min(720px, 88vh)",
          background: "#0a0f1e", border: "1px solid #1e293b", borderRadius: 12,
          boxShadow: "0 20px 60px rgba(0,0,0,0.6)",
          display: "flex", flexDirection: "column", overflow: "hidden",
        }}
      >
        <div
          style={{
            display: "flex", justifyContent: "space-between", alignItems: "center",
            padding: "12px 16px", borderBottom: "1px solid #1e293b",
          }}
        >
          <span style={{ ...lbl, margin: 0, fontSize: 12 }}>{label || "Edit text"}</span>
          <button
            type="button"
            onClick={onClose}
            style={{ ...maxBtn, fontSize: 12, padding: "4px 12px" }}
            title="Close (Esc)"
          >
            ✕ Close
          </button>
        </div>
        <textarea
          autoFocus
          value={value ?? ""}
          placeholder={placeholder}
          onChange={(e) => onChange(e.target.value)}
          spellCheck={false}
          style={{
            flex: 1, width: "100%", boxSizing: "border-box",
            padding: 16, resize: "none", outline: "none",
            background: "#0f172a", color: "#e2e8f0", border: "none",
            fontSize: 14, lineHeight: 1.6,
            fontFamily: "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace",
          }}
        />
      </div>
    </div>,
    document.body
  );
}

// Label row with a maximize button on the right; owns the modal open state.
export function useMaximize({ label, value, onChange, placeholder }) {
  const [open, setOpen] = useState(false);
  const button = <MaximizeButton onClick={() => setOpen(true)} />;
  const modal = open ? (
    <TextEditorModal
      label={label}
      value={value}
      placeholder={placeholder}
      onChange={onChange}
      onClose={() => setOpen(false)}
    />
  ) : null;
  return { button, modal };
}

// Drop-in text <input> with a maximize button beside it (for raw inputs).
export function ExpandableInput({ label, value, onChange, placeholder, style, inputProps = {} }) {
  const { button, modal } = useMaximize({ label, value, onChange, placeholder });
  return (
    <>
      <div style={{ display: "flex", gap: 6, flex: 1, minWidth: 0 }}>
        <input
          {...inputProps}
          value={value ?? ""}
          placeholder={placeholder}
          onChange={(e) => onChange(e.target.value)}
          style={{ flex: 1, minWidth: 0, ...style }}
        />
        {button}
      </div>
      {modal}
    </>
  );
}
