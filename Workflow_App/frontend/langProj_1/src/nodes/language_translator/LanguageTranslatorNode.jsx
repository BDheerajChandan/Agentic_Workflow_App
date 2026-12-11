// src/nodes/language_translator/LanguageTranslatorNode.jsx

import React from "react";
import BaseNode from "../../registry/BaseNode";
import useNodeData from "../../registry/useNodeData";

const line = { fontSize: 11, opacity: 0.85, wordBreak: "break-word" };

export default function LanguageTranslatorNode({ id }) {
  const data = useNodeData(id) || {};
  const mode = data.config_mode === "dynamic" ? "Dynamic" : "Static";
  const targets = Array.isArray(data.target_languages) ? data.target_languages : [];
  const preview = targets.slice(0, 3).join(", ") + (targets.length > 3 ? ` +${targets.length - 3}` : "");

  return (
    <BaseNode
      icon="🌐"
      title="Language Translator"
      subtitle="Click to configure"
      accent="#818cf8"
      accentText="#c7d2fe"
      gradient="linear-gradient(135deg, #1e1b4b 0%, #312e81 100%)"
      handleBorder="#1e1b4b"
      shadow="rgba(129,140,248,0.25)"
    >
      <div style={line}>Input: {mode}</div>
      <div style={line}>
        Targets: {targets.length}
        {targets.length > 0 && ` (${preview})`}
      </div>
    </BaseNode>
  );
}
