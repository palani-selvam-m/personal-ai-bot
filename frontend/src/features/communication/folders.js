import * as actionWords from "../actions/words.js";
import * as changeWords from "../changes/words.js";
import { faceOf, iconOf, tagOf, textOf, titleOf } from "../jobs/words.js";
import { NAMES, outcomeOf } from "../requests/names.js";
import { closesSoon } from "../requests/soon.js";
import { BotIcon, TaskIcon } from "../../shared/components/Icons.jsx";
import { isToday, when } from "../../shared/utils/when.js";

const AT_ONCE = { actions: 20, changes: 50 }; // one card can confirm this many at most
const ME = "Questions for you";
const BOT = "Pending approval";
const NEW = "New results";
const NOW = "Running";
const CHECK = "Needs review";

const quoted = (text) => text && `“${text}”`;
const open = (one) => ["waiting", "running"].includes(one.status); // running: confirmed just now
const WORDS = { actions: actionWords, changes: changeWords };
const iconOfAll = (kind, list) => (kind === "changes" ? changeWords.iconOf(list) : TaskIcon);
const shortOf = (kind, list) => (kind === "changes" && list.length === 1
  ? quoted(list[0].text) || list[0].place
  : list.map((a) => (kind === "changes" ? changeWords.nameOf(a) : a.title)).join(", "));
const textsOf = (list) => list.flatMap((a) => [a.title, a.person, a.place, a.text, a.record, a.result]);

// What waits for a click, as one thing per chat.
function toConfirm(kind, all) {
  const chats = Object.values(Object.groupBy(all.filter(open), (a) => a.conversation_id || "none"));
  return chats.flatMap((list) =>
    Array.from({ length: Math.ceil(list.length / AT_ONCE[kind]) }, (_, i) => {
      const items = list.slice(i * AT_ONCE[kind], (i + 1) * AT_ONCE[kind]);
      const waiting = items.filter((a) => a.status === "waiting");
      const chat = items[0].conversation_id;
      return {
        key: `${kind} ${chat} ${i}`, kind, group: BOT, items, chat, at: items[0].created_at, going: !waiting.length,
        icon: iconOfAll(kind, items),
        title: waiting.length ? WORDS[kind].askTitle(waiting) : WORDS[kind].overTitle(items),
        short: shortOf(kind, items),
        tag: !waiting.length ? actionWords.TAGS.running
          : items.some((a) => a.kind === "final") && { text: "Can’t be undone", tone: "warn" },
        words: textsOf(items),
      };
    }));
}

// What was decided with one click is one thing: the server notes the same moment for all of it.
export const decidedKey = (kind, one) => `${kind} ${one.decided_at ?? one.created_at}`;
function decided(kind, all) {
  return Object.entries(Object.groupBy(all.filter((a) => !open(a)), (a) => decidedKey(kind, a))).map(([key, items]) => ({
    key, kind: "decided", of: kind, items, chat: items[0].conversation_id, at: items[0].decided_at ?? items[0].created_at,
    check: items.some((a) => a.status === "unknown"),
    icon: iconOfAll(kind, items),
    title: WORDS[kind].overTitle(items),
    short: shortOf(kind, items),
    tag: actionWords.TAGS[actionWords.overall(items)],
    words: textsOf(items),
  }));
}

const watched = ({ status, details }) => (status === "waiting"
  ? `Now in ${details.from_state}`
  : details.targets.length > 0 ? `For ${details.targets.join(" or ")}` : "For any change");

const ofJob = (job, group) => ({
  key: `job ${job.id}`, kind: "job", group, job, chat: job.conversation_id, at: job.finished_at ?? job.decided_at ?? job.created_at,
  name: faceOf(job), icon: iconOf(job), title: titleOf(job),
  short: (job.status === "running" && job.progress) || quoted(textOf(job)) || watched(job),
  tag: job.status === "waiting" || (job.status === "running" && !job.unseen) ? null : tagOf(job),
  words: [job.title, job.result, textOf(job)],
});

const ofRequest = (item) => ({
  key: `request ${item.id}`, kind: item.notice ? "notice" : "question", group: ME, item, at: item.created_at,
  name: item.from, title: item.notice ? `Message from ${item.from}` : `Question from ${item.from}`,
  short: quoted(item.question),
  tag: closesSoon(item) && { text: `Until ${when(item.expires_at)}`, tone: "warn" },
  words: [item.through, item.draft],
});

const latest = (a, b) => new Date(b.at) - new Date(a.at);

// Everything between the user, their bot and others, in the three places where it is shown.
export function foldersOf({ actions, changes, jobs, requests }) {
  const pending = requests?.pending ?? [];
  const asked = new Set(pending.map((r) => r.id));
  const isOver = (job) => !open(job) && !job.unseen;

  const waiting = [
    ...pending.toSorted((a, b) => new Date(a.expires_at) - new Date(b.expires_at)).map(ofRequest),
    ...toConfirm("actions", actions),
    ...toConfirm("changes", changes),
    ...jobs.filter((j) => j.status === "waiting").map((j) => ofJob(j, BOT)),
  ];
  const working = [
    ...jobs.filter((j) => j.unseen).map((j) => ofJob(j, NEW)),
    ...jobs.filter((j) => j.status === "running" && !j.unseen).map((j) => ofJob(j, NOW)),
    ...pending.filter((r) => r.status === "drafting").map((r) => ({
      key: `help ${r.id}`, kind: "helping", group: NOW, item: r, at: r.created_at, icon: BotIcon,
      title: `Writing an answer for ${r.from}`, short: quoted(r.question), words: [],
    })),
  ];
  const done = [
    ...decided("actions", actions),
    ...decided("changes", changes),
    ...jobs.filter(isOver).map((j) => ofJob(j)),
    ...(requests?.log ?? []).filter((line) => !asked.has(line.id)).map((line, i) => ({
      key: `log ${line.id || `${line.at} ${i}`}`, kind: "log", line, at: line.at, name: line.requester, ...outcomeOf(line),
      short: line.requests.map((r) => NAMES[r] || r).join(", "), words: [line.through],
    })),
  ].sort(latest).map((one) => ({ ...one, group: one.check ? CHECK : isToday(one.at) ? "Today" : "Earlier" }));
  done.sort((a, b) => Boolean(b.check) - Boolean(a.check)); // keeps the order otherwise

  return {
    waiting, working, done,
    counts: {
      waiting: waiting.filter((one) => !one.going).length,
      running: working.filter((one) => one.group !== NEW || one.job.status === "running").length,
      results: working.filter((one) => one.group === NEW).length,
      checks: done.filter((one) => one.check).length,
    },
  };
}
