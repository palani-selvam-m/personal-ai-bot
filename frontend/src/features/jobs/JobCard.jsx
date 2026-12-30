import { useState } from "react";
import { apiPost } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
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
  colleague: "Ask a colleague",
};
const LOOK_IN = { task_status: "tasks and projects", messages_summary: "Teams chats", mail_summary: "mail" };
const FOOTNOTES = {
  ask: "These messages are sent as you, in Teams.",
  colleague: "They see your question here and decide what to answer. The reply comes to this chat.",
};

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

// Everything that was understood, so that the user sees exactly what will happen.
export function JobDetails({ job }) {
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
        <Field name="Give up">{when(d.deadline)}</Field>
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
        <Field name={d.only_at_end ? "Look once" : "Stop"}>{when(d.until)}</Field>
      </dl>
    );
  if (job.kind === "colleague")
    return (
      <dl>
        <Field name="To">{d.person}</Field>
        <Field name="Question">
          <q>{d.question}</q>
        </Field>
        <Field name="Look in">Their {d.topics.map((t) => LOOK_IN[t] || t).join(" and ")}</Field>
        <Field name="Give up">{when(d.deadline)}</Field>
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
export default function JobCard({ job, onChange, extra }) {
  const [unticked, setUnticked] = useState(() => new Set());
  const [busy, setBusy] = useState(""); // "confirm" or "dismiss" while that is being done
  const [error, setError] = useState("");
  const waiting = job.status === "waiting";
  const people = job.kind === "ask" ? job.details.people : [];
  const chosen = people.filter((p) => !unticked.has(p.chat_id));
  const confirmLabel =
    { ask: `Confirm and send to ${chosen.length}`, colleague: `Ask ${job.details.person}` }[
      job.kind
    ] ?? "Confirm";

  function toggle(id) {
    const next = new Set(unticked);
    if (!next.delete(id)) next.add(id);
    setUnticked(next);
  }

  async function decide(path, data) {
    setBusy(path);
    setError("");
    try {
      await apiPost(`/jobs/${job.id}/${path}`, data);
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
        <strong className="caps">{HEADINGS[job.kind]}</strong>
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
      <JobDetails job={job} />
      {error && <p className="notice error">{error}</p>}
      {waiting && (
        <footer>
          <span className="muted">
            {FOOTNOTES[job.kind] ??
              "This sends nothing to anyone. It works while this app is running."}
          </span>
          <Button disabled={busy} busy={busy === "dismiss"} onClick={() => decide("dismiss", {})}>
            Dismiss
          </Button>
          <Button
            className="primary"
            busy={busy === "confirm"}
            disabled={busy || (job.kind === "ask" && !chosen.length)}
            onClick={() => {
              // Asked here, because browsers only allow it right after a click.
              if ("Notification" in window && Notification.permission === "default")
                Notification.requestPermission();
              return decide(
                "confirm",
                job.kind === "ask" ? { chat_ids: chosen.map((p) => p.chat_id) } : {},
              );
            }}
          >
            {busy === "confirm" ? "Working…" : confirmLabel}
          </Button>
        </footer>
      )}
    </section>
  );
}
