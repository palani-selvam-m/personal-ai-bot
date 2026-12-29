import { useEffect, useState } from "react";
import { apiDelete, apiGet } from "../../shared/api/client.js";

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
        <h2>Chats</h2>
        <button className="link" onClick={onNew}>
          New chat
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
                <button className="link" aria-label={`Delete ${c.title}`} onClick={() => remove(c)}>
                  Delete
                </button>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
