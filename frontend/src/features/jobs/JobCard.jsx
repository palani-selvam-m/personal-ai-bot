import { useState } from "react";
import { apiPost } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
import { confirm } from "../../shared/components/Confirm.jsx";
import TaskCard, { Choice, Facts, Lines, Quote } from "../../shared/components/TaskCard.jsx";
import { desktop } from "../../shared/utils/desktop.js";
import { useKept } from "../../shared/utils/useKept.js";
import { listed } from "../../shared/utils/when.js";
import Goal from "../requests/Goal.jsx";
import TimelineLink from "../requests/TimelineLink.jsx";
import GiveUp, { canGiveUp, endTime, toSend as giveUpToSend } from "./GiveUp.jsx";
import Timing, { startTiming, toSend } from "./Timing.jsx";
import {
  between, dismissedLine, faceOf, factsOf, forPeople, fromOf, iconOf, peopleOf, startedLine, tagOf, textOf, titleOf,
} from "./words.js";

const MANY = 10; // more people than these need one more click, which the server checks too
const LONGEST = 2000;
const START = { watch: "Start watching", poll: "Start checking" };

// Work the assistant prepared. Nothing is sent or started until the button is pressed.
export default function JobCard(props) {
  const { job } = props;
  if (job.status === "waiting") return <Prepared {...props} />;
  const text = textOf(job);
  return (
    <TaskCard name={faceOf(job)} icon={iconOf(job)} title={titleOf(job)} from={fromOf(job)} tag={tagOf(job)}>
      {text && <Quote>{text}</Quote>}
      <TimelineLink job={job} />
    </TaskCard>
  );
}

function noteOf(job, direct, leads) {
  if (job.kind === "ask") return "Sent as you, in Teams.";
  if (job.kind === "colleague") return `${job.details.person} decides what to answer.`;
  if (job.kind === "chain" && job.details.team) return "Most are answered by their assistants. The others receive the question themselves.";
  if (leads.length) {
    const who = listed(leads);
    if (direct) return `${who} can only see that you ${job.kind === "notice" ? "sent it" : "asked"}.`;
    return job.kind === "notice" ? `${who} can see the message and the replies.` : `${who} can see the question and the answer.`;
  }
  if (job.kind === "notice") return "Each one sees only the message and their own records.";
  if (job.kind === "chain") return "Their assistants look for an answer.";
  return job.kind === "poll" ? "It only reads, and tells you here." : "No one else is notified.";
}

