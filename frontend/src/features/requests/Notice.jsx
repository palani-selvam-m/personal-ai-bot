import { useState } from "react";
import { desktop } from "../../shared/utils/desktop.js";
import { apiPost } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
import Initials from "../../shared/components/Initials.jsx";
import { when } from "../jobs/JobCard.jsx";
import { closesSoon } from "./soon.js";

const GOT_IT = "Got it.";

// A message from someone above. One click confirms it, and a reply is possible.
export default function Notice({ item, run }) {
  const [reply, setReply] = useState("");
  const [busy, setBusy] = useState("");
  const first = item.from.split(" ")[0];

  async function send(what, text) {
    setBusy(what);
    await run(async () => {
      await apiPost(`/requests/${item.id}`, { send: true, text });
      desktop?.report({ mood: "sent" });
    }, `${item.from} was told: ${text}`);
    setBusy("");
  }

  return (
    <section className="card question" aria-label={`Message from ${item.from}`}>
      <header>
        <Initials name={item.from} look="soft" />
        <div>
          <p>
            <strong>{item.from}</strong>
            <span className="badge">{[item.from_role, "Message"].filter(Boolean).join(" • ")}</span>
          </p>
          <small className="muted">{item.through ? `Passed on by ${item.through}, who also sees your reply` : "Sent via their assistant"} • Expires {when(item.expires_at)}</small>
        </div>
        {closesSoon(item) && <span className="badge attention">Closes soon</span>}
        <span className="badge attention">Please confirm</span>
      </header>
      <blockquote><p className="steps">{item.question}</p></blockquote>
      <label className="labelled">
        Reply to {first} (optional)
        <textarea rows={2} value={reply} maxLength={4000} disabled={busy !== ""}
          onChange={(e) => setReply(e.target.value)} />
      </label>
      <div className="end">
        <Button className="large" disabled={busy || !reply.trim()} busy={busy === "reply"}
          onClick={() => send("reply", reply.trim())}>
          Send reply
        </Button>
        <Button className="primary large" disabled={busy || reply.trim() !== ""} busy={busy === "got it"}
          onClick={() => send("got it", GOT_IT)}>
          Got it
        </Button>
      </div>
    </section>
  );
}
