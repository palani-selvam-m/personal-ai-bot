import { useState } from "react";
import { apiDelete, apiPost, apiPut } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
import { confirm } from "../../shared/components/Confirm.jsx";
import Loader from "../../shared/components/Loader.jsx";
import Modal from "../../shared/components/Modal.jsx";
import Tabs from "../../shared/components/Tabs.jsx";
import MemoryForm, { KINDS } from "./MemoryForm.jsx";
import "./memory.css";

const LONG = 260; // characters; a longer text is cut until it is opened

function added(memory) {
  const how = { chat: "Added via Chat", page: "Added manually" }[memory.origin] ?? "Added";
  if (!memory.created_at) return how;
  const at = new Date(memory.created_at);
  const year = at.getFullYear() === new Date().getFullYear() ? undefined : "numeric";
  return `${how} • ${at.toLocaleDateString(undefined, { month: "short", day: "numeric", year })}`;
}

function Card({ memory, onSwitch, onEdit, onForget }) {
  const [whole, setWhole] = useState(false);
  const [busy, setBusy] = useState(false);
  const long = memory.text.length > LONG || memory.text.split("\n").length > 6;

  async function toggle() {
    setBusy(true);
    await onSwitch();
    setBusy(false);
  }

  return (
    <article className={`card memory${memory.active ? "" : " off"}`}>
      <header>
        <span className={`kind ${memory.kind}`}>{KINDS[memory.kind].label}</span>
        <label>
          <input type="checkbox" checked={memory.active} disabled={busy} onChange={toggle} /> Active
        </label>
      </header>
      {memory.title && <h2>{memory.title}</h2>}
      {memory.use_when && <p className="muted">Use when: {memory.use_when}</p>}
      <p className={`steps${long && !whole ? " cut" : ""}`}>{memory.text}</p>
      {long && (
        <button className="link brand" onClick={() => setWhole(!whole)} aria-expanded={whole}>
          {whole ? "Show less" : "Show all"}
        </button>
      )}
      <footer>
        <small className="muted">{added(memory)}</small>
        <button className="link" onClick={onEdit}>Edit</button>
        <Button className="link" onClick={onForget}>Forget</Button>
      </footer>
    </article>
  );
}

export default function Memory({ memories, onChange }) {
  const { loaded, configured, items, error, refresh } = memories;
  const [show, setShow] = useState("all");
  const [editing, setEditing] = useState(null); // a memory; a new one has no id
  const [failed, setFailed] = useState("");
  const found = items.filter((m) => show === "all" || m.kind === show);
  const count = (kind) => items.filter((m) => m.kind === kind).length;

  async function save(form) {
    if (form.id) await apiPut(`/memories/${form.id}`, form);
    else await apiPost("/memories", form);
    setEditing(null);
    onChange();
  }

  // Waits for the list, so that the box shows what was saved.
  async function change(action) {
    setFailed("");
    try {
      await action();
    } catch (e) {
      setFailed(e.message);
    }
    await refresh();
  }

  async function forget(memory) {
    const text = memory.title || memory.text;
    if (await confirm({ title: `Forget this ${memory.kind}?`, text, action: "Forget", danger: true }))
      await change(() => apiDelete(`/memories/${memory.id}`));
  }

  return (
    <main className="canvas">
      <div className="canvas-inner">
        <div className="page-title">
          <div>
            <h1>Memory, Rules &amp; Playbooks</h1>
            <p>Teach your assistant your team's conventions. Rules apply automatically across every conversation.</p>
          </div>
          {configured && (
            <button className="primary large"
              onClick={() => setEditing({ kind: show === "all" ? "rule" : show, text: "" })}>
              + New Memory Item
            </button>
          )}
        </div>
        {[failed, error].filter(Boolean).map((text) => (
          <p key={text} className="notice error" role="alert">{text}</p>
        ))}
        {!loaded && !error && <Loader label="Opening your memory" cards={3} />}
        {loaded && !configured && (
          <p className="notice">Off. Set DATABASE_URL in .env to let the assistant remember.</p>
        )}
        {configured && (
          <>
            <Tabs label="Show" value={show} onChange={setShow} items={[
              ["all", `All (${items.length})`],
              ["rule", `Rules, always apply (${count("rule")})`],
              ["fact", `Facts, when they fit (${count("fact")})`],
              ["playbook", `Playbooks (${count("playbook")})`],
            ]} />
            {found.length === 0 && (
              <div className="card nothing">
                <strong>Nothing here yet.</strong>
                <p className="muted">
                  Tell the assistant in the chat, for example “Pending Review doesn’t count as
                  overdue”, or add it here.
                </p>
              </div>
            )}
            <div className="memories">
              {found.map((m) => (
                <Card
                  key={m.id}
                  memory={m}
                  onSwitch={() => change(() => apiPut(`/memories/${m.id}/active`, { active: !m.active }))}
                  onEdit={() => setEditing(m)}
                  onForget={() => forget(m)}
                />
              ))}
            </div>
          </>
        )}
      </div>
      {editing && (
        <Modal title={editing.id ? "Edit" : "New memory item"} onClose={() => setEditing(null)}>
          <MemoryForm memory={editing} onSave={save} onCancel={() => setEditing(null)} />
        </Modal>
      )}
    </main>
  );
}
