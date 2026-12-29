// The floating assistant asks for a sign-in by opening /desktop in the browser. Kept in this tab,
// because the user may have to sign in with Google and the ERP first.
const KEY = "tl-agent:desktop";
const WITHIN = 15 * 60 * 1000; // milliseconds

export function readLink() {
  try {
    const { pathname, search } = window.location;
    if (pathname === "/desktop") {
      const query = new URLSearchParams(search);
      const link = { challenge: query.get("challenge"), port: query.get("port"), at: Date.now() };
      window.history.replaceState(null, "", "/");
      if (!/^[\w-]{43}$/.test(link.challenge) || !/^\d{4,5}$/.test(link.port)) return null;
      sessionStorage.setItem(KEY, JSON.stringify(link));
    }
    const link = JSON.parse(sessionStorage.getItem(KEY));
    return link && Date.now() - link.at < WITHIN ? link : null;
  } catch {
    return null;
  }
}

export const forgetLink = () => sessionStorage.removeItem(KEY);
