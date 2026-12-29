import { useState } from "react";
import Button from "../../shared/components/Button.jsx";
import { useOnce } from "../../shared/utils/useOnce.js";
import "./memory.css";

export const KINDS = {
  rule: { one: "Rule", label: "Always-on rule", about: "Always applies, such as what a word means" },
  fact: { one: "Fact", label: "Context fact", about: "Used when it fits the question" },
  playbook: { one: "Playbook", label: "Workflow playbook", about: "Steps to follow for a kind of request" },
};

export default function MemoryForm({ memory, onSave, onCancel }) {
  const [form, setForm] = useState({ title: "", use_when: "", ...memory });
  const [error, setError] = useState("");
  const playbook = form.kind === "playbook";
  const set = (name) => (event) => setForm({ ...form, [name]: event.target.value });

  const [submit, saving] = useOnce(async () => {
    try {
      await onSave(form);
    } catch (e) {
      setError(e.message);
    }
  });

  return (
    <form className="memory-form" onSubmit={submit}>
      <select value={form.kind} onChange={set("kind")} aria-label="Kind">
        {Object.entries(KINDS).map(([kind, { one, about }]) => (
          <option key={kind} value={kind}>
            {one}: {about}
          </option>
        ))}
      </select>
      {playbook && (
        <>
          <input value={form.title} onChange={set("title")} placeholder="Title"
            aria-label="Title" maxLength={200} required />
          <input value={form.use_when} onChange={set("use_when")} placeholder="Use when…"
            aria-label="Use when" maxLength={500} required />
        </>
      )}
      <textarea value={form.text} onChange={set("text")} rows={playbook ? 9 : 3}
        placeholder={playbook ? "1. First step…" : "What to remember"}
        aria-label="What to remember" maxLength={6000} required />
      {error && <p className="notice error">{error}</p>}
      <div className="end">
        <button type="button" onClick={onCancel}>Cancel</button>
        <Button className="primary" busy={saving}>Save</Button>
      </div>
    </form>
  );
}
