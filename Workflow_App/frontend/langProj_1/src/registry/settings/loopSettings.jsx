// src/registry/settings/loopSettings.jsx

import React from "react";
import { SelectField } from "./fields";
import VariableInput from "./VariableInput";
import { sectionNote } from "./styles";

const MODES = [
  { value: "replace", label: "Replace" },
  { value: "merge",   label: "Merge" },
  { value: "update",  label: "Update" },
];

const HINTS = {
  replace: "Each item is replaced by the result of the Each Item flow.",
  merge: "Result fields are added to the item (result wins on conflicts). Non-objects give { item, result }.",
  update: "Only fields already on the item are overwritten. Object items need an object result.",
};

export default function LoopSettings({ localData, patch, selectedNodeId, flowId, variablesVersion }) {
  const mode = localData.mode || "replace";

  return (
    <>
      <VariableInput
        nodeId={selectedNodeId}
        flowId={flowId}
        variablesVersion={variablesVersion}
        label="Input Array / Collection"
        value={localData.input}
        onChange={(val) => patch({ input: val })}
        placeholder="{{Start}}"
      />
      <SelectField label="Output Mode" value={mode} onChange={(val) => patch({ mode: val })} options={MODES} />
      <div style={sectionNote}>{HINTS[mode]}</div>
      <div style={sectionNote}>
        Inside the Each Item flow, the incoming value is the current item. {"{{Loop.item}}"} and {"{{Loop.index}}"} also work.
      </div>
    </>
  );
}