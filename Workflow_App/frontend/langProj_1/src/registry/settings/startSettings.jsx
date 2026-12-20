// src/registry/settings/startSettings.jsx

import React from "react";
import { BASE_URL } from "../../services/api";
import { useAttachments, AttachButton, AttachmentList } from "../../components/files/AttachmentBar";
import { TextAreaField } from "./fields";
import { fieldWrap, lbl, sectionNote } from "./styles";

export default function StartSettings({ globalInput, onGlobalInputChange, localData, patch, flowId }) {
  const att = useAttachments(
    BASE_URL,
    { flow_id: flowId },
    localData?.files || [],
    (files) => patch({ files }),
    {
      assets: localData?.audio_assets || [],
      onChange: (audio_assets) => patch({ audio_assets }),
    },
    {
      assets: localData?.image_assets || [],
      onChange: (image_assets) => patch({ image_assets }),
    }
  );

  return (
    <>
      <div style={sectionNote}>
        Entry point of the workflow. The value below is the initial input
        passed to the graph when Run is clicked.
      </div>

      <TextAreaField
        label="Input value"
        value={globalInput}
        onChange={(val) => onGlobalInputChange(val)}
        placeholder="Enter starting input…"
        rows={5}
      />

      <div style={fieldWrap}>
        <label style={lbl}>Attachments</label>
        <AttachButton att={att} style={{ padding: "6px 12px", fontSize: 12 }} />
        <AttachmentList att={att} style={{ marginTop: 8 }} />
        <div style={{ ...sectionNote, marginTop: 8, marginBottom: 0 }}>
          Exposed as "Uploaded Files" for Input Value Mapping and passed to File Reader.
          Audio (MP3, WAV, M4A, MPEG) is stored in PostgreSQL and exposed as "Audio Asset ID".
          Images (PNG, JPG, JPEG, BMP, TIF, TIFF, WEBP) are stored in PostgreSQL and exposed as "Image Asset ID".
        </div>
      </div>
    </>
  );
}