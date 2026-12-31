import { useEffect, useRef } from "react";
import { apiGet } from "./client.js";

// The one connection on which the server tells this page what is new. The server speaks first, so
// nothing here asks again and again. A lost connection comes back by itself, and then everything is
// read once more, so that nothing is missed.

const BACKUP = 5 * 60_000; // milliseconds. Only in case the server forgot to say something
const SILENT = 50_000; // it says at least every 20 seconds that it is there
const RETRY = [1000, 2000, 5000, 10_000, 30_000];

const hearers = new Map(); // "ready", "run" or a topic -> functions
let source = null;
let heard = 0; // when it last said anything
let failed = 0; // attempts in a row
let retry = null;

export function listen(name, hear) {
  if (!hearers.has(name)) hearers.set(name, new Set());
  hearers.get(name).add(hear);
  return () => hearers.get(name).delete(hear);
}

const tell = (name, data) => hearers.get(name)?.forEach((hear) => hear(data));

function close() {
  clearTimeout(retry);
  source?.close();
  source = null;
}

function open() {
  close();
  heard = Date.now();
  const mine = new EventSource("/api/events");
  source = mine;
  const on = (name, then) =>
    mine.addEventListener(name, (event) => {
      heard = Date.now();
      then(JSON.parse(event.data));
    });
  on("alive", () => {});
  on("run", (part) => tell("run", part));
  on("changed", ({ topic }) => tell(topic));
  on("ready", (state) => {
    failed = 0;
    tell("ready", state);
  });
  // The browser tries again by itself, unless the server or a proxy gave an answer that is no stream.
  mine.onerror = () => mine === source && mine.readyState === EventSource.CLOSED && refused();
}

async function refused() {
  close();
  const wait = RETRY[Math.min(failed, RETRY.length - 1)];
  failed += 1;
  retry = setTimeout(open, wait);
  const me = await apiGet("/auth/me").catch(() => null); // null: the server is away
  if (me?.enabled && me.step !== "ready") window.location.reload(); // which shows the sign-in
}

// After sleep or a change of network a connection can be dead without the browser knowing.
const check = () => source && Date.now() - heard > SILENT && open();

// Keeps the connection open while the app is shown. `onReady` is called whenever it (re)opened.
export function useLiveConnection(onReady) {
  const latest = useRef(onReady);
  latest.current = onReady;
  useEffect(() => {
    const off = listen("ready", (state) => latest.current(state));
    open();
    const timer = setInterval(check, 10_000);
    document.addEventListener("visibilitychange", check);
    window.addEventListener("online", open);
    return () => {
      off();
      clearInterval(timer);
      document.removeEventListener("visibilitychange", check);
      window.removeEventListener("online", open);
      close();
    };
  }, []);
}

// Calls `read` whenever something about this topic has changed. What changes during a read is read
// once more after it.
export function useLive(topic, read) {
  const latest = useRef(read);
  latest.current = read;
  useEffect(() => {
    let reading = false;
    let again = false;
    async function look() {
      again = true;
      if (reading) return;
      reading = true;
      while (again) {
        again = false;
        await Promise.resolve(latest.current()).catch(() => {}); // each shows its own problems
      }
      reading = false;
    }
    const offs = [listen(topic, look), listen("ready", look)];
    const timer = setInterval(look, BACKUP);
    return () => {
      offs.forEach((off) => off());
      clearInterval(timer);
      again = false;
    };
  }, [topic]);
}
