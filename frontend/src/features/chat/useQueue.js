import { useEffect, useState } from "react";
import { apiGet } from "../../shared/api/client.js";
import { useLive } from "../../shared/api/live.js";

const NONE = { configured: false, items: [], paused: "" };

// The messages that wait in a chat. Not for visitors, and not without a database.
export function useQueue(chatId) {
  const [queue, setQueue] = useState(NONE);
  const read = () => apiGet(`/queue/${chatId}`).then(setQueue);
  useLive("queue", read);
  useEffect(() => {
    read().catch(() => {});
  }, [chatId]); // eslint-disable-line react-hooks/exhaustive-deps
  return queue;
}
