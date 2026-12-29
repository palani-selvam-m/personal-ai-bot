import { useCallback, useEffect, useState } from "react";
import { apiDelete, apiGet, apiPost, apiPut } from "../../shared/api/client.js";
import MemoryForm, { KINDS } from "./MemoryForm.jsx";
import {
  MemoryIcon,
  PlusIcon,
} from "../../shared/components/Icons.jsx";
import SectionToggle from "../../shared/components/SectionToggle.jsx";

// `version` changes whenever the chat taught the assistant something.
export default function Memory({ version, onChange }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState(null); // an id, or "new"

  const load = useCallback(
    () =>
      apiGet("/memories")
        .then((d) => {
          setData(d);
          setError("");
        })
        .catch((e) => setError(e.message)),
    [],
  );
  useEffect(() => {
    load();
  }, [load, version]);

  async function save(form) {
    if (editing === "new") await apiPost("/memories", form);
    else await apiPut(`/memories/${editing}`, form);
    setEditing(null);
    onChange();
  }

  async function remove(memory) {
    if (!window.confirm(`Forget this ${memory.kind}?\n\n${memory.title || memory.text}`)) return;
    try {
      await apiDelete(`/memories/${memory.id}`);
      onChange();
    } catch (e) {
      setError(e.message);
    }
  }

  return (
    <section className="panel" aria-label="Memory">
      <div className="section-title">
        <SectionToggle name="memory">
          <MemoryIcon /> Memory
        </SectionToggle>
        {data?.configured && (
          <button className="link" onClick={() => setEditing("new")}>
            <PlusIcon /> Add
          </button>
        )}
      </div>
      {error && <p className="notice error">{error}</p>}
      {data && !data.configured && (
        <p className="muted">Off. Set DATABASE_URL in .env to let the assistant remember.</p>
      )}
      {data?.configured && data.items.length === 0 && !editing && (
        <p className="muted">
          Nothing yet. Tell the assistant in the chat, for example “Pending Review doesn’t count as
          overdue”.
        </p>
      )}
      {editing === "new" && (
        <MemoryForm memory={{ kind: "rule", text: "" }} onSave={save}
          onCancel={() => setEditing(null)} />
      )}
      {Object.entries(KINDS).map(([kind, { many }]) => {
        const items = data?.items.filter((m) => m.kind === kind) ?? [];
        if (!items.length) return null;
        return (
          <details key={kind} open>
            <summary>
              {many} ({items.length})
            </summary>
            <ul className="list">
              {items.map((m) =>
                m.id === editing ? (
                  <li key={m.id}>
                    <MemoryForm memory={m} onSave={save} onCancel={() => setEditing(null)} />
                  </li>
                ) : (
                  <li key={m.id}>
                    {m.title ? (
                      <details>
                        <summary>{m.title}</summary>
                        <p className="muted">Use when: {m.use_when}</p>
                        <p className="steps">{m.text}</p>
                      </details>
                    ) : (
                      <p>{m.text}</p>
                    )}
                    <div className="actions">
                      <button className="link" onClick={() => setEditing(m.id)}>Edit</button>
                      <button className="link" onClick={() => remove(m)}>Forget</button>
                    </div>
                  </li>
                ),
              )}
            </ul>
          </details>
        );
      })}
    </section>
  );
}
