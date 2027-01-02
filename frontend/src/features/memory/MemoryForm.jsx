import { useState } from "react";
import Button from "../../shared/components/Button.jsx";
import { useKept } from "../../shared/utils/useKept.js";
import { useOnce } from "../../shared/utils/useOnce.js";
import { KINDS } from "./words.js";
import "./memory.css";

// `bar`: puts the buttons in the bar of the page, which also settles the kind. Without it, as in the
// chat, the kind can be changed and the buttons are at the end.
export default function MemoryForm({ memory, onSave, onCancel, bar }) {
  const [typed, setTyped] = useKept(`memory ${memory.id ?? `new ${memory.kind}`}`, null);
  const form = typed ?? { title: "", use_when: "", ...memory };
  const [error, setError] = useState("");
  const playbook = form.kind === "playbook";
  const { ask, example } = KINDS[form.kind];
  const set = (name) => (event) => setTyped({ ...form, [name]: event.target.value });

  const [submit, saving] = useOnce(async () => {
    try {
      await onSave(form);
      setTyped(null);
    } catch (e) {
      setError(e.message);
    }
  });
  const cancel = () => {
    setTyped(null);
    onCancel();
  };
  const buttons = (
    <>
      <button type="button" onClick={cancel}>Cancel</button>
      <Button className="primary" busy={saving}>Save</Button>
    </>
  );

  return (
    <form className="memory-form" onSubmit={submit}>
      {bar ? bar(buttons) : (
        <select value={form.kind} onChange={set("kind")} aria-label="Kind">
          {Object.entries(KINDS).map(([kind, { one, about }]) => (
            <option key={kind} value={kind}>{one}: {about}</option>
          ))}
        </select>
      )}
      <div className="memory-fields">
        {playbook && (
          <>
            <label className="labelled">
              Name
              <input value={form.title} onChange={set("title")} placeholder="Weekly project report" maxLength={200}
                autoFocus={Boolean(bar)} required />
            </label>
            <label className="labelled">
              Use it when
              <input value={form.use_when} onChange={set("use_when")} placeholder="I ask for the weekly report"
                maxLength={500} required />
            </label>
          </>
        )}
        <label className="labelled">
          {ask}
          <textarea value={form.text} onChange={set("text")} rows={playbook ? 9 : 4} placeholder={example}
            autoFocus={Boolean(bar) && !playbook} maxLength={6000} required />
        </label>
        {error && <p className="notice error" role="alert">{error}</p>}
        {bar && !memory.id && <p className="muted">Or tell Autobot in the chat: “Remember that …”</p>}
      </div>
      {!bar && <div className="end">{buttons}</div>}
    </form>
  );
}
