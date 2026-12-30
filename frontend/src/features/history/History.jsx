import { useEffect, useState } from "react";
import { apiDelete, apiGet } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
import { TrashIcon } from "../../shared/components/Icons.jsx";

const DAY = 24 * 60 * 60 * 1000;

function grouped(chats) {
  const midnight = new Date().setHours(0, 0, 0, 0);
  const groups = { Today: [], "Previous 7 days": [], Older: [] };
  for (const chat of chats) {
    const at = new Date(chat.updated_at).getTime();
    const group = at >= midnight ? "Today" : at >= midnight - 7 * DAY ? "Previous 7 days" : "Older";
    groups[group].push(chat);
  }
  return Object.entries(groups).filter(([, found]) => found.length);
}

// `version` changes whenever a chat was saved. `marked` are the chats with something new,
// `working` those with a follow-up that is running.
export default function History({ version, current, marked, working, onOpen, onNew }) {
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
      setError("");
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
    <section className="history" aria-label="Chats">
      {error && <p className="notice error">{error}</p>}
      {!data && !error && (
        <div className="history-loader" role="status" aria-label="Reading your chats">
          {[80, 60, 72].map((width) => (
            <span key={width} className="loader-line" style={{ width: `${width}%` }} />
          ))}
        </div>
      )}
      {data?.configured && data.items.length === 0 && <p className="muted">No saved chats yet.</p>}
      {data && !data.configured && <p className="muted">Chats are not saved without a database.</p>}
      {grouped(data?.items ?? []).map(([name, chats], i) => (
        <div key={name}>
          <div className="group">
            <h2 className="caps">{name}</h2>
            {i === 0 && (
              <small title="A chat is deleted 30 days after its last message">Kept 30 days</small>
            )}
          </div>
          <ul>
            {chats.map((c) => (
              <li key={c.id}>
                <Button
                  className="open-chat"
                  aria-current={c.id === current ? "true" : undefined}
                  title={`${c.title}\n${new Date(c.updated_at).toLocaleString()}`}
                  onClick={() => open(c.id)}
                >
                  <span>{c.title}</span>
                  {working.has(c.id) && !marked.has(c.id) && (
                    <span className="dot running" role="img" aria-label="In progress" title="In progress" />
                  )}
                  {marked.has(c.id) && (
                    <span className="dot amber" role="img" aria-label="Something to look at" />
                  )}
                </Button>
                <Button className="tool-btn" aria-label={`Delete ${c.title}`} title="Delete"
                  onClick={() => remove(c)}>
                  <TrashIcon />
                </Button>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </section>
  );
}
