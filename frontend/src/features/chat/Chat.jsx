import { useEffect, useLayoutEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import { flushSync } from "react-dom";
import remarkGfm from "remark-gfm";
import { apiGet, apiPost } from "../../shared/api/client.js";
import {
  ChartIcon,
  ChatIcon,
  CheckIcon,
  ClipboardIcon,
  MailIcon,
  MicIcon,
  ReplyIcon,
  SearchIcon,
  SendIcon,
  StopIcon,
  TeamIcon,
} from "../../shared/components/Icons.jsx";
import PageLink from "../../shared/components/PageLink.jsx";
import Robot, { RobotFace } from "../../shared/components/Robot.jsx";
import { desktop } from "../../shared/utils/desktop.js";
import { useSpeech } from "../../shared/utils/useSpeech.js";
import ActionCard from "../actions/ActionCard.jsx";
import ChangeCard from "../changes/ChangeCard.jsx";
import ChatJobs from "../jobs/ChatJobs.jsx";
import Mentioned from "./Mentioned.jsx";
import MentionList, { optionId } from "./MentionList.jsx";
import { fitting, mentionsIn, pieces, typedMention } from "./mentions.js";
import { RobotOffer } from "../desktop/GetRobot.jsx";
import Learned from "../memory/Learned.jsx";
import Message, { MARKDOWN } from "./Message.jsx";
import Queue from "./Queue.jsx";
import { isActive, runsOf, sendLater, startRun, stopRun, useRun } from "./runs.js";
import { useQueue } from "./useQueue.js";
import "./chat.css";

const LONGEST = 4000; // letters in a question

const SUGGESTIONS = [
  { source: "mail", Icon: MailIcon, text: "Summarise my emails from the last 3 days" },
  { source: "mail", look: "amber", Icon: ReplyIcon, text: "Which client mails are waiting for my reply?" },
  { source: "erp", Icon: ClipboardIcon, text: "Which of my tasks are pending or overdue?" },
  { source: "erp", Icon: ChartIcon, text: "What is the status of my projects?" },
  { source: "teams", Icon: ChatIcon, text: "Which Teams messages need a follow-up from me?" },
  { source: "teams", Icon: TeamIcon, text: "What did my team discuss on Teams today?" },
  { source: "mail", Icon: MailIcon, text: "What important emails did I get today?" },
  { source: "erp", Icon: ClipboardIcon, text: "What are my tasks due this week?" },
  { source: "erp", look: "amber", Icon: TeamIcon, text: "Who in my team is on leave this week?" },
  { source: "teams", Icon: ReplyIcon, text: "Who is waiting for my reply on Teams?" },
];

// Four, taking turns between the connected sources.
function suggestionsFor(sources) {
  // Outlook is asked about mail in the same words as Gmail.
  const kinds = new Set(
    sources.filter((s) => s.on).map((s) => (/^(erp|teams)$/.test(s.name) ? s.name : "mail")),
  );
  const groups = [...kinds].map((name) => SUGGESTIONS.filter((s) => s.source === name));
  return SUGGESTIONS.flatMap((_, i) => groups.map((group) => group[i]))
    .filter(Boolean)
    .slice(0, 4);
}

function greeting() {
  const hour = new Date().getHours(); // where the user is
  if (hour < 5 || hour >= 22) return "Working late";
  if (hour < 12) return "Good morning";
  return hour < 17 ? "Good afternoon" : "Good evening";
}

// What the robot says, one after the other as it is clicked.
function sayings(name, on) {
  const live = on?.length ? `${on.length} ${on.length === 1 ? "source" : "sources"} live ✓` : "";
  const hi = name ? `Hi ${name.split(" ")[0]}! 👋` : "Hi! 👋";
  return [hi, "Ready to help! ⚡", live, "What shall we check?"].filter(Boolean);
}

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

// How a run that has ended looks in the chat.
function replyOf({ status, answer, text, problem }) {
  if (status === "stopped") return { role: "assistant", content: text, stopped: true };
  if (status !== "done") {
    const content = status === "interrupted" ? "The app was restarted before this was answered." : problem;
    return { role: "assistant", content, failed: true };
  }
  return {
    role: "assistant",
    content: answer.text,
    tools: answer.tools_used,
    warnings: answer.warnings,
    learned: answer.learned,
    playbook: answer.playbook,
    suggested: answer.actions,
    held: answer.changes,
    prepared: answer.jobs,
    sources: answer.sources,
    trace: answer.trace,
  };
}

// Whether a chat that was read from the server has this question and its answer already.
const holds = (messages, run) =>
  run.status === "done" &&
  messages.some((m, i) => m.role === "user" && m.content === run.question &&
    messages[i + 1]?.content === run.answer.text);

export default function Chat({
  chat,
  onAnswer,
  onMemory,
  actionsVersion,
  onAction,
  jobs,
  busyRef,
  onRobot,
  shown,
  userName,
  sources,
  rules,
  go,
  waiting,
}) {
  const [messages, setMessages] = useState(chat.messages);
  const [question, setQuestion] = useState(chat.draft ?? "");
  const run = useRun(chat.id); // the latest answer here. It is made on the server, page or no page
  const live = isActive(run) ? run : null;
  const busy = live !== null;
  const queue = useQueue(chat.id); // what was written meanwhile
  const [unsent, setUnsent] = useState(""); // why the last message could not be added to it
  const followed = useRef(new Map()); // run -> "asked" once its question is among the messages, or "over"
  const opening = useRef(true);
  // Showing the chat afresh would lose an answer being made or a question being typed.
  busyRef.current = busy || question.trim() !== "";
  const scroller = useRef(null);
  const atEnd = useRef(true);
  const end = useRef(null);
  const input = useRef(null);
  const behind = useRef(null); // the same text behind the box, which colours the names
  const [people, setPeople] = useState([]); // who can be mentioned with @
  const [mention, setMention] = useState(null); // { query, start } while one is being typed
  const [active, setActive] = useState(0);
  const picked = useRef(new Map()); // name -> ID, as chosen from the list
  const offered = mention ? fitting(people, mention.query) : [];
  const names = [...new Set([...picked.current.keys(), ...people.map((p) => p.name)])];
  const coloured = pieces(question, names).some((piece) => piece.mention);
  const typed = useRef(""); // what was in the box before the user began to speak
  const speech = useSpeech((heard) =>
    setQuestion([typed.current, heard].filter(Boolean).join(" ").slice(0, LONGEST)),
  );
  const speaking = speech.state !== "off";
  // The floating robot shows what happens here. In a browser there is none.
  useEffect(() => desktop?.report({ listening: speaking }), [speaking]);

  // Shows what became of each run: one asked here, one from the queue, or one found under way when
  // the chat was opened. Several can have ended while the page was cut off.
  useEffect(() => {
    const all = runsOf(chat.id);
    all.forEach((one, i) => follow(one, opening.current && i < all.length - 1));
    opening.current = false;
  }, [run]); // eslint-disable-line react-hooks/exhaustive-deps

  function follow(run, past) {
    const state = followed.current.get(run.id);
    if (state === "over") return;
    followed.current.set(run.id, isActive(run) ? "asked" : "over");
    const question = state ? [] : [{ role: "user", content: run.question }];
    if (isActive(run)) return setMessages((all) => [...all, ...question]);
    if (!state && (holds(messages, run) || (past && run.status !== "done"))) return;
    setMessages((all) => [...all, ...question, replyOf(run)]);
    if (run.status !== "done") return;
    onAnswer();
    if (run.answer.learned.length) onMemory();
    if (run.answer.actions.length || run.answer.changes.length) onAction();
    if (run.answer.jobs.length) jobs.refresh();
  }

  // Read again on each return to the page: someone may have joined or moved on the team chart.
  useEffect(() => {
    if (shown) apiGet("/requests/people").then(setPeople).catch(() => {}); // then without a list
  }, [shown]);

  // A question that was filled in for the user only has to be sent.
  useEffect(() => {
    if (chat.draft && shown) input.current.focus();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Never listen on a page where the user can't see it.
  const { cancel } = speech;
  useEffect(() => {
    if (!shown) cancel();
  }, [shown, cancel]);

  // The box grows with the text, up to the max-height set in the CSS. It has no size while hidden.
  // It only scrolls once it is full: a rounded height would otherwise show arrows beside one line.
  useLayoutEffect(() => {
    if (!shown) return;
    const box = input.current;
    box.style.height = "auto";
    box.style.height = `${box.scrollHeight}px`;
    box.style.overflowY = box.scrollHeight > box.clientHeight + 2 ? "auto" : "hidden";
    if (speaking) box.scrollTop = box.scrollHeight;
    if (!behind.current) return;
    behind.current.style.width = `${box.clientWidth}px`; // without the bar, so that lines break alike
    behind.current.scrollTop = box.scrollTop;
  }, [question, shown, speaking, coloured]);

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
  // How much of it goes along with the question is decided by the server.
  function send(text, before = messages) {
    text = text.trim();
    if (!text || (busy && !queue.configured)) return;
    speech.cancel();
    setUnsent("");
    // A trick for the robot, not a question. Only where a robot can be seen.
    if (/^(dance|dance for me|do a dance)[.!]*$/i.test(text) && (desktop || !messages.length)) {
      setQuestion("");
      desktop?.report({ mood: "dance" });
      window.dispatchEvent(new Event("robot-dance"));
      return;
    }
    const history = before
      .filter((m) => !m.failed && !m.stopped)
      .map(({ role, content }) => ({ role, content }));
    const mentions = mentionsIn(text, people, picked.current);
    const body = { question: text, history, conversation_id: chat.id, mentions };
    setQuestion("");
    setMention(null);
    if (busy) {
      sendLater(body).catch((e) => {
        setUnsent(e.message);
        setQuestion((now) => now || text);
      });
      return;
    }
    atEnd.current = true;
    const id = startRun(body, (id) => {
      followed.current.delete(id);
      setMessages((all) => all.filter((m) => m.run !== id));
    });
    followed.current.set(id, "asked");
    setMessages([...before, { role: "user", content: text, run: id }]);
  }

  // Asks the question above this reply once more. A failed or stopped turn was never saved, so it
  // is replaced; a finished one stays, and the question is asked again below it.
  function again(index) {
    const { failed, stopped } = messages[index];
    send(messages[index - 1].content, failed || stopped ? messages.slice(0, index - 1) : messages);
  }

  function edit(index) {
    speech.cancel();
    setQuestion(messages[index].content);
    input.current.focus();
  }

  function rate(index, rating) {
    const { tools: tools_used = [], trace = "" } = messages[index];
    apiPost("/feedback", { rating, tools_used, trace })
      .then(() => update(index, { rating, justRated: true }))
      .catch(() => {}); // the buttons stay available to try again
  }

  function update(index, values) {
    setMessages((all) => all.map((m, i) => (i === index ? { ...m, ...values } : m)));
  }

  function speak() {
    if (speaking) return speech.stop();
    typed.current = question.trim();
    speech.start();
  }

  // Ctrl+D speaks and stops, in place of the browser's bookmark, but only while the chat is shown.
  useEffect(() => {
    if (!shown || !speech.supported) return;
    function onShortcut(event) {
      const { ctrlKey, shiftKey, altKey, metaKey, repeat } = event;
      if (event.key.toLowerCase() !== "d" || !ctrlKey || shiftKey || altKey || metaKey) return;
      if (document.querySelector("dialog[open]")) return;
      event.preventDefault();
      if (repeat) return; // the keys are held down
      input.current.focus(); // so that Enter sends what was said
      speak();
    }
    window.addEventListener("keydown", onShortcut);
    return () => window.removeEventListener("keydown", onShortcut);
  });

  // Whoever types takes over, so that nothing heard later overwrites it.
  function type(event) {
    speech.cancel();
    const { value, selectionStart } = event.target;
    setQuestion(value);
    setMention(typedMention(value, selectionStart));
    setActive(0);
  }

  function mentionPerson(person) {
    const before = `${question.slice(0, mention.start)}@${person.name} `;
    const after = question.slice(mention.start + 1 + mention.query.length).trimStart();
    picked.current.set(person.name, person.id);
    // At once, because the cursor can only be placed in the new text.
    flushSync(() => {
      setQuestion((before + after).slice(0, LONGEST));
      setMention(null);
    });
    input.current.focus();
    input.current.setSelectionRange(before.length, before.length);
  }

  // True if the key was meant for the list of people.
  function onMentionKey(event) {
    if (!offered.length || event.nativeEvent.isComposing) return false;
    if (event.key === "ArrowDown") setActive((i) => (i + 1) % offered.length);
    else if (event.key === "ArrowUp") setActive((i) => (i - 1 + offered.length) % offered.length);
    else if (event.key === "Escape") setMention(null);
    else if ((event.key === "Enter" && !event.shiftKey) || event.key === "Tab") {
      if (offered[active].ready) mentionPerson(offered[active]);
    } else return false;
    event.preventDefault();
    return true;
  }

  function submit(event) {
    event.preventDefault();
    send(question);
  }

  function onKeyDown(event) {
    if (onMentionKey(event)) return;
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      send(question);
    }
  }

  const on = sources?.filter((s) => s.on);
  return (
    <main className="chat">
      <div className="scroll" ref={scroller} onScroll={onScroll}>
        <div className="column">
          {messages.length === 0 && (
            <div className="welcome">
              <Robot says={sayings(userName, on)}
                mood={speaking ? "listening" : waiting > 0 ? "waiting" : ""} />
              <h1>
                {greeting()}
                {userName && `, ${userName}`}
              </h1>
              <p>
                Ask once across your ERP, mail and Teams.
              </p>
              {on?.length === 0 && (
                <p className="notice">
                  Nothing is connected yet, so there is nothing to look in.{" "}
                  <PageLink to="connections" go={go}>Connect a source</PageLink>
                </p>
              )}
              <div className="suggestions">
                {/* Placeholders keep the layout still while connections load. */}
                {!on && [0, 1, 2, 3].map((i) => <span key={i} className="placeholder" />)}
                {suggestionsFor(sources || []).map((s) => (
                  <button key={s.text} onClick={() => send(s.text)} disabled={busy}>
                    <span className={`tile ${s.look || s.source}`}><s.Icon /></span>
                    {s.text}
                  </button>
                ))}
              </div>
              {onRobot && <RobotOffer onOpen={onRobot} />}
            </div>
          )}
          {messages.map((m, i) => (
            <Message
              key={i}
              message={m}
              names={names}
              busy={busy}
              name={userName}
              onEdit={() => edit(i)}
              // Only the latest reply can be asked again without disturbing later ones.
              onAgain={i === messages.length - 1 && i > 0 ? () => again(i) : null}
              onRate={(rating) => rate(i, rating)}
              onExample={(example) => update(i, { example })}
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
              {(m.held?.length > 0 || m.changes?.length > 0) && (
                <ChangeCard items={m.held} ids={m.changes} version={actionsVersion} onChange={onAction} />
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
              <span className="speaker" aria-hidden="true"><RobotFace alive /></span>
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
        <Queue chatId={chat.id} queue={queue} people={people} names={names} />
        {(unsent || speech.problem) && (
          <p className="speech-problem" role="alert">{unsent || speech.problem}</p>
        )}
        {offered.length > 0 && (
          <MentionList people={offered} active={active} onPick={mentionPerson} onActive={setActive} />
        )}
        <div className="composer-row">
          <div className={`typing${coloured ? " coloured" : ""}`}>
            {coloured && (
              <div className="behind" ref={behind} aria-hidden="true">
                <Mentioned text={question} names={names} />{"\n"}
              </div>
            )}
            <textarea
              ref={input}
              onScroll={(e) => {
                if (behind.current) behind.current.scrollTop = e.target.scrollTop;
              }}
              value={question}
              onChange={type}
              onKeyDown={onKeyDown}
              onBlur={() => setMention(null)}
              onSelect={(e) => {
                // The cursor may have moved away from the @.
                const { value, selectionStart } = e.target;
                setMention((now) => now && typedMention(value, selectionStart));
              }}
              aria-autocomplete="list"
              aria-expanded={offered.length > 0}
              aria-controls={offered.length ? "mentions" : undefined}
              aria-activedescendant={offered.length ? optionId(offered[active] ?? offered[0]) : undefined}
              placeholder={
                speech.state === "listening"
                  ? "Listening…"
                  : speaking
                    ? "Allow the microphone to speak…"
                    : busy && queue.configured
                      ? "Write what comes next…"
                      : people.length
                        ? "Ask about your work, or type @ to reach someone…"
                        : "Ask about your projects, mail, or messages…"
              }
              aria-label="Your question"
              title="Shift+Enter adds a line"
              maxLength={LONGEST}
              rows={1}
            />
          </div>
          {speech.supported && (
            <button
              type="button"
              className={`icon-button mic${speaking ? " on" : ""}`}
              onClick={speak}
              aria-pressed={speaking}
              aria-label={speaking ? "Stop listening" : "Speak your question"}
              aria-keyshortcuts="Control+D"
              title={speaking ? "Stop listening (Ctrl+D)" : "Speak (Ctrl+D): your browser turns it into text"}
            >
              <MicIcon />
            </button>
          )}
          {/* Separate keys, so a click on Stop can never submit the form. */}
          {busy && (
            <button key="stop" type="button" className="send" onClick={() => stopRun(live.id)}
              aria-label="Stop" title="Stop">
              <StopIcon />
            </button>
          )}
          {(!busy || (queue.configured && question.trim())) && (
            <button key="send" className="primary send" disabled={!question.trim()}
              aria-label={busy ? "Send after this answer" : "Send"}
              title={busy ? "Send after this answer (Enter)" : "Send (Enter)"}>
              <SendIcon />
            </button>
          )}
        </div>
        <div className="composer-foot">
          {on && (
            <span>
              <span className={`dot${on.length ? "" : " off"}`} />
              Sources: {on.map((s) => s.label).join(", ") || "none"}
            </span>
          )}
          <span>• {rules} {rules === 1 ? "Rule" : "Rules"} Active</span>
          <span className="spacer" />
          <span>Answers can be wrong, so check the records</span>
        </div>
      </form>
    </main>
  );
}
