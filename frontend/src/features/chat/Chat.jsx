import { useEffect, useLayoutEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { apiPost, apiStream } from "../../shared/api/client.js";
import {
  BotIcon,
  ChartIcon,
  ChatIcon,
  CheckIcon,
  ErpLogo,
  FlagIcon,
  GmailLogo,
  OutlookLogo,
  PlugIcon,
  PlusIcon,
  ReplyIcon,
  SearchIcon,
  SendIcon,
  StopIcon,
  TasksIcon,
  TeamIcon,
  TeamsLogo,
} from "../../shared/components/Icons.jsx";
import ActionCard from "../actions/ActionCard.jsx";
import ChatJobs from "../jobs/ChatJobs.jsx";
import Learned from "../memory/Learned.jsx";
import Message from "./Message.jsx";

const SUGGESTIONS = [
  { source: "gmail", mail: true, Icon: null, text: "Summarise my emails from the last 3 days" },
  { source: "gmail", Icon: ReplyIcon, text: "Which client mails are waiting for my reply?" },
  { source: "gmail", Icon: FlagIcon, text: "What commitments did we make to clients this week?" },
  { source: "erp", Icon: TasksIcon, text: "Which of my tasks are pending or overdue?" },
  { source: "erp", Icon: ChartIcon, text: "What is the status of my projects?" },
  { source: "teams", Icon: ChatIcon, text: "Which Teams messages need a follow-up from me?" },
  { source: "teams", Icon: TeamIcon, text: "What did my team discuss on Teams today?" },
];

const MAIL = {
  gmail: { name: "gmail", label: "Gmail", Logo: GmailLogo },
  outlook: { name: "outlook", label: "Outlook", Logo: OutlookLogo },
};

const SOURCES = [
  { name: "erp", label: "ERP", Logo: ErpLogo },
  { name: "teams", label: "Teams", Logo: TeamsLogo },
];

// Up to six, taking one from each connected source in turn.
function suggestionsFor(sources) {
  // Outlook is asked about mail in the same words as Gmail.
  const kinds = [...new Set(sources.map((name) => (name === "outlook" ? "gmail" : name)))];
  const groups = kinds.map((name) => SUGGESTIONS.filter((s) => s.source === name));
  return [0, 1, 2, 3, 4, 5]
    .flatMap((i) => groups.map((group) => group[i]))
    .filter(Boolean)
    .slice(0, 6);
}

function greeting() {
  const hour = new Date().getHours();
  if (hour < 12) return "Good morning";
  return hour < 17 ? "Good afternoon" : "Good evening";
}

// Answers are built from other people's text, so never load remote images from
// them: an image address could carry data out.
const MARKDOWN = {
  img: ({ alt }) => <span>[image: {alt}]</span>,
  a: ({ href, children }) => (
    <a href={href} target="_blank" rel="noreferrer" title={href}>
      {children}
    </a>
  ),
};

function Working({ steps }) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => clearInterval(timer);
  }, []);
  const all = steps.length ? steps : ["Starting"];
  return (
    <div className="searching">
      <ul className="progress" role="status">
        {all.map((step, i) => (
          <li key={i}>
            {i === all.length - 1 ? (
              <>
                <span className="searching-icon">
                  <SearchIcon />
                </span>
                <span className="shimmer">{step}…</span>
                <small aria-hidden="true">{seconds}s</small>
              </>
            ) : (
              <>
                <CheckIcon />
                <span>{step}</span>
              </>
            )}
          </li>
        ))}
      </ul>
      <div className="skeleton" aria-hidden="true">
        <span />
        <span />
        <span />
      </div>
    </div>
  );
}

