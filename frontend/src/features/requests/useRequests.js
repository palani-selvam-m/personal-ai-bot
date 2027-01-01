import { useCallback, useEffect, useRef, useState } from "react";
import { apiGet } from "../../shared/api/client.js";
import { useLive } from "../../shared/api/live.js";
import { closesSoon, reminderAt } from "./soon.js";

const LONGEST_TIMER = 24 * 60 * 60 * 1000; // a browser cannot wait for more than some days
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
  // With its end: one that was given more time is worth another reminder.
  const key = (item) => `${item.id} ${item.expires_at}`;
  const now = before.filter((id) => pending.some((r) => key(r) === id));
  for (const item of pending) {
    if (!closesSoon(item) || new Date(item.expires_at) <= Date.now() || now.includes(key(item))) continue;
    notify(item, "It still waits for you and closes soon.");
    now.push(key(item));
  }
  try {
    localStorage.setItem(REMINDED, JSON.stringify(now));
  } catch { /* the same */ }
}

// Questions from other people, and what their assistant makes of them, arrive while the page is open.
export function useRequests(enabled) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const known = useRef(null); // those this page has seen
  const [, tick] = useState(0);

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
  useLive("requests", refresh);

  // The next reminder. It asks the server nothing: the times are here already.
  useEffect(() => {
    const coming = (data?.pending ?? []).map(reminderAt).filter((at) => at > Date.now());
    if (!coming.length) return;
    const timer = setTimeout(() => {
      remind(data.pending);
      tick((n) => n + 1); // the cards say it too
    }, Math.min(Math.min(...coming) - Date.now() + 1000, LONGEST_TIMER));
    return () => clearTimeout(timer);
  });

  return { data, error, loaded: !enabled || data !== null || error !== "", refresh };
}
