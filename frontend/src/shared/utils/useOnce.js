import { useRef, useState } from "react";

// Runs an action, and ignores further clicks until its promise is settled. The lock is a ref,
// because a second click can come before the page has been drawn again.
export function useOnce(action) {
  const locked = useRef(false);
  const [working, setWorking] = useState(false);

  async function run(...args) {
    args[0]?.preventDefault?.(); // also for a form that is ignored, or the page would reload
    if (locked.current) return;
    locked.current = true;
    try {
      const result = action(...args); // at once: a new tab is only allowed right after a click
      if (typeof result?.then !== "function") return;
      setWorking(true);
      await result;
    } finally {
      locked.current = false;
      setWorking(false);
    }
  }
  return [run, working];
}

export const pause = (milliseconds) => new Promise((done) => setTimeout(done, milliseconds));

// Goes to another address. Until it opens, the button stays locked.
export function leaveTo(url) {
  window.location.assign(url);
  return pause(8000);
}
