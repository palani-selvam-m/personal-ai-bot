import { useEffect, useState } from "react";
import { apiDelete, apiGet } from "../../shared/api/client.js";
import {
  ChatIcon,
  PlusIcon,
  TrashIcon,
} from "../../shared/components/Icons.jsx";
import SectionToggle from "../../shared/components/SectionToggle.jsx";

// `version` changes whenever a chat was saved.
export default function History({ version, current, onOpen, onNew }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [removed, setRemoved] = useState(0);

  useEffect(() => {
    apiGet("/conversations")
      .then((d) => {
        setData(d);
        setError("");
      })
      .catch((e) => setError(e.message));
  }, [version, removed]);

  async function open(id) {
    try {
      await onOpen(id);
    } catch (e) {
      setError(e.message);
    }
  }

  async function remove(chat) {
    if (!window.confirm(`Delete this chat?\n\n${chat.title}`)) return;
    try {
      await apiDelete(`/conversations/${chat.id}`);
      setRemoved((n) => n + 1);
      if (chat.id === current) onNew();
    } catch (e) {
      setError(e.message);
    }
  }

  return (
    <section className="panel" aria-label="Chats">
      <div className="section-title">
        <SectionToggle name="chats">
          <ChatIcon /> Chats
        </SectionToggle>
        <button className="link" onClick={onNew}>
          <PlusIcon /> New chat
        </button>
      </div>
      {error && <p className="notice error">{error}</p>}
      {data?.configured && data.items.length === 0 && <p className="muted">No saved chats yet.</p>}
      {data?.items.length > 0 && (
        <details open>
          <summary>Deleted 30 days after the last message</summary>
          <ul className="list chats">
            {data.items.map((c) => (
              <li key={c.id}>
                <button
                  className={`open${c.id === current ? " current" : ""}`}
                  title={new Date(c.updated_at).toLocaleString()}
                  onClick={() => open(c.id)}
                >
                  {c.title}
                </button>
                <button
                  className="tool-btn"
                  aria-label={`Delete ${c.title}`}
                  title="Delete"
                  onClick={() => remove(c)}
                >
                  <TrashIcon />
                </button>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
