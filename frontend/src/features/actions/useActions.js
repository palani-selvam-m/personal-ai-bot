import { useEffect, useState } from "react";
import { apiGet } from "../../shared/api/client.js";

// The latest ERP approvals, or with "/changes" the other changes. `version` changes with every new one and decision.
export function useActions(version, path = "/actions") {
  const [items, setItems] = useState([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let current = true;
    apiGet(path)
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
  }, [version, path]);

  return { items, error, loaded };
}
