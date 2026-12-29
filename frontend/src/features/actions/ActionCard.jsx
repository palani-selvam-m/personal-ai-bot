import { useEffect, useState } from "react";
import { apiGet, apiPost } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
import Loader from "../../shared/components/Loader.jsx";
import "./approval.css";

const RESULTS = {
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
export default function ActionCard({ items = [], ids, version, onChange, extra }) {
  const [actions, setActions] = useState(items);
  const [chosen, setChosen] = useState(null); // what the user ticked; until then, the suggestion
  const [busy, setBusy] = useState(""); // "confirm" or "dismiss" while that is being done
  const [loaded, setLoaded] = useState(items.length > 0);
  const [error, setError] = useState("");
  const all = ids ?? items.map((a) => a.id);
  const query = all.map((id) => `ids=${id}`).join("&");

  // Another card or tab may have decided some of them.
  useEffect(() => {
    let current = true;
    apiGet(`/actions?${query}`)
      .then((d) => {
        if (!current) return;
        setActions(d.items);
        setLoaded(true);
      })
      .catch((e) => current && setError(e.message));
    return () => {
      current = false;
    };
  }, [query, version]);

  const waiting = actions.filter((a) => a.status === "waiting");
  // Only a new card starts with ticks. On a reopened one, the user may have unticked some before.
  const isChosen = (a) => (chosen ? chosen.has(a.id) : !ids && !a.needs_attention);
  const selected = waiting.filter(isChosen);

  function toggle(action) {
    const next = new Set(waiting.filter(isChosen).map((a) => a.id));
    if (!next.delete(action.id)) next.add(action.id);
    setChosen(next);
  }

  async function decide(path, list) {
    setBusy(path);
    setError("");
    try {
      const changed = await apiPost(`/actions/${path}`, { ids: list.map((a) => a.id) });
      const byId = new Map(changed.map((a) => [a.id, a]));
      setActions((now) => now.map((a) => byId.get(a.id) ?? a));
      setChosen(new Set());
    } catch (e) {
      setError(`${e.message} Check the ERP before you try again.`);
    } finally {
      setBusy("");
      onChange();
    }
  }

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
