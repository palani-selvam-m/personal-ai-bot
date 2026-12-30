import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { MARKDOWN } from "../chat/Message.jsx";
import { NAMES } from "./names.js";
import "./timeline.css";

const FOUND = { all: "and found the answer", part: "and found a part of it", none: "and found no answer",
  unsure: "and was not certain of the answer" };
const BAD = ["declined", "expired", "failed", "withdrawn"];

const listed = (names) => new Intl.ListFormat("en", { type: "conjunction" }).format(names);
const bot = (name, mine) => (mine ? "your assistant" : `${name}'s assistant`);
const upper = (text) => text[0].toUpperCase() + text.slice(1);

// With the day as well, once the answer comes on a later one.
function clock(at, began) {
  const time = new Date(at);
  const sameDay = time.toDateString() === new Date(began).toDateString();
  return time.toLocaleString(undefined, {
    ...(!sameDay && { day: "numeric", month: "short" }), hour: "2-digit", minute: "2-digit", second: "2-digit",
  });
}

// One step in words. `asker`: this is the page of whoever asked, so the way ends with "you".
function sentence(s, asker) {
  const who = upper(bot(s.name, s.mine));
  const person = s.mine ? "You" : s.name;
  // A lead's own part of a team question: it goes to nobody but into the report.
  if (s.to && s.to === s.name && ["returned", "sent"].includes(s.kind))
    return s.kind === "sent" ? `${person} checked ${s.mine ? "your" : "their"} own part of the report and sent it` : `${who} has ${s.mine ? "your" : "their"} own part of the report`;
  const to = s.to_me && asker ? "you" : bot(s.to, s.to_me);
  switch (s.kind) {
    case "received": return `${who} received the question from ${to}`;
    case "looked":
      return s.places.length
        ? `${who} looked in ${listed(s.places.map((p) => NAMES[p] || p))} ${FOUND[s.found] ?? ""}`
        : `${who} had nothing it could look in by itself`;
    case "passed": return s.mine && asker ? `Your assistant asked ${to}` : `${who} passed it on to ${to}`;
    case "put": return `${who} asked ${s.mine ? "you" : s.name} to answer`;
    case "sent": return `${person} checked the answer and sent it to ${to}`;
    case "returned": return `${who} sent its answer to ${to}`;
    case "forwarded": return `${who} sent what came back on to ${to}, unchanged`;
    case "summed": return `${who} wrote one summary and sent it to ${to}`;
    case "declined": return `${person} declined to answer`;
    case "expired": return `${person} did not answer in time`;
    case "withdrawn": return "The question was taken back";
    case "held": return "Nothing was shared yet. They can still put the question to you.";
    default: return `${who} gave no answer`;
  }
}

function Said({ step, open }) {
  if (!step.text) return null;
  if (["passed", "put"].includes(step.kind))
    return (
      <div className="muted">
        Still open:
        <ul>{step.text.split("\n").map((part) => <li key={part}>{part.replace(/^- /, "")}</li>)}</ul>
      </div>
    );
  const text = (
    <div className="message assistant">
      <Markdown remarkPlugins={[remarkGfm]} components={MARKDOWN}>{step.text}</Markdown>
    </div>
  );
  if (open) return text;
  return <details><summary className="link">{step.kind === "summed" ? "Show the summary" : "Show the answer"}</summary>{text}</details>;
}

// The way of a question between the assistants, the same for everyone it passed. Each person
// sees it from their own place: what reached them, what went on, and what came back.
export default function Timeline({ steps, asker = false, open = false, notes = {} }) {
  if (!steps?.length) return null;
  return (
    <ol className="timeline" aria-label="How the question went">
      {steps.map((s, i) => (
        <li key={i} style={s.depth ? { "--depth": Math.min(s.depth, 4) } : undefined} className={`${s.mine ? "mine" : ""} ${BAD.includes(s.kind) ? "bad" : ""}`}>
          <p>
            <span>{sentence(s, asker)}</span>
            <time className="muted" dateTime={s.at}>
              {clock(s.at, steps[0].at)}
            </time>
          </p>
          {s.mine && notes[s.kind] && <small className="muted">{notes[s.kind]}</small>}
          {s.note && <small className="muted">{upper(s.note)}</small>}
          {s.text !== steps[i - 1 - (steps[i - 1]?.kind === "looked")]?.text && <Said step={s} open={open} />}
        </li>
      ))}
    </ol>
  );
}
