import { useEffect, useState } from "react";
import { apiGet, apiPut } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
import { CheckIcon, LockIcon } from "../../shared/components/Icons.jsx";
import Loader from "../../shared/components/Loader.jsx";
import Modal from "../../shared/components/Modal.jsx";

// What the assistant may look up in a source. Only the ERP's list can be changed here, and a tool
// that changes data can never be switched on, unless all are open (TOOLS_OPEN).
export default function ToolsModal({ title, tools: known, editable, run, onClose }) {
  const [tools, setTools] = useState(editable ? null : known);
  const [error, setError] = useState("");
  const [suggested, setSuggested] = useState(false);

  useEffect(() => {
    if (!editable) return;
    apiGet("/connections/erp/tools")
      .then((list) => {
        // Nothing allowed yet: suggest the tools the ERP itself marks as read-only.
        const fresh = !list.some((t) => t.allowed);
        setSuggested(fresh);
        setTools(list.map((t) => ({ ...t, allowed: fresh ? t.read_only : t.allowed })));
      })
      .catch((e) => setError(e.message));
  }, [editable]);

  const toggle = (name) =>
    setTools(tools.map((t) => (t.name === name ? { ...t, allowed: !t.allowed } : t)));

  async function save() {
    const allowed = tools.filter((t) => t.allowed).map((t) => t.name);
    await run(() => apiPut("/connections/erp/tools", { allowed }));
    onClose();
  }

  const readable = tools?.filter((t) => t.read_only) ?? [];
  const locked = tools?.filter((t) => !t.read_only) ?? [];
  const open = locked.some((t) => t.allowed);
  return (
    <Modal title={title} onClose={onClose}>
      {error && <p className="notice error" role="alert">{error}</p>}
      {!tools && !error && <Loader label="Reading the ERP's tools" />}
      {suggested && (
        <p className="notice">
          Nothing is allowed yet. These are suggestions, and they count once you save.
        </p>
      )}
      {readable.length > 0 && (
        <fieldset className="tools">
          <legend className="caps">Look-ups ({readable.filter((t) => t.allowed).length} allowed)</legend>
          {readable.map((t) => (
            <label key={t.name}>
              <input type="checkbox" checked={t.allowed} disabled={!editable}
                onChange={() => toggle(t.name)} />
              <span>
                <code>{t.name}</code>
                <small>{t.description}</small>
              </span>
            </label>
          ))}
        </fieldset>
      )}
      {locked.length > 0 && (
        <fieldset className={open ? "tools" : "tools locked"}>
          <legend className="caps">Changes data ({locked.length})</legend>
          <p className="muted">
            {open
              ? "Used at once when you ask for it in your own chat, without asking again. Never for colleagues' questions or scheduled checks."
              : "Never given to the assistant. What it may suggest waits on a card for your confirmation."}
          </p>
          {locked.map((t) => (
            <div key={t.name}>
              {open ? <CheckIcon /> : <LockIcon />}
              <span>
                <code>{t.name}</code>
                <small>{t.description}</small>
              </span>
            </div>
          ))}
        </fieldset>
      )}
      <div className="end">
        <button onClick={onClose}>{editable ? "Cancel" : "Close"}</button>
        {editable && <Button className="primary" disabled={!tools} onClick={save}>Save tools</Button>}
      </div>
    </Modal>
  );
}
