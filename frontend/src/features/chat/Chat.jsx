import { useEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { apiStream } from "../../shared/api/client.js";
import ActionCard from "../actions/ActionCard.jsx";
import ChatJobs from "../jobs/ChatJobs.jsx";
import Learned from "../memory/Learned.jsx";

const SUGGESTIONS = [
  "Summarise my emails from the last 3 days",
  "Which client mails are waiting for my reply?",
  "What commitments did we make to clients this week?",
  "Which of my tasks are pending or overdue?",
];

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
  return (
    <div className="working">
      <div role="status">
        {steps.map((step) => (
          <p key={step}>{step}…</p>
        ))}
      </div>
      <div className="typing" aria-hidden="true">
        <span /> <span /> <span /> <small>{seconds}s</small>
      </div>
    </div>
  );
}

export default function Chat({ chat, onAnswer, onMemory, actionsVersion, onAction, jobs, busyRef }) {
  const [messages, setMessages] = useState(chat.messages);
  const [question, setQuestion] = useState("");
  const [live, setLive] = useState(null); // the answer being made: { steps, text }
  const busy = live !== null;
  // Showing the chat afresh would lose an answer being made or a question being typed.
  busyRef.current = busy || question.trim() !== "";
  const running = useRef(null);
  const scroller = useRef(null);
  const atEnd = useRef(true);
  const end = useRef(null);

  useEffect(() => () => running.current?.abort(), []);

  useEffect(() => {
    // Not on first load: on narrow screens that would scroll past the connections.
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

  async function send(text) {
    text = text.trim();
    if (!text || busy) return;
    const history = messages
      .filter((m) => !m.failed && !m.stopped)
      .slice(-10)
      .map(({ role, content }) => ({ role, content }));
    setMessages((all) => [...all, { role: "user", content: text }]);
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
    <main className="chat">
      <div className="scroll" ref={scroller} onScroll={onScroll}>
        <div className="column">
          {messages.length === 0 && (
            <div className="welcome">
              <h2>What do you want to know?</h2>
              <p>Ask about your projects, mail or messages.</p>
              <div className="suggestions">
                {SUGGESTIONS.map((s) => (
                  <button key={s} onClick={() => send(s)}>
                    {s}
                  </button>
                ))}
              </div>
            </div>
          )}
          {messages.map((m, i) => (
            <article key={i} className={`message ${m.role}${m.failed ? " failed" : ""}`}>
              {m.role === "assistant" && !m.failed ? (
                <Markdown remarkPlugins={[remarkGfm]} components={MARKDOWN}>
                  {m.content}
                </Markdown>
              ) : (
                <p>{m.content}</p>
              )}
              {m.stopped && <p className="stopped">You stopped this answer.</p>}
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
              {m.tools?.length > 0 && (
                <div className="chips">
                  <span>Checked</span>
                  {m.tools.map((t) => (
                    <code key={t}>{t}</code>
                  ))}
                </div>
              )}
              {m.warnings?.map((w) => (
                <p key={w} className="notice">
                  {w}
                </p>
              ))}
            </article>
          ))}
          {busy && !live.text && <Working steps={live.steps} />}
          {busy && live.text && (
            <article className="message assistant">
              <Markdown remarkPlugins={[remarkGfm]} components={MARKDOWN}>
                {live.text}
              </Markdown>
            </article>
          )}
          <div ref={end} />
        </div>
      </div>
      <form className="composer" onSubmit={submit}>
        <div className="column">
          <textarea
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder="Ask a question…  (Shift+Enter for a new line)"
            aria-label="Your question"
            maxLength={4000}
            rows={2}
          />
          {busy ? (
            <button key="stop" type="button" onClick={() => running.current?.abort()}>
              Stop
            </button>
          ) : (
            <button key="ask" className="primary" disabled={!question.trim()}>
              Ask
            </button>
          )}
        </div>
      </form>
    </main>
  );
}
