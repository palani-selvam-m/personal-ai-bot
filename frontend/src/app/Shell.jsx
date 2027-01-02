import { Suspense, lazy, useCallback, useEffect, useRef, useState } from "react";
import { useBots } from "../features/activity/useBots.js";
import { clock } from "../features/activity/words.js";
import { draftRequest } from "../features/arrivals/draft.js";
import { useArrivals } from "../features/arrivals/useArrivals.js";
import { useActions } from "../features/actions/useActions.js";
import Chat from "../features/chat/Chat.jsx";
import { hasRun, isActive, onRunEnd, useRunList } from "../features/chat/runs.js";
import Communication from "../features/communication/Communication.jsx";
import { foldersOf } from "../features/communication/folders.js";
import Connections from "../features/connections/Connections.jsx";
import { sourcesOf, useConnections } from "../features/connections/useConnections.js";
import GetRobot, { canGetRobot } from "../features/desktop/GetRobot.jsx";
import SmallBar from "../features/desktop/SmallBar.jsx";
import { useJobs } from "../features/jobs/useJobs.js";
import Memory, { kindOf } from "../features/memory/Memory.jsx";
import { useMemories } from "../features/memory/useMemories.js";
import { useRequests } from "../features/requests/useRequests.js";
import TeamChart from "../features/team/TeamChart.jsx";
import { apiGet, apiPost } from "../shared/api/client.js";
import { useLive, useLiveConnection } from "../shared/api/live.js";
import Edge from "../shared/components/Edge.jsx";
import Loader from "../shared/components/Loader.jsx";
import { APP_NAME } from "../shared/utils/appName.js";
import { desktop, useDesktop } from "../shared/utils/desktop.js";
import { useSidebar } from "../shared/utils/useShell.js";
import Header from "./Header.jsx";
import Rail from "./Rail.jsx";
import { useRoute } from "./useRoute.js";

// The charts are large and only administrators see them, so they are loaded when they are opened.
const Activity = lazy(() =>
  import("../features/activity/Activity.jsx").catch(() => ({ default: NotLoaded })), // a new version was put online
);
function NotLoaded() {
  return (
    <main className="canvas">
      <div className="canvas-inner">
        <p className="notice" role="alert">This page couldn't be loaded. Please reload Autobot.</p>
        <div><button className="primary" onClick={() => window.location.reload()}>Reload</button></div>
      </div>
    </main>
  );
}

const newChat = () => ({ id: crypto.randomUUID(), messages: [] });

// The chat this tab showed before it was refreshed.
const OPEN_CHAT = "open-chat";
const before = sessionStorage.getItem(OPEN_CHAT);

