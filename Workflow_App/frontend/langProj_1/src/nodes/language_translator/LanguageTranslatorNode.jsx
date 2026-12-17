// src/nodes/language_translator/LanguageTranslatorNode.jsx

import React from "react";
import BaseNode from "../../registry/BaseNode";

export default function LanguageTranslatorNode() {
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
    />
  );
}