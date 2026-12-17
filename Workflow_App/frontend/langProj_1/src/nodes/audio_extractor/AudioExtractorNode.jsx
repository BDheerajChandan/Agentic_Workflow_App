// src/nodes/audio_extractor/AudioExtractorNode.jsx

import React from "react";
import BaseNode from "../../registry/BaseNode";
import useNodeData from "../../registry/useNodeData";

const line = { fontSize: 11, opacity: 0.85, wordBreak: "break-word" };
const cap = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : "");

export default function AudioExtractorNode({ id }) {
  const data = useNodeData(id) || {};
  const dynamic = data.config_mode === "dynamic";
  const file = data.audio_asset?.filename;
  const ready = dynamic || !!data.audio_asset?.id;

  return (
    <BaseNode
      icon="🎙️"
      title="Audio Extractor"
      subtitle="Click to configure"
      accent="#f472b6"
      accentText="#fbcfe8"
      gradient="linear-gradient(135deg, #500724 0%, #831843 100%)"
      handleBorder="#500724"
      shadow="rgba(244,114,182,0.25)"
    >
      <div style={line}>Input: {dynamic ? "Dynamic" : "Static"}</div>
      {!dynamic && <div style={line}>File: {file || "None uploaded"}</div>}
      <div style={line}>Model: {cap(data.model || "small")}</div>
      <div style={line}>Status: {ready ? "Ready" : "Not Configured"}</div>
    </BaseNode>
  );
}