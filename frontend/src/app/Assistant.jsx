import { useCallback, useRef, useState } from "react";
import {
  BotIcon,
  ChatIcon,
  MoonIcon,
  ShieldIcon,
  SidebarIcon,
  SunIcon,
  TeamIcon,
} from "../shared/components/Icons.jsx";
import { useSidebar, useTheme } from "../shared/utils/useShell.js";
import AccountMenu from "./AccountMenu.jsx";
import Activity from "../features/actions/Activity.jsx";
import Chat from "../features/chat/Chat.jsx";
import Connections from "../features/connections/Connections.jsx";
import History from "../features/history/History.jsx";
import Followups from "../features/jobs/Followups.jsx";
import { useJobs } from "../features/jobs/useJobs.js";
import Memory from "../features/memory/Memory.jsx";
import Requests from "../features/requests/Requests.jsx";
import { useRequests } from "../features/requests/useRequests.js";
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
  const [theme, toggleTheme] = useTheme();
  const [open, toggleSidebar, closeDrawer] = useSidebar();
  const [status, setStatus] = useState(null); // of the connections
  const userName = status?.user_name || "";
  const connected = status?.items.filter((i) => i.status === "connected").map((i) => i.name);
  // Which mail service to show: Outlook is offered to signed-in users only, and is
  // their default, as on the Mail card.
  const outlook = status?.items.find((i) => i.name === "outlook");
  const gmailOn = connected?.includes("gmail");
  const mail = outlook && (outlook.status === "connected" || !gmailOn) ? "outlook" : "gmail";
  const themeLabel = theme === "dark" ? "Switch to light theme" : "Switch to dark theme";
  const sidebarLabel = open ? "Hide sidebar" : "Show sidebar";

  function startChat() {
    setChat(newChat());
    setPage("chat");
    closeDrawer();
  }

  const requests = useRequests(me.enabled);
  const asked = requests.data?.pending.length || 0;
  const requestsLabel = asked ? `Requests, ${asked} waiting` : "Requests";

  const jobs = useJobs((job) => {
    onAnswer();
    onAction();
    if (job.conversation_id === chat.id && !busy.current) loadChat(chat.id).catch(() => {});
  });

  async function openChat(id) {
    await loadChat(id);
    setPage("chat");
    closeDrawer();
  }

  return (
    <div className={`shell${open ? " sidebar-open" : ""}`}>
      <aside className="sidebar" id="sidebar">
        <div className="sidebar-inner">
          <div className="brand">
            <span className="logo">
              <BotIcon />
            </span>
            <div>
              <h1>TL Agent</h1>
              <p>Your work assistant</p>
            </div>
          </div>
          <History version={answers} current={chat.id} onOpen={openChat} onNew={startChat} />
          <Followups
            jobs={jobs}
            onOpenChat={(id) => openChat(id).catch((e) => window.alert(e.message))}
          />
          <Activity version={actions} onChange={onAction} />
          <Memory version={memories} onChange={onMemory} />
          <Connections me={me} onStatus={setStatus} />
          <p className="footnote">
            <ShieldIcon /> Changes and sends nothing without your approval.
          </p>
        </div>
      </aside>
      <div className="backdrop" onClick={toggleSidebar} aria-hidden="true" />
      <div className="workspace">
        <header className="topbar">
          <button
            className="icon-button"
            onClick={toggleSidebar}
            aria-label={sidebarLabel}
            aria-expanded={open}
            aria-controls="sidebar"
            title={sidebarLabel}
          >
            <SidebarIcon />
          </button>
          {/* The sidebar holds the name, so show it here while the sidebar is closed. */}
          {!open && (
            <div className="brand compact">
              <span className="logo">
                <BotIcon />
              </span>
              <strong>TL Agent</strong>
            </div>
          )}
          <span className="spacer" />
          {me.enabled && (
            <button
              className="top-link"
              onClick={() => setPage(page === "chat" ? "requests" : "chat")}
              aria-label={page === "chat" ? requestsLabel : "Back to chat"}
            >
              {page === "chat" ? <TeamIcon /> : <ChatIcon />}
              <span>{page === "chat" ? "Requests" : "Back to chat"}</span>
              {page === "chat" && asked > 0 && <b className="badge new">{asked}</b>}
            </button>
          )}
          <button
            className="icon-button"
            onClick={toggleTheme}
            aria-label={themeLabel}
            title={themeLabel}
          >
            {theme === "dark" ? <SunIcon /> : <MoonIcon />}
          </button>
          {(me.enabled || userName) && (
            <AccountMenu me={me} name={userName || me.name} onSetup={onSetup} onSignOut={onSignOut} />
          )}
        </header>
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
            userName={userName}
            connected={connected}
            mail={mail}
            onNew={startChat}
          />
        </div>
        {page === "requests" && <Requests requests={requests} />}
      </div>
    </div>
  );
}
