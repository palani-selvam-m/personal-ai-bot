import { useSyncExternalStore } from "react";
import { apiDelete, apiPost, apiStream } from "../../shared/api/client.js";
import { listen } from "../../shared/api/live.js";

// The user's answers under way and those that ended lately. The server makes them whether or not a
// page is open; this only follows. Kept outside React, so that each new word redraws only its chat.

let runs = new Map(); // ID -> run, as the server describes it. Runs are replaced, never changed
let list = []; // the same without their texts, for those who only need to know which there are
const watchers = new Set();
const enders = new Set();
const streams = new Map(); // of visitors, see below

export const isActive = (run) => run?.status === "running" || run?.status === "sending";
export const hasRun = (chatId) => [...runs.values()].some((r) => r.conversation_id === chatId);

function put(next) {
  const statuses = (all) => [...all.values()].map((r) => `${r.id} ${r.status}`).join();
  const before = runs;
  runs = next;
  if (statuses(before) !== statuses(next)) list = [...next.values()];
  for (const run of next.values())
    if (isActive(before.get(run.id)) && !isActive(run)) enders.forEach((end) => end(run));
  watchers.forEach((watch) => watch());
}

const set = (run) => put(new Map(runs).set(run.id, run));

function take(id, event) {
  const run = runs.get(id);
  if (!isActive(run)) return;
  if (event.type === "progress") set({ ...run, steps: [...run.steps, event.text] });
  if (event.type === "delta") set({ ...run, text: run.text + event.text });
  if (event.type === "reset") set({ ...run, text: "" });
}

listen("run", (part) => (part.type === "run" ? set(part.run) : take(part.id, part)));

// How all of them stand, after the connection was opened. One the server no longer knows was cut off.
listen("ready", (state) => {
  const next = new Map(state.runs.map((run) => [run.id, run]));
  for (const run of runs.values()) {
    if (next.has(run.id)) continue;
    const lost = run.status === "running" && !streams.has(run.id);
    next.set(run.id, lost ? { ...run, status: "interrupted" } : run);
  }
  put(next);
});

// Asks the question, and returns the ID of its run at once. `onQueued` is called if the chat was busy
// after all, for example from another window: then the question waits for its turn.
export function startRun(body, onQueued) {
  const id = crypto.randomUUID();
  const next = new Map(runs);
  for (const old of runs.values()) {
    if (old.conversation_id !== body.conversation_id || isActive(old)) continue;
    next.delete(old.id); // the new one takes its place
    if (old.status === "interrupted") apiDelete(`/runs/${old.id}`).catch(() => {});
  }
  const run = { id, conversation_id: body.conversation_id, question: body.question, status: "sending",
    steps: [], text: "", answer: null, problem: "", created_at: new Date().toISOString() };
  put(next.set(id, run));
  apiPost("/runs", { id, ...body }).then(
    (sent) => {
      if (runs.get(id)?.status !== "sending") return;
      if (!sent?.queued) return set({ ...runs.get(id), status: "running" });
      onQueued(id);
      const without = new Map(runs);
      without.delete(id);
      put(without);
    },
    (e) => ([403, 404].includes(e.status) ? stream(id, body) : end(id, { status: "failed", problem: e.message })),
  );
  return id;
}

// For a chat that is being answered: it waits there, or begins at once if that has just ended.
export const sendLater = (body) => apiPost("/runs", { id: crypto.randomUUID(), ...body });

const end = (id, values) => isActive(runs.get(id)) && set({ ...runs.get(id), ...values });

// A visitor through a tunnel without sign-in may ask, but hears nothing of the owner's. Their answer
// comes as the reply to their own request, and ends with it. So does everyone's from a server that is
// older than this page (404).
async function stream(id, body) {
  const stop = new AbortController();
  streams.set(id, stop);
  try {
    const answer = await apiStream("/ask/stream", body, (event) => take(id, event), stop.signal);
    end(id, { status: "done", answer });
  } catch (e) {
    end(id, stop.signal.aborted ? { status: "stopped" } : { status: "failed", problem: e.message });
  } finally {
    streams.delete(id);
  }
}

export function stopRun(id) {
  if (streams.has(id)) return streams.get(id).abort();
  return apiPost(`/runs/${id}/stop`, {}).catch(() => {}); // the button stays, to try again
}

// Before a chat is deleted: its answer would otherwise be saved and bring the chat back.
export const stopChat = (chatId) =>
  Promise.all([...runs.values()].filter((r) => r.conversation_id === chatId && isActive(r)).map((r) => stopRun(r.id)));

function watch(changed) {
  watchers.add(changed);
  return () => watchers.delete(changed);
}

// Those of a chat, in the order they were asked.
export function runsOf(chatId) {
  const made = (run) => (isActive(run) ? Number.MAX_VALUE : Date.parse(run.created_at));
  return [...runs.values()].filter((r) => r.conversation_id === chatId).sort((a, b) => made(a) - made(b));
}

export const useRun = (chatId) => useSyncExternalStore(watch, () => runsOf(chatId).at(-1) ?? null);

export const useRunList = () => useSyncExternalStore(watch, () => list);

export function onRunEnd(hear) {
  enders.add(hear);
  return () => enders.delete(hear);
}
