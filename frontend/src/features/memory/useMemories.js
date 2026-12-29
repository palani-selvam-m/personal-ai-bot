import { useCallback, useEffect, useState } from "react";
import { apiGet } from "../../shared/api/client.js";

// Everything the user taught. `version` changes whenever the chat or the page changed it.
export function useMemories(version) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");

  const refresh = useCallback(
    () =>
      apiGet("/memories")
        .then((d) => {
          setData(d);
          setError("");
        })
        .catch((e) => setError(e.message)),
    [],
  );
  useEffect(() => {
    refresh();
  }, [refresh, version]);

  return { loaded: data !== null, configured: data?.configured, items: data?.items ?? [], error, refresh };
}
