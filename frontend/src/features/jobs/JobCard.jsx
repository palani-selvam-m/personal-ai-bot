import { useState } from "react";
import { desktop } from "../../shared/utils/desktop.js";
import { apiPost } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
import GiveUp, { canGiveUp, toSend as giveUpToSend } from "./GiveUp.jsx";
import NoticeCard from "./NoticeCard.jsx";
import Timing, { spokenTiming, startTiming, toSend } from "./Timing.jsx";
import Goal from "../requests/Goal.jsx";
import TimelineLink from "../requests/TimelineLink.jsx";
import "../actions/approval.css";

export const STATUS = {
  running: "Running",
  done: "Done",
  failed: "Failed",
  cancelled: "Cancelled",
  dismissed: "Dismissed",
  expired: "Expired",
};
const DAYS = { mon: "Mon", tue: "Tue", wed: "Wed", thu: "Thu", fri: "Fri", sat: "Sat", sun: "Sun" };
export const HEADINGS = {
  ask: "Ask and wait for replies",
  watch: "Watch and tell me",
  schedule: "Repeat every week",
  poll: "Check regularly",
  colleague: "Ask a colleague",
  chain: "Ask someone's team",
  notice: "Tell people",
};
export const REPORTS = {
  new: "Only when there is something new",
  once: "At the first find, and then it stops",
  always: "Every time",
};
const LOOK_IN = { task_status: "tasks and projects", messages_summary: "Teams chats", mail_summary: "mail" };
const FOOTNOTES = {
  ask: "These messages are sent as you, in Teams.",
  poll: "It only reads, and tells you here. It works while this app is running.",
  colleague: "They see your question here and decide what to answer. The reply comes to this chat.",
};

// Those between the user and the people asked, each once.
export const between = (job) => [...new Set(job.details.people.flatMap((p) => p.through))].join(", ");

// Everyone of a team question, under the person right below the asker.
const teams = (people) =>
  Object.entries(Object.groupBy(people, (p) => p.through[0] ?? p.person));

export const when = (time) =>
  new Date(time).toLocaleString(undefined, {
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });

function Field({ name, children }) {
  return (
    <div className="field">
      <dt>{name}</dt>
      <dd>{children}</dd>
    </div>
  );
}

// `changing` while the user sets other times, which are not checked yet.
function PollDetails({ job, changing }) {
  const d = job.details;
  return (
    <dl>
      <Field name="Request">
        <q><Goal text={d.question} wanted={d.wanted} /></q>
      </Field>
      {!changing && (
        <Field name="Check">
          {spokenTiming(d)}
          {job.upcoming?.length > 1 && (
            <span className="muted">Next: {job.upcoming.map(when).join(" • ")}</span>
          )}
        </Field>
      )}
      {!changing && (d.every > 0 || d.cron.length > 0) && (
        <Field name="Until">{d.until ? when(d.until) : "You stop it"}</Field>
      )}
      <Field name="Tell me">{REPORTS[d.report]}</Field>
    </dl>
  );
}

