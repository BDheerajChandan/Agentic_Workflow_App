// src/registry/settings/webScraperSettings.jsx

import React from "react";
import { Field, SelectField, ModeToggle } from "./fields";
import { checkRow, fieldWrap, infoBox, sectionNote, variableBox } from "./styles";

export const TECHNIQUES = [
  { value: "requests", label: "Requests" },
  { value: "httpx", label: "HTTPX" },
  { value: "aiohttp", label: "AIOHTTP" },
  { value: "beautifulsoup", label: "BeautifulSoup" },
  { value: "newspaper3k", label: "Newspaper3k" },
  { value: "lxml_html_clean", label: "LXML HTML Cleaner" },
  { value: "html5lib", label: "HTML5Lib" },
  { value: "trafilatura", label: "Trafilatura" },
  { value: "readability", label: "Readability" },
  { value: "goose3", label: "Goose3" },
  { value: "feedparser", label: "Feedparser" },
  { value: "scrapy", label: "Scrapy" },
  { value: "selenium", label: "Selenium" },
];

const isWholeAtLeast = (v, min, max) => {
  const n = Number(v);
  return Number.isInteger(n) && n >= min && (max == null || n <= max);
};

export default function WebScraperSettings({ localData, patch }) {
  const mode = localData.config_mode || "static";
  const retries = localData.retry_value ?? 3;
  const timeout = localData.timeout_seconds ?? 30;
  const maxChars = localData.max_characters ?? 10000;
  const save = localData.save_download !== false;
  const url = (localData.input_value || "").trim();

  const errors = [
    !localData.technique && "Select a scraping technique.",
    mode === "static" && !url && "URL is required.",
    mode === "static" && url && !/^https?:\/\/\S+$/i.test(url) && "URL must start with http:// or https://.",
    !isWholeAtLeast(retries, 0, 10) && "Retry Value must be a whole number from 0 to 10.",
    !isWholeAtLeast(timeout, 1, 300) && "Timeout Seconds must be a whole number from 1 to 300.",
    !isWholeAtLeast(maxChars, 1) && "Maximum Text Characters must be a positive whole number.",
  ].filter(Boolean);

  return (
    <>
      <ModeToggle mode={mode} onChange={(val) => patch({ config_mode: val })} />

      <SelectField
        label="Scraping Technique *"
        value={localData.technique || ""}
        onChange={(val) => patch({ technique: val })}
        options={[{ value: "", label: "Select a technique" }, ...TECHNIQUES]}
      />

      {mode === "static" ? (
        <Field
          label="URL *"
          value={localData.input_value}
          onChange={(val) => patch({ input_value: val })}
          placeholder="https://example.com"
        />
      ) : (
        <div style={sectionNote}>
          Dynamic: the URL is resolved at run time from Input Value Mapping (target "URL",
          dot-notation paths supported) or a connected node. The saved static URL is kept but not used.
        </div>
      )}

      <div style={variableBox}>
        <div style={{ ...sectionNote, marginBottom: 8 }}>Common Settings</div>

        <div style={fieldWrap}>
          <label style={checkRow}>
            <input
              type="checkbox"
              checked={save}
              onChange={(e) => patch({ save_download: e.target.checked })}
            />
            Save to download location
          </label>
        </div>

        <Field label="Retry Value (extra attempts after the first)" type="number" value={retries}
               onChange={(val) => patch({ retry_value: val })} />
        <Field label="Timeout Seconds (per attempt)" type="number" value={timeout}
               onChange={(val) => patch({ timeout_seconds: val })} />
        <Field label="Maximum Text Characters" type="number" value={maxChars}
               onChange={(val) => patch({ max_characters: val })} />

        <div style={sectionNote}>
          Only the returned text is truncated (configured max: {maxChars}). The saved file keeps the full
          content. Actual counts are returned as character_count, original_character_count and truncated.
        </div>
      </div>

      {errors.map((e) => (
        <div key={e} style={infoBox(true)}>⚠ {e}</div>
      ))}
    </>
  );
}