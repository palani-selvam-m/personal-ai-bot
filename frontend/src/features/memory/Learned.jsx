import { useState } from "react";
import { apiDelete, apiPost, apiPut } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
import MemoryForm from "./MemoryForm.jsx";
import "./learned.css";

const LABELS = { saved: "Remembered", replaced: "Updated", forgotten: "Deleted" };

function undo({ action, memory, previous }) {
  if (action === "saved") return apiDelete(`/memories/${memory.id}`);
  if (action === "replaced") return apiPut(`/memories/${memory.id}`, previous);
  return apiPost("/memories", memory);
}

// What the assistant just changed in its memory, shown under its answer.
export default function Learned({ change, onChange }) {
  const [memory, setMemory] = useState(change.memory);
  const [state, setState] = useState("done"); // done, editing or undone
  const [error, setError] = useState("");

  async function onUndo() {
    try {
      await undo(change);
      setState("undone");
      onChange();
    } catch (e) {
      setError(e.message);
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
            <Button className="link" onClick={onUndo}>Undo</Button>
            {change.action !== "forgotten" && (
              <button className="link" onClick={() => setState("editing")}>Edit</button>
            )}
          </div>
        </>
      )}
    </div>
  );
}
