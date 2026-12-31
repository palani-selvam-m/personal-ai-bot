import { useEffect, useRef, useState } from "react";
import { apiDelete, apiGet, apiPut } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
import { confirm } from "../../shared/components/Confirm.jsx";
import { EditIcon, TrashIcon } from "../../shared/components/Icons.jsx";
import { stopChat } from "../chat/runs.js";

const LONGEST = 80; // characters of a title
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

// Enter or leaving the field saves, Escape leaves the title as it was.
function Rename({ chat, onSave, onClose }) {
  const [title, setTitle] = useState(chat.title);
  const over = useRef(false); // the field also loses the focus when it closes
  async function finish(save) {
    if (over.current) return;
    over.current = true;
    const wanted = title.trim();
    if (save && wanted && wanted !== chat.title) await onSave(wanted);
    onClose();
  }
  return (
    <input className="rename" autoFocus value={title} maxLength={LONGEST} aria-label="Title of this chat"
      onFocus={(e) => e.target.select()}
      onChange={(e) => setTitle(e.target.value)}
      onBlur={() => finish(true)}
      onKeyDown={(e) => {
        if (e.nativeEvent.isComposing) return;
        if (e.key === "Enter") finish(true);
        if (e.key === "Escape") finish(false);
      }} />
  );
}

// `version` changes whenever a chat was saved. `marked` are the chats with something new,
// `working` those with a follow-up or an answer under way, `begun` new ones whose first answer is
// being written: they are saved only with it.
export default function History({ version, current, marked, working, begun = [], onOpen, onNew }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [changed, setChanged] = useState(0);
  const [renaming, setRenaming] = useState(""); // the ID of a chat

  useEffect(() => {
    apiGet("/conversations")
      .then((d) => {
        setData(d);
        setError("");
      })
      .catch((e) => setError(e.message));
  }, [version, changed]);

  async function open(id) {
    try {
      await onOpen(id);
      setError("");
    } catch (e) {
      setError(e.message);
    }
  }

  async function rename(chat, title) {
    try {
      await apiPut(`/conversations/${chat.id}/title`, { title });
      // At once, so that the old title does not come back for a moment.
      setData((d) => ({ ...d, items: d.items.map((c) => (c.id === chat.id ? { ...c, title } : c)) }));
      setError("");
    } catch (e) {
      setError(e.message);
    }
  }

  async function remove(chat) {
    if (!(await confirm({ title: "Delete this chat?", text: chat.title, action: "Delete", danger: true }))) return;
    try {
      await stopChat(chat.id);
      await apiDelete(`/conversations/${chat.id}`);
      setChanged((n) => n + 1);
      if (chat.id === current) onNew();
    } catch (e) {
      setError(e.message);
    }
  }

  const saved = new Set(data?.items.map((c) => c.id));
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
      {begun.filter((c) => !saved.has(c.id)).map((c) => (
        <ul key={c.id}>
          <li>
            <Button className="open-chat" aria-current={c.id === current ? "true" : undefined}
              title={c.title} onClick={() => open(c.id)}>
              <span>{c.title}</span>
              <span className="dot running" role="img" aria-label="Being answered" title="Being answered" />
            </Button>
          </li>
        </ul>
      ))}
      {data?.configured && data.items.length === 0 && !begun.length && <p className="muted">No saved chats yet.</p>}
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
            {chats.map((c) => c.id === renaming ? (
              <li key={c.id}>
                <Rename chat={c} onSave={(title) => rename(c, title)} onClose={() => setRenaming("")} />
              </li>
            ) : (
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
                <button className="tool-btn" aria-label={`Rename ${c.title}`} title="Rename"
                  onClick={() => setRenaming(c.id)}>
                  <EditIcon />
                </button>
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
