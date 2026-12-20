// src/nodes/tesseract_ocr/TesseractOcrNode.jsx

import React from "react";
import BaseNode from "../../registry/BaseNode";

export default function TesseractOcrNode() {
  return (
    <BaseNode
      icon="🔤"
      title="Tesseract OCR"
      subtitle="Click to configure"
      accent="#a78bfa"
      accentText="#ddd6fe"
      gradient="linear-gradient(135deg, #2e1065 0%, #4c1d95 100%)"
      handleBorder="#2e1065"
      shadow="rgba(167,139,250,0.25)"
    />
  );
}
