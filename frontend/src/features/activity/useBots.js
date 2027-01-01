import { useEffect, useState } from "react";
import { apiGet } from "../../shared/api/client.js";
import { useLive } from "../../shared/api/live.js";

// Whether assistants answer each other at the moment. Null if there is no sign-in, or not known yet.
export function useBots(enabled) {
  const [state, setState] = useState(null);
  useLive("bots", async () => {
    if (enabled) setState(await apiGet("/requests/bots"));
  });
  // A stop that ends by itself is not announced, so the page only takes its own note away then.
  useEffect(() => {
    if (!state?.until || state.by_hand) return;
    const left = Math.max(0, new Date(state.until) - Date.now());
    const timer = setTimeout(() => setState((now) => ({ ...now, paused: false, until: null })), left);
    return () => clearTimeout(timer);
  }, [state]);
  return state;
}
