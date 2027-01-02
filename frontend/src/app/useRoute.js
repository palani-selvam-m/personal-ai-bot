import { useCallback, useEffect, useState } from "react";

const PAGES = ["chat", "communication", "communication/working", "communication/done", "memory", "memory/facts", "memory/playbooks", "connections", "team", "activity",
  ...["requests", "failures", "time", "cost", "hours", "lookups", "people", "sign-ins"].map((view) => `activity/${view}`)];
const OLD = { admin: "team", access: "connections", actions: "communication", progress: "communication/working" };

function current() {
  const name = window.location.pathname.replace(/^\/|\/$/g, "");
  const page = OLD[name] || name;
  return PAGES.includes(page) ? page : "chat";
}

// The page in the address, so that reloading, Back and a link to a page all work.
export function useRoute() {
  const [page, setPage] = useState(current);

  useEffect(() => {
    // An old or unknown address, or what a sign-in left behind.
    if (window.location.pathname !== `/${page}` || window.location.search)
      window.history.replaceState(null, "", `/${page}`);
    const back = () => setPage(current());
    window.addEventListener("popstate", back);
    return () => window.removeEventListener("popstate", back);
  }, []);

  const go = useCallback((next) => {
    if (next !== current()) window.history.pushState(null, "", `/${next}`);
    setPage(next);
  }, []);

  return [page, go];
}
