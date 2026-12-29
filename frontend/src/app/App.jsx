import { useCallback, useRef, useState } from "react";
import Activity from "../features/actions/Activity.jsx";
import Chat from "../features/chat/Chat.jsx";
import Connections from "../features/connections/Connections.jsx";
import History from "../features/history/History.jsx";
import Followups from "../features/jobs/Followups.jsx";
import { useJobs } from "../features/jobs/useJobs.js";
import Memory from "../features/memory/Memory.jsx";
import { apiGet } from "../shared/api/client.js";
import "./app.css";

const newChat = () => ({ id: crypto.randomUUID(), messages: [] });

export default function App() {
  const [chat, setChat] = useState(newChat);
  const [answers, setAnswers] = useState(0);
  const [memories, setMemories] = useState(0);
  const [actions, setActions] = useState(0);
  const onAction = useCallback(() => setActions((n) => n + 1), []);
  const onAnswer = useCallback(() => setAnswers((n) => n + 1), []);
  const onMemory = useCallback(() => setMemories((n) => n + 1), []);

  // A chat gets a new version when messages were added to it from outside, which shows it afresh.
  const openChat = useCallback(async (id) => {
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
    if (job.conversation_id === chat.id && !busy.current) openChat(chat.id).catch(() => {});
  });

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <span className="logo">TL</span>
          <div>
            <h1>TL Agent</h1>
            <p>Your work assistant</p>
          </div>
        </div>
        <History
          version={answers}
          current={chat.id}
          onOpen={openChat}
          onNew={() => setChat(newChat())}
        />
        <Followups
          jobs={jobs}
          onOpenChat={(id) => openChat(id).catch((e) => window.alert(e.message))}
        />
        <Activity version={actions} onChange={onAction} />
        <Memory version={memories} onChange={onMemory} />
        <Connections />
        <p className="footnote">Changes and sends nothing without your approval. Answers can be wrong, so check the sources.</p>
      </aside>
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
  );
}
