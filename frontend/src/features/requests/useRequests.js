import { useCallback, useEffect, useRef, useState } from "react";
import { apiGet } from "../../shared/api/client.js";

const SOON = 24 * 60 * 60 * 1000; // one reminder, this long before a question closes
const REMINDED = "reminded-questions";

// Never the question itself: others may see the screen.
function notify(item, text) {
  if (!("Notification" in window) || Notification.permission !== "granted") return;
  const note = new Notification(`Question from ${item.from}`, { body: text, tag: item.id });
  note.onclick = () => window.focus();
}

function remind(pending) {
  let before = [];
  try {
    before = JSON.parse(localStorage.getItem(REMINDED)) || [];
  } catch { /* then someone may be reminded twice */ }
  const now = before.filter((id) => pending.some((r) => r.id === id));
  for (const item of pending) {
    const left = new Date(item.expires_at) - Date.now();
    if (left > SOON || left <= 0 || now.includes(item.id)) continue;
    notify(item, "It still waits for you and closes soon.");
    now.push(item.id);
  }
  try {
    localStorage.setItem(REMINDED, JSON.stringify(now));
  } catch { /* the same */ }
}

// Questions from other people arrive while the page is open, so this looks from time to time.
export function useRequests(enabled) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const known = useRef(null); // those this page has seen

  const refresh = useCallback(async () => {
    if (!enabled) return;
    try {
      const found = await apiGet("/requests");
      const fresh = found.pending.filter((r) => known.current && !known.current.has(r.id));
      fresh.forEach((r) => notify(r, "It waits for your answer in the Action Center."));
      known.current = new Set(found.pending.map((r) => r.id));
      remind(found.pending.filter((r) => !fresh.includes(r)));
      setData(found);
      setError("");
    } catch (e) {
      setError(e.message);
    }
  }, [enabled]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  // Someone who has just told their assistant something is waiting for its reply.
  const working = data?.pending.some((r) => r.status === "drafting" && r.talk?.length) ?? false;
  useEffect(() => {
    const timer = setInterval(refresh, working ? 3000 : 15000);
    return () => clearInterval(timer);
  }, [refresh, working]);

  return { data, error, loaded: !enabled || data !== null || error !== "", refresh };
}
