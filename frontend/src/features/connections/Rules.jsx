import { useState } from "react";
import { apiPut } from "../../shared/api/client.js";
import { useOnce } from "../../shared/utils/useOnce.js";

const LEVELS = { look: "View only", ask: "Always ask", some: "Ask for important actions" };
const SHARING = { allow: "Share automatically", ask: "Ask me first", off: "Don’t share" };
const SHARED = {
  allow: "People above you on the team chart get an answer right away.",
  ask: "People above you on the team chart get an answer only after you approve it.",
  off: "People above you on the team chart are told that you don’t share this.",
};
// Outlook has no levels, because the bot can only read it.
const APPS = {
  teams: {
    shared: ["messages_summary", "chats"],
    look: "It reads your chats, but never sends or changes anything.",
    ask: "You see every message before it is sent.",
    some: "It sends messages right away, and checks before it deletes one or removes someone.",
  },
  erp: {
    shared: ["task_status", "tasks"],
    look: "It reads your tasks, but never changes anything.",
    ask: "You see every change before it is made.",
    some: "It updates tasks right away, and checks before it approves, submits or cancels.",
  },
  gmail: {
    shared: ["mail_summary", "email"],
    look: "It reads your email, but never sends or changes anything.",
    ask: "You see everything before it is done.",
    some: "It drafts and sorts email right away, and checks before it sends or deletes.",
  },
  outlook: { shared: ["mail_summary", "email"] },
};

function Choice({ name, about, options, value, onChoose }) {
  const [picked, setPicked] = useState("");
  const [choose, saving] = useOnce(async (next) => {
    setPicked(next);
    await onChoose(next);
    setPicked("");
  });
  const now = picked || value;
  return (
    <div className="rule-row">
      <div><strong>{name}</strong><small aria-live="polite">{about[now]}</small></div>
      <div className="rule-options" role="group" aria-label={name}>
        {saving && <span className="spinner" role="status" aria-label="Saving" />}
        {Object.entries(options).map(([key, text]) => (
          <button key={key} type="button" aria-pressed={now === key} disabled={saving}
            onClick={() => now !== key && choose(key)}>
            {text}
          </button>
        ))}
      </div>
    </div>
  );
}

// What the bot may do with one connected app, and what the people above get from it.
export default function Rules({ app, level, sharing, sameAsGmail, onlyReads, save, reload, refresh }) {
  const { shared: [request, what], ...about } = APPS[app];
  return (
    <>
      {app === "outlook" && (
        <p className="muted">
          Autobot can read this email, but never send or delete it.
          {sameAsGmail && sharing && " Sharing follows your choice for Gmail."}
        </p>
      )}
      {onlyReads && (
        <p className="muted">
          You connected Gmail before Autobot could send email, so it can only read. Disconnect and connect once
          to change that.
        </p>
      )}
      {level && (
        <Choice name="Permissions" about={about} options={LEVELS} value={level}
          onChoose={(next) => save(() => apiPut("/access", { connector: app, level: next }), reload)} />
      )}
      {sharing && !sameAsGmail && (
        <Choice name={`Sharing your ${what}`} about={SHARED} options={SHARING} value={sharing[request]}
          onChoose={(next) => save(() => apiPut("/requests/sharing", { request, choice: next }), refresh)} />
      )}
    </>
  );
}
