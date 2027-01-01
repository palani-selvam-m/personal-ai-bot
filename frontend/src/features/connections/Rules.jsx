import { useState } from "react";
import { apiPut } from "../../shared/api/client.js";
import { useOnce } from "../../shared/utils/useOnce.js";

const LEVELS = { look: "Only look up", ask: "Always ask me", some: "Ask if important" };
const SHARING = { allow: "Share it", ask: "Ask me first", off: "Don’t share" };
const SHARED = {
  allow: "Your bot answers for you.",
  ask: "You read the answer before it is sent.",
  off: "They are told you don’t share this.",
};
// Outlook has no levels, because the bot can only read it.
const APPS = {
  teams: {
    shared: ["messages_summary", "my chats"],
    look: "It reads your chats, but never sends or changes anything.",
    ask: "You see every message before it is sent.",
    some: "It sends messages right away, and checks before it deletes one or removes someone.",
  },
  erp: {
    shared: ["task_status", "my tasks"],
    look: "It reads your tasks, but never changes anything.",
    ask: "You see every change before it is made.",
    some: "It updates tasks right away, and checks before it approves, submits or cancels.",
  },
  gmail: {
    shared: ["mail_summary", "my mail"],
    look: "It reads your mail, but never sends or changes anything.",
    ask: "You see everything before it is done.",
    some: "It drafts and sorts mail right away, and checks before it sends or deletes.",
  },
  outlook: { shared: ["mail_summary", "my mail"] },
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

// Whether the user is told of new messages in this account.
export function Announce({ app, on, problem, save, refresh }) {
  const about = {
    on: problem || (app === "teams" ? "One-to-one messages and @mentions of you." : "Mail in your main inbox, without newsletters and promotions."),
    off: app === "teams"
      ? "Microsoft has no official way for this. All the checking could get your Teams account limited or blocked."
      : "Your bot looks only when you ask.",
  };
  return (
    <Choice name="Tell me about new messages" about={about} options={{ on: "On", off: "Off" }}
      value={on ? "on" : "off"}
      onChoose={(next) => save(() => apiPut("/arrivals/settings", { channel: app, on: next === "on" }), refresh)} />
  );
}

// What the bot may do with one connected app, and what the people above get from it.
export default function Rules({ app, level, sharing, sameAsGmail, onlyReads, save, reload, refresh }) {
  const { shared: [request, what], ...about } = APPS[app];
  return (
    <>
      {app === "outlook" && (
        <p className="muted">
          Your bot can read this mail, but never send or delete it.
          {sameAsGmail && sharing && " Your leads get the same as you chose for Gmail."}
        </p>
      )}
      {onlyReads && (
        <p className="muted">
          You connected Gmail before your bot could send mail, so it can only read. Disconnect and connect once
          to change that.
        </p>
      )}
      {level && (
        <Choice name="When I ask it to do something" about={about} options={LEVELS} value={level}
          onChoose={(next) => save(() => apiPut("/access", { connector: app, level: next }), reload)} />
      )}
      {sharing && !sameAsGmail && (
        <Choice name={`When my leads ask about ${what}`} about={SHARED} options={SHARING} value={sharing[request]}
          onChoose={(next) => save(() => apiPut("/requests/sharing", { request, choice: next }), refresh)} />
      )}
    </>
  );
}
