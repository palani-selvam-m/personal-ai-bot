import { useSyncExternalStore } from "react";

// The floating assistant's program, if the page runs inside it (desktop/preload.cjs), else null.
export const desktop = window.desktop ?? null;

let state = desktop?.state() ?? null;
const listeners = new Set();
desktop?.onState((next) => {
  state = next;
  listeners.forEach((listener) => listener());
});

const subscribe = (listener) => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

// What the program says: { mode: "closed" | "small" | "full", … }. In a browser it is null.
export const useDesktop = () => useSyncExternalStore(subscribe, () => state);
