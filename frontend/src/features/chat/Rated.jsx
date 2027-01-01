import { useState } from "react";
import { apiDelete, apiPut } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
import { CloseIcon } from "../../shared/components/Icons.jsx";

// After a thumb: whether this question and answer may be read, to make a test of them.
export default function Rated({ rating, trace, example, onExample }) {
  const [open, setOpen] = useState(!example);
  const [thanked, setThanked] = useState(false); // the thanks were closed; what was sent stays sent
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const bad = rating === "down";
  const path = `/feedback/${trace}/example`;

  async function run(work, next) {
    setError("");
    try {
      await work();
      onExample(next);
      setThanked(false);
      setOpen(false);
    } catch (e) {
      setError(e.message);
    }
  }

  const closeButton = (close) => (
    <button type="button" className="tool-btn close" onClick={close} aria-label="Close" title="Close">
      <CloseIcon />
    </button>
  );

  if (example && thanked) return null;
  if (example)
    return (
      <div className="rated">
        {closeButton(() => setThanked(true))}
        <p>
          Thank you. This {bad ? "may become a test" : "is kept as a good example"}.{" "}
          <Button className="link" onClick={() => run(() => apiDelete(path), false)}>Take it back</Button>
        </p>
        {error && <p className="notice error" role="alert">{error}</p>}
      </div>
    );
  if (!open) return null;
  return (
    <div className="rated" onKeyDown={(e) => e.key === "Escape" && setOpen(false)}>
      {closeButton(() => setOpen(false))}
      <strong>{bad ? "What went wrong?" : "Keep this as an example of a good answer?"}</strong>
      {bad && (
        <textarea value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} rows={2}
          aria-label="What went wrong" placeholder="Optional, for example: the due date is wrong" />
      )}
      <p className="muted">
        If you agree, the developer of this app can read this question and answer{bad && ", and your note"}, to
        test the assistant with it. It is kept for up to a year, or until you take it back or delete this chat.
      </p>
      {error && <p className="notice error" role="alert">{error}</p>}
      <div className="buttons">
        <Button className="primary" onClick={() => run(() => apiPut(path, { note }), true)}>
          {bad ? "Send for improvement" : "Keep as example"}
        </Button>
        <button type="button" onClick={() => setOpen(false)}>No, only the rating</button>
      </div>
    </div>
  );
}
