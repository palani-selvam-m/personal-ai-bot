import { useCallback, useEffect, useState } from "react";
import { apiGet } from "../../shared/api/client.js";
import { listen } from "../../shared/api/live.js";
import { signInStarted } from "../../shared/utils/openTab.js";

const LABELS = { gmail: "Gmail", outlook: "Outlook", erp: "ERP", teams: "Teams" };

// A sign-in that Google or Microsoft no longer accepts looks connected, but reads nothing.
const named = (found) => ({
  ...found,
  items: found.items.map((i) => (i.broken ? { ...i, status: "broken" } : i)),
});

// The state of every source. `run` makes a change, keeps its error if any, reads it again, and returns whether it worked.
export function useConnections() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");

  const load = useCallback(
    () => apiGet("/connections").then((found) => setData(named(found))).catch((e) => setError(e.message)),
    [],
  );

  useEffect(() => {
    load();
    // Sign-ins finish in another tab, so check again when the user comes back to this one.
    const onReturn = () => signInStarted() && load();
    window.addEventListener("focus", onReturn);
    const stop = listen("connections", load); // such as a Teams sign-in that has ended
    return () => {
      window.removeEventListener("focus", onReturn);
      stop();
    };
  }, [load]);

  const run = useCallback(
    async (action) => {
      setError("");
      let done = true;
      try {
        await action();
      } catch (e) {
        setError(e.message);
        done = false;
      }
      await load();
      return done;
    },
    [load],
  );

  return { data, error, load, run };
}

// Every source that can be used, and whether each is on: null while that is not known.
export function sourcesOf(data) {
  if (!data) return null;
  return data.items
    .filter((i) => i.name !== "outlook" || i.status !== "not_configured") // not offered here
    .map((i) => ({ name: i.name, label: LABELS[i.name], on: i.status === "connected" }));
}
