import { useCallback, useEffect, useState } from "react";
import { apiGet } from "../../shared/api/client.js";

// Questions from other people arrive while the page is open, so this looks from time to time.
export function useRequests(enabled) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");

  const refresh = useCallback(async () => {
    if (!enabled) return;
    try {
      setData(await apiGet("/requests"));
      setError("");
    } catch (e) {
      setError(e.message);
    }
  }, [enabled]);

  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, 15000);
    return () => clearInterval(timer);
  }, [refresh]);

  return { data, error, loaded: !enabled || data !== null || error !== "", refresh };
}
