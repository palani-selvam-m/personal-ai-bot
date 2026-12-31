import { useEffect, useState } from "react";
import { apiGet, apiPost } from "../../shared/api/client.js";

// The state of a card on which the user ticks things and confirms them: ERP approvals
// (`/actions`) and other changes (`/changes`). `items` are new ones, or for a reopened chat only
// their `ids`. `startsOn` says which of the new ones start with a tick.
export function useDecisions({ path, items = [], ids, version, onChange, startsOn = () => true, advice }) {
  const [all, setAll] = useState(items);
  const [chosen, setChosen] = useState(null); // what the user ticked; until then, the suggestion
  const [busy, setBusy] = useState(""); // "confirm" or "dismiss" while that is being done
  const [loaded, setLoaded] = useState(items.length > 0);
  const [error, setError] = useState("");
  const query = (ids ?? items.map((a) => a.id)).map((id) => `ids=${id}`).join("&");

  // Another card or tab may have decided some of them.
  useEffect(() => {
    let current = true;
    apiGet(`${path}?${query}`)
      .then((d) => {
        if (!current) return;
        setAll(d.items);
        setLoaded(true);
      })
      .catch((e) => current && setError(e.message));
    return () => {
      current = false;
    };
  }, [path, query, version]);

  const waiting = all.filter((a) => a.status === "waiting");
  // Only a new card starts with ticks. On a reopened one, the user may have unticked some before.
  const isChosen = (a) => (chosen ? chosen.has(a.id) : !ids && startsOn(a));
  const selected = waiting.filter(isChosen);

  function toggle(item) {
    const next = new Set(waiting.filter(isChosen).map((a) => a.id));
    if (!next.delete(item.id)) next.add(item.id);
    setChosen(next);
  }

  async function decide(what, list, more = {}) {
    setBusy(what);
    setError("");
    try {
      const changed = await apiPost(`${path}/${what}`, { ids: list.map((a) => a.id), ...more });
      const byId = new Map(changed.map((a) => [a.id, a]));
      setAll((now) => now.map((a) => byId.get(a.id) ?? a));
      setChosen(new Set());
    } catch (e) {
      setError(`${e.message} ${advice}`);
    } finally {
      setBusy("");
      onChange();
    }
  }

  return { all, waiting, selected, isChosen, toggle, decide, busy, loaded, error };
}
