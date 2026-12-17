// src/nodes/web_scraper/WebScraperNode.jsx

import React from "react";
import BaseNode from "../../registry/BaseNode";

export default function WebScraperNode() {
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
    />
  );
}