// Everything once the user is ready to chat. `me.enabled` says whether there is a sign-in.
export default function Shell({ me, look, error, onCloseError, onSignOut, onChart }) {
  const [route, go] = useRoute();
  const view = useDesktop();
  const small = view !== null && view.mode !== "full"; // the floating assistant's small chat
  const page = small ? "chat" : route;
  const [open, toggleRail, closeDrawer] = useSidebar();
  const [chat, setChat] = useState(newChat);
  const [answers, setAnswers] = useState(0);
  const [taught, setTaught] = useState(0);
  const [decided, setDecided] = useState(0);
  const onAction = useCallback(() => setDecided((n) => n + 1), []);
  const onAnswer = useCallback(() => setAnswers((n) => n + 1), []);
  const onMemory = useCallback(() => setTaught((n) => n + 1), []);
  useLive("chats", onAnswer);
  useLive("memories", onMemory);
  useLive("actions", onAction);
  const runs = useRunList();
  const answering = runs.some(isActive);
  const [robotShown, setRobotShown] = useState(false);
  const onRobot = canGetRobot(me) ? () => setRobotShown(true) : null;
  const busy = useRef(false); // whether an answer is being written in the open chat

  // A chat gets a new version when messages were added to it from outside, which shows it afresh.
  const wanted = useRef(""); // the chat clicked last: a slower one before it must not replace it
  const loadChat = useCallback(async (id) => {
    wanted.current = id;
    const messages = await apiGet(`/conversations/${id}`).catch((e) => {
      if (hasRun(id)) return []; // its first answer is still being written, so it is not saved yet
      throw e;
    });
    if (wanted.current !== id) return;
    setChat({
      id,
      version: Date.now(),
      messages: messages.map(({ tools_used, ...m }) => ({ ...m, tools: tools_used })),
    });
  }, []);

  useEffect(() => sessionStorage.setItem(OPEN_CHAT, chat.id), [chat.id]);
  // After a refresh: back to the answer that was being written.
  const untouched = useRef(true);
  if (chat.messages.length || busy.current) untouched.current = false;
  useLiveConnection(() => {
    if (untouched.current && before && hasRun(before)) loadChat(before).catch(() => {});
    untouched.current = false;
  });
  useEffect(
    () =>
      onRunEnd((run) => {
        if (run.status !== "stopped") desktop?.report({ mood: run.status === "done" ? "done" : "failed" });
      }),
    [],
  );

  const connections = useConnections();
  const memories = useMemories(taught);
  const actions = useActions(decided);
  const changes = useActions(decided, "/changes");
  const requests = useRequests(me.enabled);
  const arrivals = useArrivals();
  const bots = useBots(me.enabled);
  const agent = APP_NAME;
  const jobs = useJobs(agent, (job) => {
    desktop?.report({ note: "A follow-up has a result" });
    onAnswer();
    onAction();
    if (job.conversation_id === chat.id && !busy.current) loadChat(chat.id).catch(() => {});
  });

  const sources = sourcesOf(connections.data);
  const rules = memories.items.filter((m) => m.kind === "rule" && m.active).length;
  const waitingActions = [...actions.items, ...changes.items].filter((a) => a.status === "waiting");
  const waitingJobs = jobs.items.filter((j) => j.status === "waiting");
  // What needs a click from the user. Follow-ups that are running do not.
  const folders = foldersOf({ actions: actions.items, changes: changes.items, jobs: jobs.items, requests: requests.data });
  const { waiting, results, checks } = folders.counts;
  const runningJobs = jobs.items.filter((j) => j.status === "running");
  const beingWritten = runs.filter(isActive);
  const working = new Set([...runningJobs, ...beingWritten].map((j) => j.conversation_id));
  // Chats with something to decide or to read.
  const marked = new Set(
    [...waitingActions, ...waitingJobs, ...jobs.items.filter((j) => j.unseen)].map(
      (item) => item.conversation_id,
    ),
  );
  const name = connections.data?.user_name || me.name;

  function show(next) {
    if (small && next !== "chat") desktop.do("expand"); // the other pages need the room
    go(next);
    closeDrawer();
  }

  // `draft` is put into the box, for the user to send.
  function startChat(draft = "") {
    wanted.current = "";
    setChat({ ...newChat(), draft });
    show("chat");
  }

  async function openChat(id) {
    if (id !== chat.id || !busy.current) await loadChat(id);
    show("chat");
    // Results are written into the chat too, so now they have been seen.
    const unseen = jobs.items.filter((j) => j.unseen && j.conversation_id === id);
    if (unseen.length) {
      await apiPost("/jobs/seen", { ids: unseen.map((j) => j.id) }).catch(() => {});
      jobs.refresh();
    }
  }

  // The button that was used goes away with the sidebar, so the keyboard moves on to the other one.
  const toggled = useRef(false);
  function hideOrShow() {
    toggled.current = true;
    toggleRail();
  }
  useEffect(() => {
    if (toggled.current) document.querySelector(`${open ? ".rail" : ".topbar"} .sidebar-button`)?.focus();
    toggled.current = false;
  }, [open]);

  const shared = { go: show, connections, me };
  const bell = { arrivals, go: show, onDraft: (item) => startChat(draftRequest(item)) };
  useEffect(() => {
    document.title = waiting ? `(${waiting}) ${agent}` : agent;
  }, [waiting, agent]);
  useEffect(() => desktop?.report({ agent, waiting, busy: answering }), [agent, waiting, answering]);

  return (
    <div className={`app${small ? " small" : ""}`}>
      {small && (
        <SmallBar name={agent} waiting={waiting} {...bell} onNew={() => startChat()}
          onWaiting={() => show("communication")} />
      )}
      {robotShown && <GetRobot onClose={() => setRobotShown(false)} />}
      <div className={`shell${open ? " open" : ""}`}>
        {!small && (
          <Rail
            me={me}
            name={name}
            page={page}
            go={show}
            open={open}
            onToggle={hideOrShow}
            counts={{ waiting, news: results + checks, memories: memories.items.filter((m) => m.active).length, sources }}
            history={{
              version: answers,
              current: chat.id,
              marked,
              working,
              begun: beingWritten.map((r) => ({ id: r.conversation_id, title: r.question })),
              onOpen: openChat,
              onNew: () => startChat(),
            }}
            onRobot={onRobot}
            onSignOut={onSignOut}
          />
        )}
        {!small && open && (
          <Edge name="sidebar" label="Width of the sidebar" least={220} most={420} normal={280} share={0.45}
            onHide={hideOrShow} />
        )}
        <div className="backdrop" onClick={toggleRail} aria-hidden="true" />
        <div className="workspace">
          {!small && (
            <Header page={page} open={open} onToggle={hideOrShow} rules={rules} waiting={waiting} {...bell} {...look}
              framed={view !== null} />
          )}
          {error && (
            <p className="notice error banner with-icon" role="alert">
              {error} <button className="link" onClick={onCloseError}>Close</button>
            </p>
          )}
          {bots?.paused && (
            <p className="notice banner" role="status">
              Automatic replies between assistants are paused
              {bots.until && !bots.by_hand && `, until about ${clock(bots.until)}`}. Questions go directly to your
              colleagues. Your own chat works as usual.
            </p>
          )}
          {/* The chat stays mounted, so an answer goes on while another page is open. */}
          <div className="page-chat" hidden={page !== "chat"}>
            <Chat
              key={`${chat.id} ${chat.version ?? ""}`}
              chat={chat}
              shown={page === "chat"}
              onAnswer={onAnswer}
              onMemory={onMemory}
              actionsVersion={decided}
              onAction={onAction}
              jobs={jobs}
              busyRef={busy}
              onRobot={onRobot}
              waiting={waiting}
              userName={name}
              sources={sources}
              rules={rules}
              go={show}
            />
          </div>
          {page.startsWith("communication") && (
            <Communication folder={page.split("/")[1] ?? "waiting"} folders={folders} go={show}
              actions={actions} changes={changes} version={decided} onAction={onAction}
              jobs={jobs} requests={requests} onOpenChat={openChat} />
          )}
          {page.startsWith("memory") && <Memory kind={kindOf(page)} memories={memories} go={show} />}
          {page === "connections" && <Connections {...shared} requests={requests} arrivals={arrivals} />}
          {page.startsWith("activity") && (
            <Suspense fallback={<Loader label="Loading" cards={3} />}>
              <Activity view={page.split("/")[1]} go={show} bots={bots} />
            </Suspense>
          )}
          {page === "team" && <TeamChart me={me} go={show} onChange={onChart} />}
        </div>
      </div>
    </div>
  );
}
