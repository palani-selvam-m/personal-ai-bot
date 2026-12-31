import { useCallback, useEffect, useRef, useState } from "react";
import { apiGet, apiPost } from "../../shared/api/client.js";
import { useLive } from "../../shared/api/live.js";
import { desktop } from "../../shared/utils/desktop.js";

const AT_ONCE = 3; // more than this become one notification

export const CHANNELS = { gmail: "Gmail", outlook: "Outlook", teams: "Teams" };

function show(title, body, tag) {
  const note = new Notification(title, { body, tag });
  note.onclick = () => window.focus();
}

// Who wrote, never what: others may see the screen.
function notify(items) {
  if (!items.length) return;
  if (desktop) {
    // The robot says it. It is hidden while the full window is open, so then Windows does.
    const [{ sender, title }] = items;
    const one = sender ? `New message from ${sender}` : title;
    desktop.report({ note: items.length > 1 ? `${items.length} new messages` : one });
    if (desktop.state().mode !== "full") return;
  }
  if (!("Notification" in window) || Notification.permission !== "granted") return;
  if (items.length > AT_ONCE) {
    show(`${items.length} new messages`, "Open the bell to see them.", "arrivals");
    return;
  }
  for (const item of items)
    show(item.sender ? `New message from ${item.sender}` : item.title, CHANNELS[item.channel], item.id);
}

// New mail and messages, told by the server while the page is open.
export function useArrivals() {
  const [data, setData] = useState(null);
  const known = useRef(null); // those this page has seen

  const refresh = useCallback(async () => {
    const found = await apiGet("/arrivals").catch(() => null); // then the bell stays as it was
    if (!found) return;
    notify(found.items.filter((i) => !i.seen && known.current && !known.current.has(i.id)));
    known.current = new Set(found.items.map((i) => i.id));
    setData(found);
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);
  useLive("arrivals", refresh);

  const markSeen = useCallback(
    (ids) => apiPost("/arrivals/seen", { ids }).then(refresh).catch(() => {}),
    [refresh],
  );

  return { data, items: data?.items ?? [], unseen: data?.unseen ?? 0, refresh, markSeen };
}
