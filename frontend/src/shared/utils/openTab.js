import { desktop } from "./desktop.js";

// Sign-in pages open in their own tab, so the app stays where it was. A tab opened this way
// can close itself afterwards. `opener` is cleared so that the other site cannot reach this one.
let waitUntil = 0;

export const signInStarted = () => Date.now() < waitUntil;

export function openTab(url) {
  waitUntil = Date.now() + 10 * 60 * 1000;
  if (desktop) {
    // The browser has its own sign-in, so it opens the page that says whose accounts these are.
    window.open("/connections", "_blank");
    return;
  }
  const tab = window.open(url, "_blank");
  if (tab) tab.opener = null;
  else window.location.assign(url); // the browser blocked the new tab
}
