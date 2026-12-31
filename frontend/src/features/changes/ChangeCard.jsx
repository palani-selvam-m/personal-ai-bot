import { useState } from "react";
import { RESULTS } from "../actions/ActionCard.jsx";
import { useDecisions } from "../actions/useDecisions.js";
import Button from "../../shared/components/Button.jsx";
import Loader from "../../shared/components/Loader.jsx";
import "../actions/approval.css";
import "./changes.css";

// What the button says for a single change, where its title would not fit on one.
const DO = {
  gmail_send: "Send mail", gmail_reply: "Send reply", gmail_trash: "Move to trash",
  teams_send_message: "Send message", teams_reply_to_message: "Send reply",
  teams_delete_message: "Delete message", teams_edit_message: "Save the new text",
};
const WHERE = { teams: "Teams", erp: "ERP", gmail: "Gmail" };

// What it is about, looked up by the server and not told by the AI.
export function ChangeLine({ change, children }) {
  return (
    <>
      <span className="line">
        <code>{WHERE[change.connector]}</code>
        <strong>{change.title}</strong>
        {change.kind === "final" && change.status === "waiting" && (
          <span className="badge attention">Important</span>
        )}
        {change.status !== "waiting" && (
          <span className={`badge ${change.status}`}>{RESULTS[change.status]}</span>
        )}
      </span>
      {change.place && <span className="muted">{change.place}</span>}
      {change.details.map(([name, value], i) => (
        <span key={i} className="states">{name}: <b>{value || "empty"}</b></span>
      ))}
      {children}
    </>
  );
}

// What the bot wanted to do and may not do without a click. Exactly what is shown is done.
export default function ChangeCard({ items, ids, version, onChange, extra }) {
  const { all, waiting, selected: ticked, isChosen, toggle, decide, busy, loaded, error } = useDecisions({
    path: "/changes", items, ids, version, onChange,
    advice: "Look there before you try again.",
  });
  const [texts, setTexts] = useState({}); // messages the user edited, by ID
  // A single change needs no tick: its buttons say what happens.
  const single = all.length === 1;
  const selected = single ? waiting : ticked;
  const written = (c) => texts[c.id] ?? c.text;
  const empty = selected.some((c) => c.text && !written(c).trim());

  function confirm() {
    const edited = selected.filter((c) => c.text && written(c) !== c.text);
    return decide("confirm", selected, { texts: Object.fromEntries(edited.map((c) => [c.id, written(c)])) });
  }

  return (
    <section className="approval" aria-label="Changes that wait for you">
      <header>
        <strong className="caps">{waiting.length ? "Waiting for your click" : "Changes"}</strong>
        {extra && <><span className="spacer" />{extra}</>}
      </header>
      {!loaded && !error && <Loader label="Reading what waits" />}
      <ul>
        {all.map((c) => (
          <li key={c.id}>
            <label>
              {c.status === "waiting" && !single && (
                <input type="checkbox" checked={isChosen(c)} disabled={busy !== ""} onChange={() => toggle(c)} />
              )}
              <span className="action">
                <ChangeLine change={c}>
                  {c.text && c.status !== "waiting" && <q className="message-text">{c.text}</q>}
                  {!c.checked && c.status === "waiting" && (
                    <span className="badge attention">Not everything could be looked up. Check it first.</span>
                  )}
                  {c.result && <span className={`result ${c.status}`}>{c.result}</span>}
                </ChangeLine>
              </span>
            </label>
            {c.text && c.status === "waiting" && (
              <textarea className="message-edit" rows={3} maxLength={4000} aria-label={`Text: ${c.title}, ${c.place}`}
                value={written(c)} disabled={busy !== ""}
                onChange={(e) => setTexts({ ...texts, [c.id]: e.target.value })} />
            )}
          </li>
        ))}
      </ul>
      {error && <p className="notice error">{error}</p>}
      {waiting.length > 0 && (
        <footer>
          <span className="muted">
            {single ? "" : `${selected.length} of ${waiting.length} selected. `}Nothing is done before you click.
          </span>
          <Button disabled={busy} busy={busy === "dismiss"} onClick={() => decide("dismiss", waiting)}>
            {single ? "Leave it" : "Dismiss"}
          </Button>
          <Button className="primary" busy={busy === "confirm"} disabled={busy || !selected.length || empty}
            onClick={confirm}>
            {busy === "confirm" ? "Working…"
              : single ? DO[waiting[0].tool] ?? waiting[0].title
              : selected.length ? `Confirm ${selected.length} ${selected.length === 1 ? "change" : "changes"}`
                : "Tick what to confirm"}
          </Button>
        </footer>
      )}
    </section>
  );
}
