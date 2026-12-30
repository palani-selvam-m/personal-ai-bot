import { useCallback, useEffect, useRef, useState } from "react";
import { apiGet } from "../../shared/api/client.js";

const EVERY = 30_000; // milliseconds
const OFTEN = 10_000; // while a colleague's answer is awaited and someone is looking

function notify(agent, job) {
  if (!("Notification" in window) || Notification.permission !== "granted") return;
  // Only the title: a result can hold private messages, and others may see the screen.
  const note = new Notification(agent, { body: `${job.title}: there is a result.`, tag: job.id });
  note.onclick = () => window.focus();
}

// The follow-ups, read again regularly. `onResult` gets each job that has a new result.
export function useJobs(agent, onResult) {
  const [data, setData] = useState({ items: [], problem: "", error: "", loaded: false });
  const known = useRef(null); // job -> its result, as last seen by this page
  const latest = useRef(onResult);
  latest.current = onResult;
  const name = useRef(agent);
  name.current = agent;

  const refresh = useCallback(async () => {
    try {
      const found = await apiGet("/jobs");
      const results = new Map(found.items.map((j) => [j.id, `${j.status} ${j.progress} ${j.result}`]));
      for (const job of found.items) {
        if (known.current && job.unseen && known.current.get(job.id) !== results.get(job.id)) {
          notify(name.current, job);
          latest.current(job);
        }
      }
      known.current = results;
      setData({ ...found, error: "", loaded: true });
    } catch (e) {
      setData((now) => ({ ...now, error: e.message, loaded: true }));
    }
  }, []);

  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, EVERY);
    return () => clearInterval(timer);
  }, [refresh]);

  const awaited = data.items.some((j) => ["colleague", "chain", "notice"].includes(j.kind) && j.status === "running");
  useEffect(() => {
    if (!awaited) return undefined;
    const look = () => document.visibilityState === "visible" && refresh();
    const timer = setInterval(look, OFTEN);
    document.addEventListener("visibilitychange", look);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", look);
    };
  }, [awaited, refresh]);

  return { ...data, refresh };
}
