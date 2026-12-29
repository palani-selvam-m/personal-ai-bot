import { useState } from "react";
import { apiPost } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
import { HEADINGS, JobDetails, STATUS, when } from "./JobCard.jsx";

const MESSAGE = {
  sending: "Sending",
  sent: "Sent",
  failed: "Not sent",
  unknown: "Please check",
  received: "Reply",
};

// A follow-up that was started: how far it is, what was said, and what came of it.
export default function Followup({ job, onChange, onOpenChat }) {
  const [error, setError] = useState("");
  const running = job.status === "running";

  async function cancel() {
    const what =
      { ask: "No more reminders are sent. ", colleague: "Your question is taken back. " }[job.kind] ??
      "";
    const after = job.kind === "colleague" ? "" : "Nothing already sent is taken back.";
    if (!window.confirm(`Stop this?\n\n${job.title}\n\n${what}${after}`)) return;
    try {
      await apiPost(`/jobs/${job.id}/cancel`, {});
      setError("");
    } catch (e) {
      setError(e.message);
    }
    await onChange();
  }

  async function seen(event) {
    if (!event.currentTarget.open || !job.unseen) return;
    await apiPost("/jobs/seen", { ids: [job.id] }).catch(() => {});
    onChange();
  }

  return (
    <li className="follow">
      <details onToggle={seen}>
        <summary>
          <span>
            {job.unseen && <span className="dot amber" role="img" aria-label="New result" />}{" "}
            <strong>{job.title}</strong>
            <small className="muted">
              {HEADINGS[job.kind]}
              {running && job.progress && ` • ${job.progress}`}
            </small>
          </span>
          <span className={`badge ${job.status}`}>{STATUS[job.status]}</span>
        </summary>
        {job.result && <p className="steps">{job.result.replaceAll("**", "")}</p>}
        <JobDetails job={job} />
        {job.messages.map((m, i) => (
          <div key={i} className="said">
            <strong>{m.person}</strong>{" "}
            <span className={`badge ${m.state}`}>
              {m.state !== "received" && m.step > 0 ? `Reminder: ${MESSAGE[m.state]}` : MESSAGE[m.state]}
            </span>{" "}
            <span className="muted">{when(m.at)}</span>
            {m.state === "received" && <p className="steps">{m.text}</p>}
            {m.note && <p className="result failed">{m.note}</p>}
          </div>
        ))}
      </details>
      {error && <p className="notice error">{error}</p>}
      <div className="end">
        {running && <Button className="link danger" onClick={cancel}>Stop</Button>}
        {job.conversation_id && (running || job.result) && (
          <Button className="link brand" onClick={() => onOpenChat(job.conversation_id)}>
            Open in Chat →
          </Button>
        )}
      </div>
    </li>
  );
}