// Everything that was understood, so that the user sees exactly what will happen. `choosing`: how
// long it waits is shown below, where it can be changed.
export function JobDetails({ job, choosing }) {
  const d = job.details;
  if (job.kind === "ask")
    return (
      <dl>
        <Field name="Message">
          <q>{d.message}</q>
        </Field>
        {d.reminders.map((r) => (
          <Field key={r.at} name="Reminder">
            <q>{r.text}</q>
            <span className="muted">{when(r.at)}, only if there is no reply</span>
          </Field>
        ))}
        {!choosing && <Field name="Give up">{when(d.deadline)}</Field>}
      </dl>
    );
  if (job.kind === "watch")
    return (
      <dl>
        <Field name={d.doctype}>
          <code>{d.record}</code> {d.title}
          {d.person && <span className="muted">{d.person}</span>}
        </Field>
        <Field name={d.only_at_end ? "Is it in" : "Tell me when in"}>
          {d.targets.join(" or ") || "any other state"}
          <span className="muted">{job.status === "waiting" ? "Now" : "At the start"}: {d.from_state}</span>
        </Field>
        {!choosing && <Field name={d.only_at_end ? "Look once" : "Stop"}>{when(d.until)}</Field>}
      </dl>
    );
  if (job.kind === "poll") return <PollDetails job={job} />;
  if (job.kind === "colleague") {
    const lookIn = d.topics.filter((t) => t !== "question").map((t) => LOOK_IN[t] || t);
    return (
      <dl>
        <Field name="To">{d.person}</Field>
        <Field name="Question">
          <q><Goal text={d.question} wanted={d.wanted} /></q>
        </Field>
        {lookIn.length > 0 && <Field name="Look in">Their {lookIn.join(" and ")}</Field>}
        {!choosing && <Field name="Give up">{when(d.deadline)}</Field>}
      </dl>
    );
  }
  if (job.kind === "notice")
    return (
      <dl>
        <Field name="Message">
          <q>{d.message}</q>
        </Field>
        <Field name="To">
          {d.people.map((p) => (
            <div key={p.user_id}>{p.person} <span className="muted">{p.about.join("; ")}</span></div>
          ))}
        </Field>
        {d.others.length > 0 && (
          <Field name="Not told">
            {d.others.map((p, i) => <div key={i}>{p.person} <span className="muted">{p.why_not}</span></div>)}
          </Field>
        )}
        {between(job) && <Field name="Sent">{d.direct ? "Directly" : `Through ${between(job)}`}</Field>}
        {!choosing && <Field name="Give up">{when(d.deadline)}</Field>}
      </dl>
    );
  if (job.kind === "chain")
    return (
      <dl>
        <Field name={d.team ? "Who is asked" : "About"}>
          {d.team && teams(d.people).map(([lead, people]) => (
            <div key={lead}>{lead} <span className="muted">{people.filter((p) => p.person !== lead).map((p) => p.person).join(", ")}</span></div>
          ))}
          {!d.team && d.people.map((p) => (
            <span key={p.user_id}>{p.person} {p.through.length > 0 && <span className="muted">works for {p.through.at(-1)}</span>}</span>
          ))}
        </Field>
        <Field name="Question">
          <q>{d.question}</q>
        </Field>
        {job.status !== "waiting" && !d.team && (
          <Field name="Asked">{d.direct || !between(job) ? "Directly" : `Through ${between(job)}`}</Field>
        )}
        {!choosing && <Field name="Give up">{when(d.deadline)}</Field>}
      </dl>
    );
  return (
    <dl>
      <Field name="Request">
        <q>{d.question}</q>
      </Field>
      <Field name="Every">
        {d.days.map((day) => DAYS[day]).join(", ")} at {d.time}
      </Field>
    </dl>
  );
}

// Work the assistant prepared. Nothing is sent or started until the button is pressed.
export default function JobCard(props) {
  const { kind, status } = props.job;
  return kind === "notice" && status === "waiting" ? <NoticeCard {...props} /> : <Card {...props} />;
}

