import { useEffect, useState } from "react";
import { apiGet } from "../../shared/api/client.js";

// The latest changes that were suggested. `version` changes with every new one and decision.
export function useActions(version) {
  const [items, setItems] = useState([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let current = true;
    apiGet("/actions")
      .then((d) => {
        if (!current) return;
        setItems(d.items);
        setError("");
      })
      .catch((e) => current && setError(e.message))
      .finally(() => current && setLoaded(true));
    return () => {
      current = false;
    };
  }, [version]);

  return { items, error, loaded };
}
