import { useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  AlertIcon,
  CheckIcon,
  ChevronIcon,
  CopyIcon,
  EditIcon,
  ErpLogo,
  GmailLogo,
  OutlookLogo,
  RecordsIcon,
  ReplyIcon,
  RetryIcon,
  TeamsLogo,
  ThumbDownIcon,
  ThumbUpIcon,
} from "../../shared/components/Icons.jsx";
import { RobotFace } from "../../shared/components/Robot.jsx";
import Initials from "../../shared/components/Initials.jsx";
import TimelineLink from "../requests/TimelineLink.jsx";
import Mentioned from "./Mentioned.jsx";
import Rated from "./Rated.jsx";

const LOGOS = { gmail: GmailLogo, outlook: OutlookLogo, erp: ErpLogo, teams: TeamsLogo, autobot: RobotFace };

const SOURCES = { gmail: "Gmail", outlook: "Outlook", erp: "ERP", teams: "Teams", autobot: "Autobot" };

// Where the assistant looked. How it did so (its tools) is of no use to people.
const sourcesOf = (tools) =>
  [...new Set(tools.map((name) => /^(gmail|outlook|teams|autobot)_/.exec(name)?.[1] || "erp"))];

function SourceChip({ source }) {
  const Logo = LOGOS[source];
  return <span className="chip"><Logo /> {SOURCES[source]}</span>;
}

// Answers are built from other people's text, so never load remote images from
// them: an image address could carry data out.
export const MARKDOWN = {
  img: ({ alt }) => <span>[image: {alt}]</span>,
  a: ({ href, children }) => (
    <a href={href} target="_blank" rel="noreferrer" title={href}>
      {children}
    </a>
  ),
};

function Action({ label, onClick, disabled, pressed, children }) {
  return (
    <button
      type="button"
      className="tool-btn"
      onClick={onClick}
      disabled={disabled}
      aria-pressed={pressed}
      aria-label={label}
      title={label}
    >
      {children}
    </button>
  );
}

// The list is built by the backend from the records the tools returned.
function Sources({ sources }) {
  if (!sources.length) return null;
  return (
    <details className="sources">
      <summary>
        <RecordsIcon /> Records fetched ({sources.length}) <ChevronIcon />
      </summary>
      <ul>
        {sources.map((s, i) => {
          const Logo = LOGOS[s.kind];
          const link = /^https?:\/\//.test(s.url);
          return (
            <li key={i}>
              {Logo && <Logo />}
              <span>
                {link ? (
                  <a href={s.url} target="_blank" rel="noreferrer">
                    {s.title}
                  </a>
                ) : (
                  s.title
                )}
                {s.detail && <small>{s.detail}</small>}
              </span>
            </li>
          );
        })}
      </ul>
    </details>
  );
}

// Word for word what other people's assistants were asked, so that the user can check it.
function Asked({ questions }) {
  return questions.map((q, i) => (
    <p key={i} className="asked">
      <ReplyIcon />
      <span>
        <strong>{q.title}:</strong> {q.detail}
      </span>
    </p>
  ));
}

// `children` are the cards that belong to this answer: what was learned, suggested or prepared.
export default function Message({ message: m, names = [], busy, onEdit, onAgain, onRate, onExample, name, children }) {
  const [copied, setCopied] = useState(false);

  function copy() {
    navigator.clipboard.writeText(m.content).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    });
  }

  if (m.role === "user") {
    return (
      <div className="turn user">
        <div className="bubble">
          <article className="message user">
            <p><Mentioned text={m.content} names={names} /></p>
          </article>
          <Initials name={name || "You"} look="brand" photo={Boolean(name)} />
        </div>
        <div className="msg-tools">
          <Action label="Edit and ask again" onClick={onEdit} disabled={busy}>
            <EditIcon />
          </Action>
        </div>
      </div>
    );
  }

  const asked = (m.sources || []).filter((s) => s.kind === "colleague");
  const way = (m.sources || []).find((s) => s.kind === "timeline");
  const records = (m.sources || []).filter((s) => !["colleague", "timeline"].includes(s.kind));
  const unfinished = m.failed || m.stopped; // never saved, so it can be replaced
  return (
    <div className="turn bot">
      <span className="speaker" aria-hidden="true">
        {m.failed ? <AlertIcon /> : <RobotFace />}
      </span>
      <article className={`message assistant${m.failed ? " failed" : ""}`}>
        {m.failed ? (
          <p>{m.content}</p>
        ) : (
          <Markdown remarkPlugins={[remarkGfm]} components={MARKDOWN}>
            {m.content}
          </Markdown>
        )}
        {m.stopped && <p className="stopped">You stopped this answer.</p>}
        {way && <TimelineLink id={way.detail} />}
        {children}
        <Asked questions={asked} />
        <Sources sources={records} />
        {m.tools?.length > 0 && (
          <div className="chips">
            <span>Used</span>
            {sourcesOf(m.tools).map((source) => <SourceChip key={source} source={source} />)}
          </div>
        )}
        {m.warnings?.map((w) => (
          <p key={w} className="notice with-icon">
            <AlertIcon />
            {w}
          </p>
        ))}
      </article>
      <div className="msg-tools">
        {unfinished ? (
          onAgain && (
            <button type="button" className="retry" onClick={onAgain} disabled={busy}>
              <RetryIcon /> Retry
            </button>
          )
        ) : (
          <>
            <Action label={copied ? "Copied" : "Copy answer"} onClick={copy}>
              {copied ? <CheckIcon /> : <CopyIcon />}
            </Action>
            {onAgain && (
              <Action label="Ask again" onClick={onAgain} disabled={busy}>
                <RetryIcon />
              </Action>
            )}
            <Action
              label="Good answer"
              pressed={m.rating === "up"}
              disabled={Boolean(m.rating)}
              onClick={() => onRate("up")}
            >
              <ThumbUpIcon />
            </Action>
            <Action
              label="Bad answer"
              pressed={m.rating === "down"}
              disabled={Boolean(m.rating)}
              onClick={() => onRate("down")}
            >
              <ThumbDownIcon />
            </Action>
          </>
        )}
      </div>
      {/* Asked right after the click. In a chat opened later only what was agreed to is shown. */}
      {m.trace && m.rating && (m.example || m.justRated) && (
        <Rated rating={m.rating} trace={m.trace} example={m.example} onExample={onExample} />
      )}
    </div>
  );
}
