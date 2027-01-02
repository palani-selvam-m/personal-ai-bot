import { useState } from "react";

const kept = new Map();

// Like useState, but what the user typed or ticked is still there when they come back to it.
// Only until the page is loaded again.
export function useKept(key, start) {
  const [, draw] = useState(0);
  function set(value) {
    kept.set(key, value);
    draw((n) => n + 1);
  }
  return [kept.has(key) ? kept.get(key) : start, set];
}
