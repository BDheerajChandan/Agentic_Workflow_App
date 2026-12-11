// src/registry/settings/languageTranslatorSettings.jsx

import React, { useEffect, useState } from "react";
import { TextAreaField, ModeToggle } from "./fields";
import MultiSelect from "./MultiSelect";
import { infoBox, sectionNote } from "./styles";
import { listTranslatorLanguages } from "../../services/api";

let cache = null;

export default function LanguageTranslatorSettings({ localData, patch }) {
  const mode = localData.config_mode || "static";
  const targets = Array.isArray(localData.target_languages) ? localData.target_languages : [];
  const [langs, setLangs] = useState(cache || []);
  const [loadError, setLoadError] = useState("");

  useEffect(() => {
    if (cache) return undefined;
    let cancelled = false;
    listTranslatorLanguages()
      .then((res) => {
        cache = res.languages || [];
        if (!cancelled) setLangs(cache);
      })
      .catch((err) => {
        if (!cancelled) setLoadError(err?.response?.data?.detail || "Failed to load languages.");
      });
    return () => { cancelled = true; };
  }, []);

  const options = langs.map((l) => ({ value: l.code, label: l.name, description: l.code }));

  const errors = [
    mode === "static" && !(localData.input_value ?? "").toString().trim() ? "Input text is required." : "",
    targets.length === 0 ? "Select at least one target language." : "",
    loadError,
  ].filter(Boolean);

  return (
    <>
      <ModeToggle mode={mode} onChange={(val) => patch({ config_mode: val })} />

      {mode === "static" ? (
        <>
          <div style={sectionNote}>
            Static: the text below is used. Mappings and connected values are ignored.
          </div>
          <TextAreaField
            label="Input Text (any language) *"
            value={localData.input_value}
            onChange={(val) => patch({ input_value: val })}
            placeholder="Hello, how are you?"
            rows={5}
          />
        </>
      ) : (
        <div style={sectionNote}>
          Dynamic: the text is resolved at run time from Input Value Mapping
          (target "Input Text", dot-notation paths supported) or a connected node.
          The saved static text is kept but not used.
        </div>
      )}

      <MultiSelect
        label={`Target Languages (${targets.length} selected)`}
        options={options}
        value={targets}
        onChange={(val) => patch({ target_languages: val })}
        placeholder="No target language selected"
        noun="Languages"
      />

      <div style={sectionNote}>
        Source language is detected automatically. Each target is translated from the original text.
      </div>

      {errors.map((e) => (
        <div key={e} style={infoBox(true)}>⚠ {e}</div>
      ))}
    </>
  );
}
