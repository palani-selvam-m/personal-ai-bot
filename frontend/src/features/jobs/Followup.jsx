import { useState } from "react";
import { apiPost } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
import TimelineLink from "../requests/TimelineLink.jsx";
import { HEADINGS, JobDetails, STATUS, when } from "./JobCard.jsx";

const MESSAGE = {
  sending: "Sending",
  sent: "Sent",
  failed: "Not sent",
  unknown: "Please check",
  received: "Reply",
};

export const seen = (job) => apiPost("/jobs/seen", { ids: [job.id] });

// What was asked for, and everything sent and received for it.
export function JobStory({ job }) {
  return (
    <>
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
    </>
  );
}

// A follow-up that is over. A new result is shown in full, without opening anything.
export default function Followup({ job, onChange, onOpenChat }) {
  const [error, setError] = useState("");
  const result = job.result && <p className="steps">{job.result.replaceAll("**", "")}</p>;

  async function markRead() {
    try {
      await seen(job);
      setError("");
    } catch (e) {
      setError(e.message);
    }
    await onChange();
  }

  return (
    <li className="follow">
      <details>
        <summary>
          <span>
            <strong>{job.title}</strong>
            <small className="muted">
              {HEADINGS[job.kind]}
              {job.finished_at && ` • ${when(job.finished_at)}`}
            </small>
          </span>
          <span className={`badge ${job.status}`}>{STATUS[job.status]}</span>
        </summary>
        {!job.unseen && result}
        <JobStory job={job} />
      </details>
      {job.unseen && result}
      {error && <p className="notice error">{error}</p>}
      <div className="end">
        <TimelineLink job={job} />
        {job.unseen && <Button className="link" onClick={markRead}>Mark as read</Button>}
        {job.conversation_id && job.result && (
          <Button className="link brand" onClick={() => onOpenChat(job.conversation_id)}>
            Open in Chat →
          </Button>
        )}
      </div>
    </li>
  );
}
