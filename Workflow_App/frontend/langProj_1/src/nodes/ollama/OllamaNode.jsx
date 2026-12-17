// src/nodes/ollama/OllamaNode.jsx

import React from "react";
import BaseNode from "../../registry/BaseNode";

export default function OllamaNode() {
  return (
    <BaseNode
      icon="🦙"
      title="Ollama"
      subtitle="Click to configure"
      accent="#cbd5e1"
      accentText="#e2e8f0"
      gradient="linear-gradient(135deg, #111827 0%, #1e293b 100%)"
      handleBorder="#111827"
      shadow="rgba(203,213,225,0.2)"
    />
  );
}