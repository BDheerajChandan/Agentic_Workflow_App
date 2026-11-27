// src/nodes/ollama/OllamaNode.jsx

import React from "react";
import BaseNode from "../../registry/BaseNode";
import useNodeData from "../../registry/useNodeData";

const TASK_LABEL = {
  generate: "Generate",
  retrieve: "Retrieve",
  retrieve_generate: "Retrieve + Generate",
};

export default function OllamaNode({ id }) {
  const data = useNodeData(id);
  const task = data?.task || "generate";
  const model = task === "retrieve" ? data?.embedding_model : data?.chat_model;
  return (
    <BaseNode
      icon="🦙"
      title="Ollama"
      subtitle={model ? `${TASK_LABEL[task]} · ${model}` : TASK_LABEL[task]}
      accent="#cbd5e1"
      accentText="#e2e8f0"
      gradient="linear-gradient(135deg, #111827 0%, #1e293b 100%)"
      handleBorder="#111827"
      shadow="rgba(203,213,225,0.2)"
    />
  );
}
