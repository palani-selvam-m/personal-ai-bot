import { useState } from "react";
import { apiPost } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
import { confirm } from "../../shared/components/Confirm.jsx";
import Loader from "../../shared/components/Loader.jsx";
import TaskCard, { Extra, Facts, Quote } from "../../shared/components/TaskCard.jsx";
import { desktop } from "../../shared/utils/desktop.js";
import { useKept } from "../../shared/utils/useKept.js";
import { useOnce } from "../../shared/utils/useOnce.js";
import { when } from "../../shared/utils/when.js";
import Goal, { answeredBy } from "./Goal.jsx";
import { NAMES } from "./names.js";
import "./talk.css";

const LONGEST = 4000;

export const fromLine = (item, seen) => [
  item.from_role,
  item.through && `Through ${item.through}, who also sees your ${seen}`,
  `${item.notice ? "Until" : "Reply by"} ${when(item.expires_at)}`,
].filter(Boolean).join(". ");

// What the user and their assistant say about the question. The person asking never sees it.
function Talk({ item, drafting, busy, send }) {
  const [text, setText] = useState("");
  const [submit, sending] = useOnce(async () => {
    if (await send(text)) setText("");
  });
  return (
    <div className="task-talk" role="group" aria-label="Refine with Autobot">
      <div><small>Say what to change. Only you can see this.</small></div>
      {(item.talk ?? []).map((line, i) => (
        <p key={i} className={`said ${line.by}`}>
          <span className="sr-only">{line.by === "owner" ? "You: " : "Autobot: "}</span>
          {line.text}
        </p>
      ))}
      {!drafting && item.left > 0 && (
        <form onSubmit={submit}>
          <input value={text} maxLength={LONGEST} disabled={busy || sending} onChange={(e) => setText(e.target.value)}
            placeholder="For example: make it shorter" aria-label="Message to Autobot" />
          <Button busy={sending} disabled={busy || !text.trim()}>Send</Button>
        </form>
      )}
      {!drafting && item.left === 0 && <small>That was the last message for this question. Finish the answer yourself.</small>}
    </div>
  );
}

// One question from a colleague. The answer can be changed, and nobody gets it before Send.
// `run` does something and says it on the page; it returns what went wrong, if anything did.
export default function Question({ item, run }) {
  const [edited, setEdited] = useKept(`answer ${item.id}`, null); // null: the draft as it was written
  const [busy, setBusy] = useState(""); // "send", "decline" or "draft" while that is being done
  const [error, setError] = useState("");
  const text = edited ?? item.draft;
  const drafting = item.status === "drafting";
  const first = item.from.split(" ")[0];
  const sources = item.topics.filter((t) => t !== "question");
  const helpers = answeredBy(item.wanted);

  async function work(what, action, line) {
    setBusy(what);
    const problem = await run(action, line);
    setError(problem);
    setBusy("");
    return !problem;
  }

  const decide = (send) => work(
    send ? "send" : "decline",
    async () => {
      await apiPost(`/requests/${item.id}`, { send, text: send ? text : "" });
      if (send) desktop?.report({ mood: "sent" });
    },
    { text: send ? `Your answer was sent to ${item.from}` : `Question declined. ${item.from} has been notified`, good: send },
  );

  // Nothing is sent: the assistant only looks once more.
  async function redraft() {
    const title = "Replace your answer?";
    if (edited?.trim() && !(await confirm({ title, text: "Your edits will be lost.", action: "Replace" }))) return;
    if (await work("draft", () => apiPost(`/requests/${item.id}/draft`))) setEdited(null);
  }

  // The answer goes along as it stands here, so that what was typed into it is not lost.
  async function tell(message) {
    const taken = await work("talk", () => apiPost(`/requests/${item.id}/talk`, { text: message, draft: text }));
    if (taken) setEdited(null);
    return taken;
  }

  return (
    <TaskCard name={item.from} title={`Question from ${item.from}`} from={fromLine(item, "answer")} error={error}
      moreLabel="Refine with Autobot" moreOpen={item.talk?.length > 0}
      note={`Only this text is shared with ${first}${item.through ? ` and ${item.through}` : ""}.`}
      more={
        <>
          <Talk item={item} drafting={drafting} busy={busy !== ""} send={tell} />
          {!drafting && (
            <Extra info="Autobot searches again and writes a new answer.">
              <Button disabled={busy !== ""} busy={busy === "draft"} onClick={redraft}>Generate new answer</Button>
            </Extra>
          )}
        </>
      }
      buttons={
        <>
          <Button className="primary" busy={busy === "send"} disabled={busy !== "" || !text.trim()} onClick={() => decide(true)}>
            Send answer
          </Button>
          <Button disabled={busy !== ""} busy={busy === "decline"} onClick={() => decide(false)}>Decline</Button>
        </>
      }>
      {item.note && <p className="notice">{item.note}</p>}
      <div>
        <Quote><Goal text={item.question} wanted={item.wanted} /></Quote>
        {helpers && <p className="task-hint">The checked parts were already answered by {helpers}.</p>}
      </div>
      {drafting && (
        <Loader label={item.talk?.at(-1)?.by === "owner"
          ? "Autobot is working on it"
          : "Drafting an answer. This may take a few minutes, or you can write your own"} />
      )}
      <Facts rows={[["Autobot searches", sources.map((t) => NAMES[t] || t).join(", ")]]} />
      <label className="labelled">
        {item.draft ? "Suggested answer (you can edit it)" : "Your answer"}
        <textarea rows={text ? 4 : 3} value={text} disabled={busy !== ""}
          placeholder={drafting ? "Write your answer, or wait for the draft" : ""} onChange={(e) => setEdited(e.target.value)} />
      </label>
    </TaskCard>
  );
}