function Prepared({ job, onChange, onDecided, chat }) {
  const d = job.details;
  const { kind } = job;
  const [changed, setChanged] = useKept(`job ${job.id}`, { off: [], message: d.message, direct: false, giveUp: null, timing: null });
  const { off, message, direct, giveUp, timing } = changed; // what the user changed on the card
  const set = (values) => setChanged({ ...changed, ...values });
  const [busy, setBusy] = useState(""); // "confirm" or "dismiss" while that is being done
  const [error, setError] = useState("");

  const ticks = ["ask", "notice"].includes(kind);
  const idOf = (p) => p.chat_id ?? p.user_id;
  const people = d.people ?? [];
  const chosen = ticks ? people.filter((p) => !off.includes(idOf(p))) : people;
  const leads = ["chain", "notice"].includes(kind) && !d.team ? between(chosen) : [];
  const canDirect = leads.length > 0 && (kind === "notice" || people.every((p) => p.through.length > 0));
  const straight = direct && canDirect;
  const count = kind === "colleague" ? 1 : chosen.length;
  const whom = count === 1 ? kind === "colleague" ? d.person : chosen[0].person ?? chosen[0].name : `${count} people`;
  const end = giveUpToSend(giveUp);
  const ready = busy === "" && end && (!ticks || count > 0) && (kind !== "notice" || message.trim()) && (!timing || toSend(timing));

  function label() {
    if (!forPeople(job)) return START[kind] ?? "Start";
    if (!count) return "Select a person";
    if (kind === "notice") return `Send to ${whom}`;
    if (straight) return `Ask ${whom} directly`;
    return leads.length ? `Ask through ${listed(leads, 2)}` : `Ask ${whom}`;
  }

  async function decide(path, data, line) {
    setBusy(path);
    setError("");
    try {
      await apiPost(`/jobs/${job.id}/${path}`, data);
      if (path === "confirm" && forPeople(job)) desktop?.report({ mood: "sent" }); // the others send nobody anything
      onDecided?.({ text: line, good: path === "confirm" });
    } catch (e) {
      setError(e.message);
    } finally {
      await onChange();
      setBusy("");
    }
  }

  async function start() {
    // Asked right after a click, because browsers only allow it then.
    if ("Notification" in window && Notification.permission === "default") Notification.requestPermission();
    const sure = count > MANY;
    if (kind === "notice" && sure && !(await confirm({ title: `Send message to ${count} people?`, text: `“${message}”`, action: `Send to ${count} people` })))
      return;
    await decide("confirm", {
      ...end,
      ...(kind === "ask" && { chat_ids: chosen.map(idOf) }),
      ...(kind === "notice" && { direct: straight, telling: { people: chosen.map(idOf), message, sure } }),
      ...(kind === "chain" && { direct: straight }),
      ...(timing && { timing: toSend(timing) }),
    }, startedLine(job, count));
  }

  const text = textOf(job);
  const options = [
    canDirect && (
      <Choice key="way" label={kind === "notice" ? "How should it be sent?" : "How should Autobot ask?"} disabled={busy !== ""}
        value={straight} onChange={(value) => set({ direct: value })}
        options={[[false, `Through ${listed(leads)}`], [true, "Directly"]]} />
    ),
    canGiveUp(job) && <GiveUp key="end" job={job} value={giveUp} onChange={(value) => set({ giveUp: value })} disabled={busy !== ""} />,
    kind === "poll" && (timing
      ? <Timing key="timing" value={timing} onChange={(value) => set({ timing: value })} onCancel={() => set({ timing: null })} disabled={busy !== ""} />
      : <div key="timing"><button onClick={() => set({ timing: startTiming(d) })}>Edit schedule</button></div>),
  ].filter(Boolean);

  return (
    <TaskCard name={faceOf(job)} icon={iconOf(job)} title={titleOf(job)} from={fromOf(job)} error={error}
      more={options.length > 0 && options}
      note={noteOf(job, straight, leads)}
      buttons={
        <>
          <Button className="primary" busy={busy === "confirm"} disabled={!ready} onClick={start}>{label()}</Button>
          <Button busy={busy === "dismiss"} disabled={busy !== ""} onClick={() => decide("dismiss", {}, dismissedLine(job))}>
            {kind === "notice" ? "Don’t send" : "Cancel"}
          </Button>
        </>
      }>
      {kind === "notice" ? (
        <label className="labelled">
          Message (you can edit it)
          <textarea rows={3} value={message} maxLength={LONGEST} disabled={busy !== ""}
            onChange={(e) => set({ message: e.target.value })} />
        </label>
      ) : text && <Quote><Goal text={text} wanted={d.wanted} /></Quote>}
      {ticks && (
        <Lines label={kind === "notice" ? "Who gets it. Each one sees only their own records" : "Who is asked"}
          disabled={busy !== ""} isOn={(id) => !off.includes(id)}
          toggle={(id) => set({ off: off.includes(id) ? off.filter((o) => o !== id) : [...off, id] })}
          items={people.map((p, i) => ({ key: idOf(p), name: peopleOf(job)[i], info: (p.about ?? []).join("\n") }))} />
      )}
      <Facts rows={timing ? [] : factsOf(job, canGiveUp(job) ? endTime(job, giveUp) : d.only_at_end && d.until)} />
      <TimelineLink job={job} chat={chat} />
    </TaskCard>
  );
}
