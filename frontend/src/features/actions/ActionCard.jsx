import Button from "../../shared/components/Button.jsx";
import Loader from "../../shared/components/Loader.jsx";
import { useDecisions } from "./useDecisions.js";
import "./approval.css";

export const RESULTS = {
  running: "Working on it",
  done: "Done",
  failed: "Not done",
  unknown: "Please check",
  dismissed: "Dismissed",
  expired: "Expired",
};

export function ActionLine({ action, children }) {
  return (
    <>
      <span className="line">
        <code>{action.record}</code>
        <strong>{action.title}</strong>
        {action.status !== "waiting" && (
          <span className={`badge ${action.status}`}>{RESULTS[action.status]}</span>
        )}
      </span>
      <span className="line">
        <span className="states">
          {action.from_state} → <b className={action.decision}>{action.to_state}</b>
        </span>
        <span className="muted">
          {action.doctype} • {action.person || "Unknown person"}
        </span>
      </span>
      {children}
    </>
  );
}

// Changes the assistant suggests. Nothing happens to a record until the button is pressed.
// `items` are the suggestions, or for a reopened chat only their `ids`.
export default function ActionCard({ items, ids, version, onChange, extra }) {
  const { all: actions, waiting, selected, isChosen, toggle, decide, busy, loaded, error } = useDecisions({
    path: "/actions", items, ids, version, onChange,
    startsOn: (a) => !a.needs_attention,
    advice: "Check the ERP before you try again.",
  });

  return (
    <section className="approval" aria-label="Suggested changes">
      <header>
        <strong className="caps">{waiting.length ? "ERP state change approval" : "Suggested changes"}</strong>
        {waiting.length > 0 && (
          <span className="badge attention">Cannot be undone automatically</span>
        )}
        {extra && <><span className="spacer" />{extra}</>}
      </header>
      {!loaded && !error && <Loader label="Reading the suggestions" />}
      <ul>
        {actions.map((a) => (
          <li key={a.id}>
            <label>
              {a.status === "waiting" && (
                <input
                  type="checkbox"
                  checked={isChosen(a)}
                  disabled={busy !== ""}
                  onChange={() => toggle(a)}
                />
              )}
              <span className="action">
                <ActionLine action={a}>
                  {a.needs_attention && a.status === "waiting" && (
                    <span className="badge attention">Needs your attention</span>
                  )}
                  <span className="muted">Assistant's reason: {a.reason}</span>
                  {a.result && <span className={`result ${a.status}`}>{a.result}</span>}
                </ActionLine>
              </span>
            </label>
          </li>
        ))}
      </ul>
      {error && <p className="notice error">{error}</p>}
      {waiting.length > 0 && (
        <footer>
          <span className="muted">
            {selected.length} of {waiting.length} selected. Nothing changes in the ERP before you confirm.
          </span>
          <Button disabled={busy} busy={busy === "dismiss"} onClick={() => decide("dismiss", waiting)}>
            Dismiss
          </Button>
          <Button
            className="primary"
            busy={busy === "confirm"}
            disabled={busy || !selected.length}
            onClick={() => decide("confirm", selected)}
          >
            {busy === "confirm"
              ? "Working…"
              : selected.length
                ? `Confirm ${selected.length} ERP ${selected.length === 1 ? "change" : "changes"}`
                : "Tick what to confirm"}
          </Button>
        </footer>
      )}
    </section>
  );
}
