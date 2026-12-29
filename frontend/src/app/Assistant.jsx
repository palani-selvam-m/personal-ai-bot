import { useCallback, useRef, useState } from "react";
import Activity from "../features/actions/Activity.jsx";
import Chat from "../features/chat/Chat.jsx";
import Connections from "../features/connections/Connections.jsx";
import History from "../features/history/History.jsx";
import Followups from "../features/jobs/Followups.jsx";
import { useJobs } from "../features/jobs/useJobs.js";
import Memory from "../features/memory/Memory.jsx";
import Requests from "../features/requests/Requests.jsx";
import { apiGet } from "../shared/api/client.js";

const newChat = () => ({ id: crypto.randomUUID(), messages: [] });

// The page once the user is ready to chat. `me.enabled` says whether there is a sign-in.
export default function Assistant({ me, onSetup, onSignOut }) {
  const [page, setPage] = useState("chat");
  const [chat, setChat] = useState(newChat);
  const [answers, setAnswers] = useState(0);
  const [memories, setMemories] = useState(0);
  const [actions, setActions] = useState(0);
  const onAction = useCallback(() => setActions((n) => n + 1), []);
  const onAnswer = useCallback(() => setAnswers((n) => n + 1), []);
  const onMemory = useCallback(() => setMemories((n) => n + 1), []);

  // A chat gets a new version when messages were added to it from outside, which shows it afresh.
  const loadChat = useCallback(async (id) => {
    const messages = await apiGet(`/conversations/${id}`);
    setChat({
      id,
      version: Date.now(),
      messages: messages.map(({ tools_used, ...m }) => ({ ...m, tools: tools_used })),
    });
  }, []);
  const busy = useRef(false); // whether an answer is being written in the open chat
  const jobs = useJobs((job) => {
    onAnswer();
    onAction();
    if (job.conversation_id === chat.id && !busy.current) loadChat(chat.id).catch(() => {});
  });

  async function openChat(id) {
    await loadChat(id);
    setPage("chat");
  }

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <span className="logo">TL</span>
          <div>
            <h1>TL Agent</h1>
            <p>{me.email || "Your work assistant"}</p>
          </div>
        </div>
        {me.enabled && (
          <div className="row">
            <button onClick={() => setPage(page === "chat" ? "requests" : "chat")}>
              {page === "chat" ? "Requests" : "Chat"}
            </button>
            <button onClick={onSetup}>Setup</button>
            <button onClick={onSignOut}>Sign out</button>
          </div>
        )}
        <History
          version={answers}
          current={chat.id}
          onOpen={openChat}
          onNew={() => {
            setChat(newChat());
            setPage("chat");
          }}
        />
        <Followups
          jobs={jobs}
          onOpenChat={(id) => openChat(id).catch((e) => window.alert(e.message))}
        />
        <Activity version={actions} onChange={onAction} />
        <Memory version={memories} onChange={onMemory} />
        <Connections email={me.email} />
        <p className="footnote">Changes and sends nothing without your approval. Answers can be wrong, so check the sources.</p>
      </aside>
      {/* The chat stays mounted so that the conversation survives a visit to Requests. */}
      <div className="page" hidden={page !== "chat"}>
        <Chat
          key={`${chat.id} ${chat.version ?? ""}`}
          chat={chat}
          onAnswer={onAnswer}
          onMemory={onMemory}
          actionsVersion={actions}
          onAction={onAction}
          jobs={jobs}
          busyRef={busy}
        />
      </div>
      {page === "requests" && <Requests />}
    </div>
  );
}
