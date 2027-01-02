import { useState } from "react";
import { apiPost } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
import { confirm } from "../../shared/components/Confirm.jsx";
import TaskCard, { Extra, Facts, Lines, Links, Quote, Say } from "../../shared/components/TaskCard.jsx";
import { when } from "../../shared/utils/when.js";
import { canGiveUp, ChangeEnd } from "../jobs/GiveUp.jsx";
import { canAskAgain, faceOf, factsOf, forPeople, fromOf, iconOf, tagOf, textOf, timesOf, titleOf } from "../jobs/words.js";
import Timeline from "../requests/Timeline.jsx";
import TimelineLink from "../requests/TimelineLink.jsx";

const GOT_IT = ["sent", "unknown"]; // they may have read it, so they may reply
const LOST = {
  ask: "No more reminders are sent. What was sent stays.",
  colleague: "Your question will be withdrawn.",
  chain: "Your question will be withdrawn from everyone.",
  notice: "Your message will be withdrawn from everyone who hasn’t replied.",
};
const STATES = { sending: "Being sent", sent: "Sent", failed: "Not sent", unknown: "Check whether it was sent" };

// While it goes on, the person's replies may not be complete.
function repliesOf(job) {
  return job.details.people.map((p) => {
    const theirs = job.messages.filter((m) => m.chat_id === p.chat_id);
    const texts = theirs.filter((m) => m.state === "received").map((m) => m.text);
    const first = theirs.filter((m) => m.step === 0);
    const silent = first.some((m) => GOT_IT.includes(m.state)) ? job.status === "running" ? "No reply yet" : "No reply"
      : first.some((m) => m.state === "failed") ? "The message was not sent" : job.status === "running" ? "Being asked" : "No reply";
    return { key: p.chat_id, name: p.name, info: texts.join("\n"), warn: !texts.length && silent };
  });
}

// Something that goes on by itself, or what came of it.
export default function Work({ job, onChange, onDecided, onAgain, chat }) {
  const [error, setError] = useState("");
  const running = job.status === "running";
  const text = textOf(job);
  const result = job.result.replaceAll("**", "");
  const sent = job.messages.filter((m) => m.state !== "received");
  const again = canAskAgain(job);

  async function run(action, line) {
    setError("");
    try {
      await action();
      if (line) onDecided(line);
    } catch (e) {
      setError(e.message);
    }
    await onChange();
  }
  const read = () => run(() => apiPost("/jobs/seen", { ids: [job.id] }),
    !running && { text: "Moved to Completed", good: true });

  async function stop() {
    const words = `${titleOf(job)}\n\n${LOST[job.kind] ?? "Autobot will stop checking."}`;
    if (!(await confirm({ title: "Stop this task?", text: words, action: "Stop", danger: true }))) return;
    await run(() => apiPost(`/jobs/${job.id}/cancel`, {}), { text: `Stopped: ${titleOf(job)}`, good: false });
  }

  const options = [
    running && canGiveUp(job) && (
      <ChangeEnd key="end" job={job} save={(end) => run(() => apiPost(`/jobs/${job.id}/end`, end))} />
    ),
    sent.length > 0 && (
      <Lines key="sent" label="What was sent" items={sent.map((m, i) => ({
        key: i, name: m.person, info: `${m.step ? "Reminder. " : ""}${STATES[m.state]}, ${when(m.at)}`, warn: m.note,
      }))} />
    ),
    running && job.temporal && (
      <Extra key="timer" info="The timer behind it, on Temporal's own page. Only for looking.">
        <a className="button" href={job.temporal} target="_blank" rel="noreferrer">View in Temporal ↗</a>
      </Extra>
    ),
  ].filter(Boolean);

  return (
    <TaskCard name={faceOf(job)} icon={iconOf(job)} title={titleOf(job)} from={fromOf(job)} error={error}
      tag={running && !job.unseen ? null : tagOf(job)}
      note={again && "You’ll review it again before it’s sent."}
      buttons={(job.unseen || running || again) && (
        <>
          {again && (
            <Button className={job.unseen ? "primary" : ""} onClick={() => run(async () => onAgain(await apiPost(`/jobs/${job.id}/again`, {})))}>
              Ask again
            </Button>
          )}
          {job.unseen && <Button className={again ? "" : "primary"} onClick={read}>Mark as read</Button>}
          {running && <Button className="danger" onClick={stop}>Stop</Button>}
        </>
      )}
      more={options.length > 0 && options}>
      {text && <Quote>{text}</Quote>}
      {result && (job.status === "failed"
        ? <p className="notice">{result}</p>
        : <Say label={running ? forPeople(job) ? "Results so far" : "Last result" : "Result"}>{result}</Say>)}
      {running && job.progress && <p className="task-hint">{job.progress}</p>}
      {job.kind === "ask" && <Lines label="Who replied" items={repliesOf(job)} />}
      {running && <Timeline steps={job.steps} />}
      <Facts rows={[...factsOf(job, running && (canGiveUp(job) || job.details.only_at_end) && (job.details.deadline ?? job.details.until)), ...(running ? timesOf(job) : [])]} />
      {running ? <Links>{chat}</Links> : <TimelineLink job={job} chat={chat} />}
    </TaskCard>
  );
}