function Card({ job, onChange, extra }) {
  const [unticked, setUnticked] = useState(() => new Set());
  const [busy, setBusy] = useState(""); // "confirm" or "dismiss" while that is being done
  const [error, setError] = useState("");
  const [timing, setTiming] = useState(null); // what the user changed, or null
  const [giveUp, setGiveUp] = useState(null); // the same for how long it waits
  const waiting = job.status === "waiting";
  const choosing = waiting && canGiveUp(job);
  const end = giveUpToSend(giveUp);
  const poll = job.kind === "poll";
  const people = job.kind === "ask" ? job.details.people : [];
  const chosen = people.filter((p) => !unticked.has(p.chat_id));
  const chain = job.kind === "chain";
  const through = chain ? between(job) : ""; // nobody, if they are only many
  const team = chain && job.details.team;
  const only = chain && job.details.people.length === 1 ? job.details.people[0].person : "";
  const confirmLabel =
    { poll: "Start", chain: team ? job.title : through ? `Ask through ${through}` : `Ask ${chain && job.details.people.length} people`, ask: `Confirm and send to ${chosen.length}`, colleague: `Ask ${job.details.person}` }[
      job.kind
    ] ?? "Confirm";

  function toggle(id) {
    const next = new Set(unticked);
    if (!next.delete(id)) next.add(id);
    setUnticked(next);
  }

  // Asked right after a click, because browsers only allow it then.
  function start(data) {
    if ("Notification" in window && Notification.permission === "default")
      Notification.requestPermission();
    return decide("confirm", data);
  }

  async function decide(path, data) {
    setBusy(data.direct ? "direct" : path);
    setError("");
    try {
      await apiPost(`/jobs/${job.id}/${path}`, data);
      // Watches and repeats send nobody anything.
      if (path === "confirm" && ["ask", "colleague", "chain"].includes(job.kind))
        desktop?.report({ mood: "sent" });
    } catch (e) {
      setError(e.message);
    } finally {
      await onChange();
      setBusy("");
    }
  }

  return (
    <section className="approval job" aria-label={HEADINGS[job.kind]}>
      <header>
        <strong className="caps">{team && waiting ? "Ask the whole team" : chain && waiting ? "Choose who is asked" : HEADINGS[job.kind]}</strong>
        {waiting ? (
          <span className="badge attention">Not started yet</span>
        ) : (
          <span className={`badge ${job.status}`}>{STATUS[job.status]}</span>
        )}
        {extra && <><span className="spacer" />{extra}</>}
      </header>
      {people.length > 0 && (
        <div className="people">
          {people.map((p) => (
            <label key={p.chat_id}>
              {waiting && (
                <input
                  type="checkbox"
                  checked={!unticked.has(p.chat_id)}
                  disabled={busy !== ""}
                  onChange={() => toggle(p.chat_id)}
                />
              )}
              {p.name}
            </label>
          ))}
        </div>
      )}
      {poll ? <PollDetails job={job} changing={timing && waiting} /> : <JobDetails job={job} choosing={choosing} />}
      {choosing && <GiveUp job={job} value={giveUp} onChange={setGiveUp} disabled={busy !== ""} />}
      {poll && waiting && (timing
        ? <Timing value={timing} onChange={setTiming} onCancel={() => setTiming(null)} disabled={busy !== ""} />
        : <button className="link change-timing" onClick={() => setTiming(startTiming(job.details))}>Change timing</button>)}
      <TimelineLink job={job} />
      {error && <p className="notice error">{error}</p>}
      {waiting && (
        <footer>
          <span className="muted">
            {team && "Each is asked for their own part. Their lead’s assistant then writes one report, and whoever has to answer in person gets a card."}
            {chain && !team && (through
              ? `${through} can see the question and the answer. If you ask directly, they only learn that you did.`
              : "These are many people. Each of their assistants looks for an answer.")}
            {/* CALLS_PER_PERSON in the backend's access policy */}
            {chain && ` This takes about ${4 * job.details.people.length} AI calls.`}
            {!chain && (FOOTNOTES[job.kind] ??
              "This sends nothing to anyone. It works while this app is running.")}
          </span>
          <Button disabled={busy} busy={busy === "dismiss"} onClick={() => decide("dismiss", {})}>
            Dismiss
          </Button>
          {chain && !team && job.details.people.every((p) => p.through.length > 0) && (
            <Button disabled={busy || !end} busy={busy === "direct"} onClick={() => start({ direct: true, ...end })}>
              Ask {only || "them"} directly
            </Button>
          )}
          <Button
            className="primary"
            busy={busy === "confirm"}
            disabled={busy || (job.kind === "ask" && !chosen.length) || (timing && !toSend(timing)) || !end}
            onClick={() =>
              start({ ...end, ...(job.kind === "ask" ? { chat_ids: chosen.map((p) => p.chat_id) } : timing ? { timing: toSend(timing) } : {}) })}
          >
            {busy === "confirm" ? "Working…" : confirmLabel}
          </Button>
        </footer>
      )}
    </section>
  );
}
