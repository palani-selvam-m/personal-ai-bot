import { useState } from "react";
import { apiDelete, apiPost, apiPut } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
import { EditIcon, TrashIcon } from "../../shared/components/Icons.jsx";
import Mentioned from "./Mentioned.jsx";
import { mentionsIn } from "./mentions.js";

const LONGEST = 4000; // letters, as in the box below

const PAUSED = {
  stopped: "Paused, because you stopped the last answer.",
  failed: "Paused, because the last answer did not work.",
  question: "Paused, because Autobot asked you something. Answer it below, or continue.",
  editing: "Paused, because a message is being edited.",
  busy: "Paused, because your other chats are being answered.",
  restart: "Paused, because the app was restarted.",
};

// Messages written while an answer was being made. They are asked one after the other.
export default function Queue({ chatId, queue: { items, paused }, people, names }) {
  const [edited, setEdited] = useState(null); // { id, text, picked } of the one being changed
  const [error, setError] = useState("");
  const path = `/queue/${chatId}`;
  const open = items.some((q) => q.id === edited?.id) ? edited : null;

  // What is shown afterwards comes from the server, which tells every open page.
  const run = (work) => {
    setError("");
    return work().catch((e) => setError(e.message));
  };

  const edit = (q) =>
    run(async () => {
      if (open) await apiDelete(`${path}/${open.id}/edit`);
      await apiPost(`${path}/${q.id}/edit`, {});
      const picked = people.filter((p) => q.mentions.includes(p.id)).map((p) => [p.name, p.id]);
      setEdited({ id: q.id, text: q.question, picked: new Map(picked) });
    });

  const save = () =>
    run(async () => {
      if (!open.text.trim()) return;
      const mentions = mentionsIn(open.text, people, open.picked);
      await apiPut(`${path}/${open.id}`, { question: open.text, mentions });
      setEdited(null);
    });

  const leave = () =>
    run(async () => {
      await apiDelete(`${path}/${open.id}/edit`);
      setEdited(null);
    });

  function onKeyDown(event) {
    if (event.nativeEvent.isComposing) return;
    if (event.key === "Escape") leave();
    if (event.key !== "Enter" || event.shiftKey) return;
    event.preventDefault(); // or it would send what is in the box below
    save();
  }

  if (!items.length && !error) return null;
  return (
    <section className="queue" aria-label="Waiting messages">
      {items.length > 0 && (
        <div className="queue-head">
          <span role="status">{PAUSED[paused] ?? `Next, after this answer (${items.length})`}</span>
          {paused && !open && (
            <Button type="button" className="link" onClick={() => run(() => apiPost(`${path}/continue`, {}))}>
              Continue
            </Button>
          )}
        </div>
      )}
      {error && <p className="speech-problem" role="alert">{error}</p>}
      <ol>
        {items.map((q) =>
          q.id === open?.id ? (
            <li key={q.id} className="editing">
              <textarea autoFocus rows={2} maxLength={LONGEST} aria-label="Edit the waiting message"
                value={open.text} onChange={(e) => setEdited({ ...open, text: e.target.value })}
                onFocus={(e) => e.target.setSelectionRange(LONGEST, LONGEST)} // the end of the text
                onKeyDown={onKeyDown} />
              <Button type="button" className="primary" disabled={!open.text.trim()} onClick={save}>Save</Button>
              <Button type="button" onClick={leave}>Cancel</Button>
            </li>
          ) : (
            <li key={q.id}>
              <p title={q.question}><Mentioned text={q.question} names={names} /></p>
              <Button type="button" className="now" onClick={() => run(() => apiPost(`${path}/${q.id}/now`, {}))}
                title={paused ? "Ask this one first" : "Stop the present answer and ask this one first"}>
                Send now
              </Button>
              <Button type="button" className="tool-btn" aria-label="Edit" title="Edit" onClick={() => edit(q)}>
                <EditIcon />
              </Button>
              <Button type="button" className="tool-btn" aria-label="Delete" title="Delete"
                onClick={() => run(() => apiDelete(`${path}/${q.id}`))}>
                <TrashIcon />
              </Button>
            </li>
          ),
        )}
      </ol>
    </section>
  );
}
