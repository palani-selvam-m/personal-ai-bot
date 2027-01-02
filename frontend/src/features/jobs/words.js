import { ChatIcon, EyeIcon, RetryIcon } from "../../shared/components/Icons.jsx";
import { isToday, listed, upper, when } from "../../shared/utils/when.js";
import { spokenTiming } from "./Timing.jsx";

// What the work of the bot is called, before it starts, while it goes on and once it is over.
const DAYS = { mon: "Monday", tue: "Tuesday", wed: "Wednesday", thu: "Thursday", fri: "Friday", sat: "Saturday", sun: "Sunday" };
const LOOK_IN = { task_status: "tasks and projects", messages_summary: "Teams chats", mail_summary: "email" };
const REPORTS = {
  new: "Only when there is something new",
  once: "At the first find, and then it stops",
  always: "Every time",
};

const ASKING = ["ask", "colleague", "chain"];
export const forPeople = (job) => ASKING.includes(job.kind) || job.kind === "notice";
export const iconOf = (job) => ({ watch: EyeIcon, poll: RetryIcon, schedule: RetryIcon }[job.kind] ?? ChatIcon);
// One person gets their face instead.
export const faceOf = (job) => {
  const names = peopleOf(job);
  return names.length === 1 ? names[0] : undefined;
};

export function peopleOf({ kind, details }) {
  if (kind === "colleague") return [details.person];
  return (details.people ?? []).map((p) => p.person ?? p.name);
}
// Those between the user and the people asked, each once.
export const between = (people) => [...new Set(people.flatMap((p) => p.through ?? []))];

// "Ravi", "12 people", or for a team what the server called it: "your team (8 people)".
const whomOf = (job) => (job.kind === "chain" && job.details.team ? job.title.replace(/^Ask /, "") : listed(peopleOf(job)));
const thingOf = ({ kind, title, details }) =>
  `“${kind === "watch" ? details.title || details.record : title}”`;
const often = (job) => {
  const words = spokenTiming(job.details);
  return job.details.every || job.details.cron.length ? words.charAt(0).toLowerCase() + words.slice(1) : "once";
};
export const textOf = ({ details }) => details.message ?? details.question ?? "";
const replied = (job) => new Set(job.messages.filter((m) => m.state === "received").map((m) => m.chat_id)).size;

const waitingTitle = (job) => {
  const d = job.details;
  const through = d.team ? [] : between(d.people ?? []);
  return {
    ask: () => `Ask ${whomOf(job)} in Teams?`,
    colleague: () => `Ask ${d.person} a question?`,
    chain: () => `Ask ${whomOf(job)}${through.length ? ` through ${listed(through)}` : ""}?`,
    notice: () => `Send message to ${whomOf(job)}?`,
    watch: () => (d.only_at_end ? `Check ${thingOf(job)} once?` : `Watch ${thingOf(job)}?`),
    poll: () => `Check ${thingOf(job)} ${often(job)}?`,
    schedule: () => `Send you ${thingOf(job)} every week?`,
  }[job.kind]();
};
const runningTitle = (job) => ({
  ask: () => `Asking ${whomOf(job)}`,
  colleague: () => `Waiting for ${whomOf(job)} to answer`,
  chain: () => `Asking ${whomOf(job)}`,
  notice: () => `Sending message to ${whomOf(job)}`,
  watch: () => `Watching ${thingOf(job)}`,
  poll: () => `Checking ${thingOf(job)} ${often(job)}`,
  schedule: () => `${thingOf(job)} every week`,
}[job.kind]());
function doneTitle(job) {
  const whom = upper(whomOf(job));
  if (job.kind === "ask") {
    const [n, all] = [replied(job), job.details.people.length];
    if (all === 1) return n ? `${whom} replied` : `${whom} did not reply`;
    return n ? `${n} of ${all} people replied` : "Nobody replied";
  }
  if (job.kind === "notice") return peopleOf(job).length === 1 ? `${whom} read your message` : `Replies from ${whomOf(job)}`;
  if (forPeople(job)) return `${whom} answered`;
  return `${job.kind === "watch" ? "Update on" : "Result of"} ${thingOf(job)}`;
}
function failedTitle(job) {
  if (job.kind === "ask") return `Your message to ${whomOf(job)} was not sent`;
  return forPeople(job) ? `No answer from ${whomOf(job)}` : `${thingOf(job)} could not be checked`;
}

export const titleOf = (job) => ({
  waiting: () => waitingTitle(job),
  running: () => runningTitle(job),
  done: () => doneTitle(job),
  failed: () => failedTitle(job),
  cancelled: () => `Stopped: ${job.title}`,
  dismissed: () => `Not started: ${job.title}`,
  expired: () => `Not started: ${job.title}`,
}[job.status]());

