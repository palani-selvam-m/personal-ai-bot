import { useState } from "react";
import { apiDelete, apiPost, apiPut } from "../../shared/api/client.js";
import MemoryForm from "./MemoryForm.jsx";

const LABELS = { saved: "Remembered", replaced: "Updated", forgotten: "Forgotten" };

function undo({ action, memory, previous }) {
  if (action === "saved") return apiDelete(`/memories/${memory.id}`);
  if (action === "replaced") return apiPut(`/memories/${memory.id}`, previous);
  return apiPost("/memories", memory);
}

// What the assistant just changed in its memory, shown under its answer.
export default function Learned({ change, onChange }) {
  const [memory, setMemory] = useState(change.memory);
  const [state, setState] = useState("done"); // done, editing, undoing or undone
  const [error, setError] = useState("");

  async function onUndo() {
    setState("undoing");
    try {
      await undo(change);
      setState("undone");
      onChange();
    } catch (e) {
      setError(e.message);
      setState("done");
    }
  }

  async function onSave(form) {
    setMemory(await apiPut(`/memories/${memory.id}`, form));
    setState("done");
    onChange();
  }

  if (state === "undone") return <p className="muted">Undone.</p>;
  return (
    <div className="learned">
      <strong>
        {LABELS[change.action]}
        {memory.title && `: ${memory.title}`}
      </strong>
      {state === "editing" ? (
        <MemoryForm memory={memory} onSave={onSave} onCancel={() => setState("done")} />
      ) : (
        <>
          {memory.use_when && <p className="muted">Use when: {memory.use_when}</p>}
          <p className="steps">{memory.text}</p>
          {error && <p className="notice error">{error}</p>}
          <div className="actions">
            <button className="link" disabled={state === "undoing"} onClick={onUndo}>Undo</button>
            {change.action !== "forgotten" && (
              <button className="link" onClick={() => setState("editing")}>Edit</button>
            )}
          </div>
        </>
      )}
    </div>
  );
}
