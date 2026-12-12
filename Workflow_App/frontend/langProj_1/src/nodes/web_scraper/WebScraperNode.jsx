// src/nodes/web_scraper/WebScraperNode.jsx

import React from "react";
import BaseNode from "../../registry/BaseNode";
import useNodeData from "../../registry/useNodeData";
import { TECHNIQUES } from "../../registry/settings/webScraperSettings";

const line = { fontSize: 11, opacity: 0.85, wordBreak: "break-word" };

export default function WebScraperNode({ id }) {
  const data = useNodeData(id) || {};
  const dynamic = data.config_mode === "dynamic";
  const tech = TECHNIQUES.find((t) => t.value === data.technique)?.label || "Not selected";
  const url = (data.input_value || "").trim();

  return (
    <BaseNode
      icon="🕸️"
      title="Web Scraper"
      subtitle="Click to configure"
      accent="#34d399"
      accentText="#a7f3d0"
      gradient="linear-gradient(135deg, #022c22 0%, #064e3b 100%)"
      handleBorder="#022c22"
      shadow="rgba(52,211,153,0.25)"
    >
      <div style={line}>Input: {dynamic ? "Dynamic" : "Static"}</div>
      <div style={line}>Technique: {tech}</div>
      {!dynamic && url && <div style={line}>URL: {url.length > 28 ? url.slice(0, 28) + "…" : url}</div>}
      <div style={line}>
        Retry: {data.retry_value ?? 3} · Timeout: {data.timeout_seconds ?? 30}s
      </div>
      <div style={line}>
        Max chars: {data.max_characters ?? 10000} · Save: {data.save_download === false ? "Off" : "On"}
      </div>
    </BaseNode>
  );
}