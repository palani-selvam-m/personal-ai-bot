import { useState } from "react";
import { apiPost } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
import { confirm } from "../../shared/components/Confirm.jsx";
import { JobStory, seen } from "../jobs/Followup.jsx";
import Timeline from "../requests/Timeline.jsx";
import { between, when, HEADINGS } from "../jobs/JobCard.jsx";
import { canGiveUp, ChangeEnd } from "../jobs/GiveUp.jsx";
import { spokenTiming } from "../jobs/Timing.jsx";

const GOT_IT = ["sent", "unknown"]; // they may have read it, so they may reply
const LOST = { ask: "No more reminders are sent. ", colleague: "Your question is taken back. ",
  chain: "Your question is taken back from everyone. ", notice: "Your message is taken back from everyone who has not answered. " };

function soon(time) {
  const at = new Date(time);
  if (at.toDateString() !== new Date().toDateString()) return when(time);
  return at.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
}

// The person's replies are complete only once the job ends, so this says no more than "replied".
function People({ job }) {
  return (
    <ul className="chips" aria-label="Who replied">
      {job.details.people.map((p) => {
        const theirs = job.messages.filter((m) => m.chat_id === p.chat_id);
        const replied = theirs.some((m) => m.state === "received");
        const asked = theirs.some((m) => m.step === 0 && GOT_IT.includes(m.state));
        const failed = theirs.some((m) => m.step === 0 && m.state === "failed");
        const state = replied ? "replied" : asked ? "no reply yet" : failed ? "not sent" : "being asked";
        return (
          <li key={p.chat_id} className={`badge ${replied ? "done" : failed ? "failed" : ""}`}>
            {p.name}: {state}
          </li>
        );
      })}
    </ul>
  );
}

function What({ job }) {
  const d = job.details;
  if (job.kind === "watch")
    return (
      <>
        <h3>{d.title || d.record}</h3>
        <p>
          {d.only_at_end ? "Will it be in" : "Waiting for"}{" "}
          <strong>{d.targets.join(" or ") || "any other state"}</strong>
          {d.only_at_end && "?"}
        </p>
        <p className="muted">
          <code>{d.record}</code>
          {d.person && ` • ${d.person}`} • {job.progress || `Was in ${d.from_state} at the start`}
        </p>
      </>
    );
  if (job.kind === "colleague")
    return (
      <>
        <h3>Waiting for {d.person} to answer</h3>
        <p className="quoted">“{d.question}”</p>
      </>
    );
  if (job.kind === "notice")
    return (
      <>
        <h3>{job.progress || "Being sent"}</h3>
        <p className="quoted">“{d.message}”</p>
        <p className="muted">To {d.people.map((p) => p.person).join(", ")}</p>
      </>
    );
  if (job.kind === "chain")
    return (
      <>
        <h3>{job.progress || "Being asked"}</h3>
        <p className="quoted">“{d.question}”</p>
        <p className="muted">
          {d.team
            ? `Asked: ${d.people.map((p) => p.person).join(", ")}`
            : <>About {d.people.map((p) => p.person).join(", ")} • {d.direct ? "asked directly" : `through ${between(job)}`}</>}
        </p>
      </>
    );
  if (job.kind === "ask")
    return (
      <>
        <h3>{job.title}</h3>
        <p className="quoted">“{d.message}”</p>
        <People job={job} />
        {job.progress && <p className="muted">{job.progress}</p>}
      </>
    );
  return (
    <>
      <h3>{job.title}</h3>
      <p className="quoted">“{d.question}”</p>
      {job.progress && <p className="muted">{job.progress}</p>}
    </>
  );
}

const forPeople = (job) => ["colleague", "chain", "notice"].includes(job.kind);

function times(job) {
  const d = job.details;
  const next = job.next_at && (new Date(job.next_at) <= new Date() ? "in a moment" : soon(job.next_at));
  if (job.kind === "schedule") return [next && `Next run: ${next}`];
  if (job.kind === "poll")
    return [
      spokenTiming(d),
      job.looked_at && `Checked: ${soon(job.looked_at)}`,
      next && `Next check: ${next}`,
      (d.every > 0 || d.cron.length > 0) && d.until && `Ends: ${when(d.until)}`,
    ];
  if (d.only_at_end) return [`Looks once: ${soon(d.until)}`];
  return [
    forPeople(job)
      ? job.decided_at && `${job.kind === "notice" ? "Sent" : "Asked"}: ${soon(job.decided_at)}`
      : job.checked_at && `Checked: ${soon(job.checked_at)}`,
    !forPeople(job) && next && `Next check: ${next}`,
    `Gives up: ${when(d.until ?? d.deadline)}`,
  ];
}

// Something that goes on by itself. Everything that matters is readable without opening it.
export default function RunningCard({ job, onChange, onOpenChat }) {
  const [error, setError] = useState("");
  const [changing, setChanging] = useState(false);

  async function run(action) {
    try {
      await action();
      setError("");
    } catch (e) {
      setError(e.message);
    }
    await onChange();
  }

  const saveEnd = (end) => run(async () => {
    await apiPost(`/jobs/${job.id}/end`, end);
    setChanging(false);
  });

  async function stop() {
    const after = forPeople(job) || job.kind === "poll" ? "" : "Nothing already sent is taken back.";
    const text = `${job.title}\n\n${LOST[job.kind] ?? ""}${after}`.trim();
    if (!(await confirm({ title: "Stop this?", text, action: "Stop", danger: true }))) return;
    await run(() => apiPost(`/jobs/${job.id}/cancel`, {}));
  }

  return (
    <section className="card running-card" aria-label={job.title}>
      <header>
        <span className="caps">{HEADINGS[job.kind]}</span>
        <span className="badge running"><span className="dot running" /> Running</span>
      </header>
      <What job={job} />
      <Timeline steps={job.steps} asker />
      {job.result && (
        <div className="latest">
          <strong>{["chain", "notice"].includes(job.kind) ? "Known so far" : "Last result"} {job.unseen && <span className="badge attention">New</span>}</strong>
          <p className="steps">{job.result.replaceAll("**", "")}</p>
        </div>
      )}
      <p className="times">
        {times(job).filter(Boolean).map((text) => <span key={text}>{text}</span>)}
        {canGiveUp(job) && !changing && (
          <button className="link" onClick={() => setChanging(true)}>Change</button>
        )}
      </p>
      {changing && <ChangeEnd job={job} save={saveEnd} onClose={() => setChanging(false)} />}
      <details>
        <summary className="link">Details</summary>
        <div className="follow"><JobStory job={job} /></div>
      </details>
      {error && <p className="notice error" role="alert">{error}</p>}
      <div className="end">
        {job.unseen && <Button onClick={() => run(() => seen(job))}>Mark as read</Button>}
        {job.temporal && (
          <a className="button" href={job.temporal} target="_blank" rel="noreferrer"
            title="The timer behind it, on Temporal's own page. Only for looking.">
            View in Temporal ↗
          </a>
        )}
        <Button className="danger" onClick={stop}>Stop</Button>
        {job.conversation_id && (
          <Button onClick={() => onOpenChat(job.conversation_id)}>Open in Chat →</Button>
        )}
      </div>
    </section>
  );
}
