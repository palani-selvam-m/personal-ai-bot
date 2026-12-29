import { useEffect, useState } from "react";
import { readPreference, savePreference } from "./preferences.js";

const NARROW = "(max-width: 760px)";

export const THEMES = {
  warm: { name: "Warm Light", dot: "#c83e18" },
  obsidian: { name: "Obsidian Dark", dot: "#f25c33" },
  slate: { name: "Crisp Slate", dot: "#47546e" },
};

// index.html sets the first theme, before the page is drawn.
export function useTheme() {
  const [theme, setTheme] = useState(document.documentElement.dataset.theme || "warm");

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  // Follow the system until the user has picked a theme.
  useEffect(() => {
    const dark = window.matchMedia("(prefers-color-scheme: dark)");
    const follow = () => {
      if (!readPreference("theme")) setTheme(dark.matches ? "obsidian" : "warm");
    };
    dark.addEventListener("change", follow);
    return () => dark.removeEventListener("change", follow);
  }, []);

  function choose(next) {
    savePreference("theme", next);
    setTheme(next);
  }

  return [theme, choose];
}

// On a wide screen the sidebar stays as the user left it. On a narrow one it is
// a drawer that starts closed.
export function useSidebar() {
  const [narrow, setNarrow] = useState(() => window.matchMedia(NARROW).matches);
  const [wideOpen, setWideOpen] = useState(() => readPreference("sidebar") !== "closed");
  const [drawerOpen, setDrawerOpen] = useState(false);
  const open = narrow ? drawerOpen : wideOpen;

  useEffect(() => {
    const query = window.matchMedia(NARROW);
    const update = () => {
      setNarrow(query.matches);
      setDrawerOpen(false);
    };
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);

  useEffect(() => {
    if (!narrow || !drawerOpen) return undefined;
    const close = (event) => event.key === "Escape" && setDrawerOpen(false);
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [narrow, drawerOpen]);

  function toggle() {
    if (narrow) {
      setDrawerOpen(!drawerOpen);
    } else {
      savePreference("sidebar", wideOpen ? "closed" : "open");
      setWideOpen(!wideOpen);
    }
  }

  const closeDrawer = () => setDrawerOpen(false);

  return [open, toggle, closeDrawer];
}
