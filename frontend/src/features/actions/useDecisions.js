import { useEffect, useState } from "react";
import { apiGet, apiPost } from "../../shared/api/client.js";
import { useKept } from "../../shared/utils/useKept.js";

// The state of a card on which the user ticks things and confirms them: ERP approvals
// (`/actions`) and other changes (`/changes`). `items` are those to show, or for a reopened chat
// only their `ids`. `startsOn` says which of them start with a tick. `onDecided` gets what became
// of them, because the card may be gone by then.
export function useDecisions({ path, items = [], ids, version, onChange, onDecided, startsOn = () => true, advice }) {
  const [all, setAll] = useState(items);
  const [ticks, setTicks] = useKept(`ticks ${path}`, {}); // what the user ticked or unticked, by ID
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
  // In a reopened chat nothing starts with a tick: the user may have unticked some before.
  const isChosen = (a) => ticks[a.id] ?? (!ids && startsOn(a));
  const selected = waiting.filter(isChosen);
  const toggle = (item) => setTicks({ ...ticks, [item.id]: !isChosen(item) });

  async function decide(what, list, more = {}) {
    setBusy(what);
    setError("");
    try {
      const changed = await apiPost(`${path}/${what}`, { ids: list.map((a) => a.id), ...more });
      const byId = new Map(changed.map((a) => [a.id, a]));
      setAll((now) => now.map((a) => byId.get(a.id) ?? a));
      onDecided?.(changed);
    } catch (e) {
      setError(`${e.message} ${advice}`);
    } finally {
      setBusy("");
      onChange();
    }
  }

  return { all, waiting, selected, isChosen, toggle, decide, busy, loaded, error };
}
