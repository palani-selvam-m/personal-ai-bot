import { useCallback, useEffect, useRef, useState } from "react";
import { apiGet } from "../../shared/api/client.js";
import { useLive } from "../../shared/api/live.js";

// The numbers of one range, read again whenever the server has saved something new.
// Until another range has arrived, the one before stays and `changing` says so.
export function useDashboard(range) {
  const [found, setFound] = useState(null); // { range, data }
  const [error, setError] = useState("");
  const wanted = useRef(range);
  wanted.current = range;

  const read = useCallback(async () => {
    const asked = wanted.current;
    try {
      const data = await apiGet(`/activity/dashboard?range=${asked}`);
      if (wanted.current !== asked) return;
      setFound({ range: asked, data });
      setError("");
    } catch (e) {
      if (wanted.current === asked) setError(e.message);
    }
  }, []);
  useEffect(() => { read(); }, [range, read]);
  useLive("activity", read);

  return { data: found?.data, range: found?.range, changing: found !== null && found.range !== range, error };
}