export default function Chat({
  chat,
  onAnswer,
  onMemory,
  actionsVersion,
  onAction,
  jobs,
  busyRef,
  userName,
  connected,
  mail = "gmail",
  onNew,
}) {
  const [messages, setMessages] = useState(chat.messages);
  const MailLogo = MAIL[mail].Logo;
  const [question, setQuestion] = useState("");
  const [live, setLive] = useState(null); // the answer being made: { steps, text }
  const busy = live !== null;
  // Showing the chat afresh would lose an answer being made or a question being typed.
  busyRef.current = busy || question.trim() !== "";
  const running = useRef(null);
  const scroller = useRef(null);
  const atEnd = useRef(true);
  const end = useRef(null);
  const input = useRef(null);

  useEffect(() => () => running.current?.abort(), []);

  // The box grows with the text, up to the max-height set in the CSS.
  useLayoutEffect(() => {
    const box = input.current;
    box.style.height = "auto";
    box.style.height = `${box.scrollHeight}px`;
  }, [question]);

  useEffect(() => {
    if (messages.length) end.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [messages]);

  useEffect(() => {
    // Follow the answer as it grows, unless the user has scrolled up to read.
    if (live && atEnd.current) end.current?.scrollIntoView({ block: "nearest" });
  }, [live]);

  function onScroll() {
    const { scrollHeight, scrollTop, clientHeight } = scroller.current;
    atEnd.current = scrollHeight - scrollTop - clientHeight < 80;
  }

  // `before` is the chat to continue from: all of it, or without a failed turn being retried.
  async function send(text, before = messages) {
    text = text.trim();
    if (!text || busy) return;
    const history = before
      .filter((m) => !m.failed && !m.stopped)
      .slice(-10)
      .map(({ role, content }) => ({ role, content }));
    setMessages([...before, { role: "user", content: text }]);
    setQuestion("");
    setLive({ steps: [], text: "" });
    atEnd.current = true;
    const run = new AbortController();
    running.current = run;
    let written = "";
    function onEvent(event) {
      if (event.type === "progress") {
        setLive((now) => ({ ...now, steps: [...now.steps, event.text] }));
        return;
      }
      if (event.type === "delta") written += event.text;
      if (event.type === "reset") written = "";
      setLive((now) => ({ ...now, text: written }));
    }
    try {
      const body = { question: text, history, conversation_id: chat.id };
      const answer = await apiStream("/ask/stream", body, onEvent, run.signal);
      setMessages((all) => [
        ...all,
        {
          role: "assistant",
          content: answer.text,
          tools: answer.tools_used,
          warnings: answer.warnings,
          learned: answer.learned,
          playbook: answer.playbook,
          suggested: answer.actions,
          prepared: answer.jobs,
          sources: answer.sources,
        },
      ]);
      onAnswer();
      if (answer.learned.length) onMemory();
      if (answer.actions.length) onAction();
      if (answer.jobs.length) jobs.refresh();
    } catch (e) {
      const last = run.signal.aborted
        ? { content: written, stopped: true }
        : { content: e.message, failed: true };
      setMessages((all) => [...all, { role: "assistant", ...last }]);
    } finally {
      setLive(null);
    }
  }

  // Asks the question above this reply once more. A failed or stopped turn was never saved, so it
  // is replaced; a finished one stays, and the question is asked again below it.
  function again(index) {
    const { failed, stopped } = messages[index];
    send(messages[index - 1].content, failed || stopped ? messages.slice(0, index - 1) : messages);
  }

  function edit(index) {
    setQuestion(messages[index].content);
    input.current.focus();
  }

  function rate(index, rating) {
    const tools_used = messages[index].tools || [];
    apiPost("/feedback", { rating, tools_used })
      .then(() => setMessages((all) => all.map((m, i) => (i === index ? { ...m, rating } : m))))
      .catch(() => {}); // the buttons stay available to try again
  }

  function submit(event) {
    event.preventDefault();
    send(question);
  }

  function onKeyDown(event) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      send(question);
    }
  }

  return (
    <main className={`chat${messages.length === 0 ? " empty" : ""}`}>
      <div className="scroll" ref={scroller} onScroll={onScroll}>
        <div className="column">
          {messages.length === 0 && (
            <div className="welcome">
              <span className="hero">
                <BotIcon />
              </span>
              <h2>
                {greeting()}
                {userName && `, ${userName}`}, welcome to TL Agent
              </h2>
              <p>
                Ask about your projects, mail or messages. I look through your connected
                sources and tell you where each answer came from.
              </p>
              <ul className="source-strip" aria-label="Sources">
                {[MAIL[mail], ...SOURCES].map(({ name, label, Logo }) => {
                  const on = connected?.includes(name);
                  return (
                    <li key={name} className={on ? "on" : ""}>
                      <Logo /> {label}
                      {connected && (
                        <span className="state">
                          {on ? <CheckIcon /> : <PlugIcon />}
                          {on ? "Connected" : "Not connected"}
                        </span>
                      )}
                    </li>
                  );
                })}
              </ul>
              {connected?.length === 0 && (
                <p className="notice">Connect a source in the sidebar to start asking.</p>
              )}
              <div className="suggestions">
                {/* Placeholders keep the layout still while connections load. */}
                {!connected &&
                  [0, 1, 2, 3].map((i) => <span key={i} className="placeholder" />)}
                {suggestionsFor(connected || []).map((s) => (
                  <button key={s.text} onClick={() => send(s.text)}>
                    <span className={`tile ${s.mail ? "logo-tile" : s.source}`}>
                      {s.mail ? <MailLogo /> : <s.Icon />}
                    </span>
                    {s.text}
                  </button>
                ))}
              </div>
            </div>
          )}
          {messages.map((m, i) => (
            <Message
              key={i}
              message={m}
              busy={busy}
              photo={userName}
              onEdit={() => edit(i)}
              // Only the latest reply can be asked again without disturbing later ones.
              onAgain={i === messages.length - 1 && i > 0 ? () => again(i) : null}
              onRate={(rating) => rate(i, rating)}
            >
              {m.learned?.map((change) => (
                <Learned key={change.memory.id} change={change} onChange={onMemory} />
              ))}
              {(m.suggested?.length > 0 || m.actions?.length > 0) && (
                <ActionCard
                  items={m.suggested}
                  ids={m.actions}
                  version={actionsVersion}
                  onChange={onAction}
                />
              )}
              {(m.prepared?.length > 0 || m.jobs?.length > 0) && (
                <ChatJobs items={m.prepared} ids={m.jobs} jobs={jobs} />
              )}
              {m.playbook && (
                <div className="chips">
                  <span>Followed your playbook</span> <strong>{m.playbook}</strong>
                </div>
              )}
            </Message>
          ))}
          {busy && !live.text && <Working steps={live.steps} />}
          {busy && live.text && (
            <div className="turn bot">
              <span className="avatar" aria-hidden="true">
                <BotIcon />
              </span>
              <article className="message assistant">
                <Markdown remarkPlugins={[remarkGfm]} components={MARKDOWN}>
                  {live.text}
                </Markdown>
              </article>
            </div>
          )}
          <div ref={end} />
        </div>
      </div>
      <form className="composer" onSubmit={submit}>
        <div className="column">
          <div className={`searchbar${busy ? " busy" : ""}`}>
            <span className="searchbar-icon">
              <SearchIcon />
            </span>
            <textarea
              ref={input}
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={onKeyDown}
              placeholder="Ask about your projects, mail or messages…"
              aria-label="Your question"
              maxLength={4000}
              rows={1}
            />
            {/* Separate keys, so a click on Stop can never submit the form. */}
            {busy ? (
              <button
                key="stop"
                type="button"
                className="send"
                onClick={() => running.current?.abort()}
                aria-label="Stop"
                title="Stop"
              >
                <StopIcon />
              </button>
            ) : (
              <button
                key="send"
                className="send"
                disabled={!question.trim()}
                aria-label="Send"
                title="Send"
              >
                <SendIcon />
              </button>
            )}
          </div>
          <div className="below">
            <p className="hint">
              Answers can be wrong, so check the records. Shift+Enter adds a line.
            </p>
            {messages.length > 0 && (
              <button type="button" className="new-chat" onClick={onNew}>
                <PlusIcon /> New chat
              </button>
            )}
          </div>
        </div>
      </form>
    </main>
  );
}