const silent = (job) => ["done", "failed"].includes(job.status) && job.kind === "ask" && !replied(job);
export function tagOf(job) {
  if (job.unseen && job.status !== "failed" && !silent(job)) return { text: "New", tone: "ok" };
  if (job.status === "failed" || silent(job))
    return forPeople(job) ? { text: "No answer", tone: "warn" } : { text: "Failed", tone: "bad" };
  return { running: { text: "Running" }, done: { text: "Done", tone: "ok" }, cancelled: { text: "Stopped" },
    dismissed: { text: "Not started" }, expired: { text: "Expired" } }[job.status];
}

// Whether the same can be put once more to those who stayed silent. As `again` in the backend's
// policy for jobs, which has the last word.
export function canAskAgain(job) {
  if (job.kind === "ask") return ["done", "failed"].includes(job.status) && replied(job) < job.details.people.length;
  return job.status === "failed" && forPeople(job);
}

// Everything else that was understood, so that the user sees exactly what will happen.
// `end`: until when it goes on, as it is chosen at the moment.
export function factsOf(job, end) {
  const d = job.details;
  const waiting = job.status === "waiting";
  const until = end && upper(when(end));
  const facts = {
    ask: () => d.reminders.map((r) => ["Reminder", `${upper(when(r.at))}, only without a reply: “${r.text}”`]),
    colleague: () => {
      const places = d.topics.filter((t) => t !== "question").map((t) => LOOK_IN[t] || t);
      return [["Their assistant searches", places.length > 0 && `Their ${places.join(" and ")}`]];
    },
    chain: () => [
      d.team && ["Who is asked", peopleOf(job).join(", ")],
      d.team && waiting && ["What you get", "One report. You can open what each person said."],
      !waiting && !d.team && ["Asked", d.direct || !between(d.people).length ? "Directly" : `Through ${listed(between(d.people))}`],
      waiting && ["Uses", `About ${4 * d.people.length} AI calls`], // CALLS_PER_PERSON in the access policy
    ],
    notice: () => [
      !waiting && ["Sent to", d.people.map((p) => [p.person, ...p.about].join(": ")).join("\n")],
      ["Not sent to", d.others.map((p) => `${p.person}: ${p.why_not}`).join("\n")],
    ],
    watch: () => [
      ["Notify me", d.targets.length ? `When it is in ${d.targets.join(" or ")}` : "When it changes"],
      [waiting ? "Now it is in" : "At the start", d.from_state],
      [d.doctype, [d.record, d.person].filter(Boolean).join(", ")],
    ],
    poll: () => [
      ["Notify me", REPORTS[d.report]],
      waiting && ["Checks at", (job.upcoming ?? []).map((time) => upper(when(time))).join("\n")],
      (d.every > 0 || d.cron.length > 0) && ["Until", d.until ? upper(when(d.until)) : "You stop it"],
    ],
    schedule: () => [["When", `Every ${listed(d.days.map((day) => DAYS[day]), 7)} at ${d.time}`]],
  }[job.kind]();
  return [...facts, [forPeople(job) ? "Waits until" : d.only_at_end ? "Checks at" : "Watches until", until]];
}

const clock = (time) =>
  (isToday(time) ? new Date(time).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }) : when(time));
// When something that goes on looked last, and when it will again.
export const timesOf = (job) => [
  !forPeople(job) && ["Last checked", (job.looked_at ?? job.checked_at) && upper(clock(job.looked_at ?? job.checked_at))],
  !forPeople(job) && ["Next check", job.next_at && (new Date(job.next_at) <= new Date() ? "In a moment" : upper(clock(job.next_at)))],
];

export function fromOf(job) {
  if (job.status === "waiting") return `Requested in chat ${when(job.created_at)}`;
  if (job.status === "running") return job.decided_at && `Since ${when(job.decided_at)}`;
  return job.finished_at && upper(when(job.finished_at));
}

const count = (n, name) => (n === 1 ? `${name} was` : `${n} people were`);
// What the page says once the user decided. `n`: how many of the people were left.
export function startedLine(job, n) {
  if (job.kind === "notice") return `Your message was sent to ${n === 1 ? peopleOf(job)[0] : `${n} people`}`;
  if (forPeople(job)) return `${upper(count(n, whomOf(job)))} asked. Autobot is waiting for the answer${n === 1 ? "" : "s"}`;
  return `Started: ${runningTitle(job)}`;
}
export const dismissedLine = (job) =>
  (job.kind === "notice" ? "Message not sent" : forPeople(job) ? "Question not sent" : "Not started");
