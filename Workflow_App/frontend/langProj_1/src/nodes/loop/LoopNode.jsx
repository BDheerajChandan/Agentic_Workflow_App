// src/nodes/loop/LoopNode.jsx

import React from "react";
import BaseNode from "../../registry/BaseNode";
import useNodeData from "../../registry/useNodeData";

export default function LoopNode({ id }) {
  const data = useNodeData(id) || {};
  const input = (data.input || "").trim();
  const mode = data.mode || "replace";

  return (
    <BaseNode
      icon="↻"
      title="Loop"
      subtitle="For each item"
      accent="#f97316"
      accentText="#fdba74"
      gradient="linear-gradient(135deg, #431407 0%, #7c2d12 100%)"
      handleBorder="#431407"
      shadow="rgba(249,115,22,0.25)"
      handles={[
        { id: "item", tag: "EACH", label: "Each Item", sub: "Runs once per item", color: "#fdba74" },
        { id: "done", tag: "DONE", label: "Loop Output", sub: `Mode: ${mode}`, color: "#4ade80" },
      ]}
      layoutKey={mode}
    >
      <div
        title={input || "Uses the incoming value"}
        style={{ fontSize: 11, color: "#e2e8f0", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}
      >
        Input: {input || "(incoming value)"}
      </div>
    </BaseNode>
  );
}