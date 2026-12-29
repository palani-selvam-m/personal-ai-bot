// Per-browser display choices. Storage can be blocked, so failures are ignored.
export function readPreference(name) {
  try {
    return localStorage.getItem(`tl-agent:${name}`);
  } catch {
    return null;
  }
}

export function savePreference(name, value) {
  try {
    localStorage.setItem(`tl-agent:${name}`, value);
  } catch {
    // The choice then lasts only until the page reloads.
  }
}
