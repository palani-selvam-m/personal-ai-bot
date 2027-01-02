import { useEffect, useId, useRef, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { ChevronIcon } from "../../shared/components/Icons.jsx";
import Initials from "../../shared/components/Initials.jsx";
import { MARKDOWN } from "../chat/Message.jsx";
import "./timeline.css";
import { countOf, everyoneBelow, replyOf, silent, waitingFor, wayOf } from "./way.js";

const MANY = 8; // from more people on, finding someone needs help
const LONG = 700; // characters

const upper = (text) => text[0].toUpperCase() + text.slice(1);
const nameOf = (one) => (one.mine ? "You" : one.name);

// A formatted text as one readable line, for the list.
function plain(text) {
  const lines = text.split("\n").filter((line) => line.trim());
  return lines.map((line, i) => {
    const words = line.replace(/^\s*(?:[-*+]|#+|>)\s+/, "").replace(/\*\*|`/g, "").trim();
    if (/^\s*(\*\*[^*]+\*\*:?|#+ .*)\s*$/.test(line)) return `${words.replace(/:$/, "")}:`;
    return i < lines.length - 1 && !/[.!?:;,]$/.test(words) ? `${words}.` : words;
  }).join(" ");
}

// With the day as well, once the answer comes on a later one.
function clock(at, began) {
  const time = new Date(at);
  const sameDay = time.toDateString() === new Date(began).toDateString();
  return time.toLocaleString(undefined, {
    ...(!sameDay && { day: "numeric", month: "short" }), hour: "2-digit", minute: "2-digit",
  });
}

function Said({ text }) {
  const [all, setAll] = useState(false);
  const id = useId();
  const long = text.length > LONG;
  return (
    <>
      <div id={id} className={`way-text${long && !all ? " way-cut" : ""}`}>
        <Markdown remarkPlugins={[remarkGfm]} components={MARKDOWN}>{text}</Markdown>
      </div>
      {long && (
        <button type="button" className="link" aria-expanded={all} aria-controls={id} onClick={() => setAll(!all)}>
          {all ? "Show less" : "Show all"}
        </button>
      )}
    </>
  );
}

const Face = ({ one }) => (
  <span className="way-face">
    <Initials name={one.name} look={one.mine ? "brand" : "soft"} src={one.id && `/api/requests/photos/${one.id}`} />
  </span>
);

const By = ({ reply }) =>
  reply ? <span className="way-by">{reply.by === "person" ? "In person" : "Assistant"}</span> : null;

function Counted({ one }) {
  const { asked, replied } = countOf(one);
  return <span className="way-side muted">{replied} of {asked} replied</span>;
}

const stateOf = (one, reply) => reply?.by ?? (one.missed ? "missed" : "waiting");

// Someone in the list: a lead opens with a click, and of anyone else this is the whole reply.
function Row({ one, reply, label, began, onOpen }) {
  const lead = Boolean(onOpen);
  const Line = lead ? "button" : "div";
  return (
    <li data-by={stateOf(one, reply)}>
      <Line className="way-row" {...(lead && { type: "button", onClick: onOpen })}>
        <Face one={one} />
        <span className="way-body">
          <span className="way-name">
            <strong>{nameOf(one)}</strong>
            {label && <small className="muted">{label}</small>}
            <By reply={reply} />
            {lead ? <Counted one={one} />
              : reply && <time className="way-side muted" dateTime={reply.at}>{clock(reply.at, began)}</time>}
          </span>
          {reply && lead && <span className="way-short">{plain(reply.text)}</span>}
          {reply && !lead && <Said text={reply.text} />}
          {!reply && <span className="way-none">{one.missed ? upper(one.missed) : waitingFor(one)}</span>}
        </span>
        {lead && <span className="way-go"><ChevronIcon /></span>}
      </Line>
    </li>
  );
}

function People({ one, began, onOpen }) {
  const [find, setFind] = useState("");
  const [missing, setMissing] = useState(false);
  const everyone = everyoneBelow(one);
  const quiet = everyone.filter(silent);
  const word = find.trim().toLowerCase();
  const only = missing && quiet.length > 0;
  let listed = one.below;
  if (word || only) listed = (only ? quiet : everyone).filter((next) => next.name.toLowerCase().includes(word));
  const own = !word && !only && one.own;
  return (
    <>
      {everyone.length > MANY && (
        <div className="way-find">
          <input type="search" aria-label="Find a person" placeholder="Find a person" value={find}
            onChange={(e) => setFind(e.target.value)} />
          {quiet.length > 0 && (
            <button type="button" aria-pressed={only} onClick={() => setMissing(!missing)}>No answer: {quiet.length}</button>
          )}
        </div>
      )}
      <ul className="way-list">
        {own && <Row one={one} reply={one.own} label="Own part" began={began} />}
        {listed.map((next) => (
          <Row key={next.id} one={next} reply={replyOf(next)} began={began}
            label={next.above !== one && next.above.name !== next.name ? `in ${next.above.mine ? "your" : `${next.above.name}’s`} team` : ""}
            onOpen={next.below.length > 0 ? () => onOpen(next.id) : undefined} />
        ))}
      </ul>
      {!own && !listed.length && <p className="way-none">Nobody found.</p>}
    </>
  );
}

// How a reply came about, one person at a time: their whole reply, and on demand the people right
// below, each of whom opens the same way. So it looks the same for three people and for fifty.
// `start`: the list is open at first.
export default function Timeline({ steps, question = "", notes = {}, start = false }) {
  const [at, setAt] = useState(""); // whom the user opened
  const [open, setOpen] = useState(null);
  const where = useRef(null);
  const moved = useRef(false);

  useEffect(() => {
    if (moved.current) where.current?.focus(); // what was clicked is gone
  }, [at]);

  if (!steps?.length) return null;
  const { root, received } = wayOf(steps);
  const began = steps[0].at;
  // Of several who were asked, each gives their own reply, so the list of them comes first.
  const top = !received && (root.below.length > 1 || root.own) ? root : root.below[0];
  if (!top) return null;
  const one = everyoneBelow(top).find((next) => next.id === at) ?? top;
  const overview = one === root;
  const reply = overview ? undefined : replyOf(one);
  const shown = overview || (open ?? (start || !reply));
  const path = [];
  for (let next = one; next && next !== top; next = next.above) path.unshift(next);
  path.unshift(top);

  function go(id) {
    moved.current = true;
    setAt(id);
    setOpen(id === top.id ? null : true);
  }

  const teams = root.below.filter((next) => next.below.length > 0).length;
  const many = root.below.length + (root.own ? 1 : 0);
  return (
    <div className="way">
      {(one !== top || received) && (
        <nav className="way-path" aria-label="Where you are" ref={where} tabIndex={-1}>
          <span>{received ? `${nameOf(root)} asked` : "You asked"}</span>
          {path.map((next) => (
            <span key={next.id}>
              <ChevronIcon />
              {next === one ? <strong aria-current="page">{next === root ? "All replies" : nameOf(next)}</strong>
                : <button type="button" className="link" onClick={() => go(next.id)}>{next === root ? "All replies" : nameOf(next)}</button>}
            </span>
          ))}
        </nav>
      )}
      {question && <p className="way-question">{question}</p>}
      {notes.asked && <small className="muted">{notes.asked}</small>}
      {overview && <h3>{teams === many ? `Reports from ${many} teams` : `Replies from ${many} people`}</h3>}
      {!overview && (
        <section className="way-card" data-by={stateOf(one, reply)} aria-label={`Reply of ${nameOf(one)}`}>
          <Face one={one} />
          <div className="way-body">
            <p className="way-name">
              <strong>{nameOf(one)}</strong>
              <By reply={reply} />
              {reply && <time className="way-side muted" dateTime={reply.at}>{clock(reply.at, began)}</time>}
            </p>
            {reply && <Said key={one.id} text={reply.text} />}
            {reply?.from && <small className="muted">The reply of {reply.from}, passed on unchanged</small>}
            {!reply && <p className="way-none">{one.missed ? upper(one.missed) : waitingFor(one)}</p>}
            {!reply && !one.missed && one.open.length > 0 && (
              <div className="way-open muted">Still open:<ul>{one.open.map((part) => <li key={part}>{part}</li>)}</ul></div>
            )}
            {one.note && one.note !== one.missed && <small className="muted">{upper(one.note)}</small>}
            {one.mine && notes.mine && <small className="muted">{notes.mine}</small>}
          </div>
        </section>
      )}
      {!overview && one.below.length > 0 && (
        <button type="button" className="way-more" aria-expanded={shown} onClick={() => setOpen(!shown)}>
          <strong>{reply ? "How did this reply come about?" : "Who was asked"}</strong>
          <Counted one={one} />
          <ChevronIcon />
        </button>
      )}
      {shown && one.below.length > 0 && <People key={one.id} one={one} began={began} onOpen={go} />}
    </div>
  );
}
