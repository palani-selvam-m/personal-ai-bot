import { useEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { apiPost } from "../../shared/api/client.js";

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

export default function Chat() {
  const [messages, setMessages] = useState([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef(null);

  useEffect(() => {
    // Not on first load: on narrow screens that would scroll past the connections.
    if (messages.length) end.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [messages, busy]);

  async function send(text) {
    text = text.trim();
    if (!text || busy) return;
    const history = messages
      .filter((m) => !m.failed)
      .slice(-10)
      .map(({ role, content }) => ({ role, content }));
    setMessages((all) => [...all, { role: "user", content: text }]);
    setQuestion("");
    setBusy(true);
    try {
      const answer = await apiPost("/ask", { question: text, history });
      setMessages((all) => [
        ...all,
        {
          role: "assistant",
          content: answer.text,
          tools: answer.tools_used,
          warnings: answer.warnings,
        },
      ]);
    } catch (e) {
      setMessages((all) => [...all, { role: "assistant", content: e.message, failed: true }]);
    } finally {
      setBusy(false);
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
      <div className="scroll">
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
          {busy && (
            <div className="typing" role="status" aria-label="Looking through your sources">
              <span /> <span /> <span />
            </div>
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
          <button className="primary" disabled={busy || !question.trim()}>
            Ask
          </button>
        </div>
      </form>
    </main>
  );
}
