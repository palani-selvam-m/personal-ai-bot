import { readFileSync, writeFileSync } from "node:fs";

// What this computer remembers. Nothing secret: the sign-in is a cookie in the browser engine.
const DEFAULTS = {
  robot: null, // its place: { x, y }
  size: "medium",
  shown: true,
  met: false, // whether the first sign-in was offered
  private: true, // hidden from screen sharing and screenshots
  small: { width: 400, height: 620 },
  full: null, // the place and size of the full window
};

export function openSettings(file) {
  let values = { ...DEFAULTS };
  try {
    values = { ...DEFAULTS, ...JSON.parse(readFileSync(file, "utf8")) };
  } catch {
    // The first start, or a damaged file: start afresh.
  }
  return {
    get: (name) => values[name],
    set(name, value) {
      values = { ...values, [name]: value };
      try {
        writeFileSync(file, JSON.stringify(values, null, 2));
      } catch {
        // Not remembered, but it still works until the program is closed.
      }
    },
  };
}
