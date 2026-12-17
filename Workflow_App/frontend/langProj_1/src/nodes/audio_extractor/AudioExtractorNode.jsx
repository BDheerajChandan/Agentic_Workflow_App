// src/nodes/audio_extractor/AudioExtractorNode.jsx

import React from "react";
import BaseNode from "../../registry/BaseNode";

export default function AudioExtractorNode() {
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
    />
  );
}