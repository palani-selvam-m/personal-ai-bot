import { useEffect, useRef, useState } from "react";
import * as actionWords from "../actions/words.js";
import ActionCard from "../actions/ActionCard.jsx";
import ChangeCard from "../changes/ChangeCard.jsx";
import * as changeWords from "../changes/words.js";
import JobCard from "../jobs/JobCard.jsx";
import Exchange from "../requests/Exchange.jsx";
import Notice from "../requests/Notice.jsx";
import Question from "../requests/Question.jsx";
import Button from "../../shared/components/Button.jsx";
import { BackIcon, BotIcon, CheckIcon, ClockIcon } from "../../shared/components/Icons.jsx";
import Loader from "../../shared/components/Loader.jsx";
import Edge from "../../shared/components/Edge.jsx";
import PageLink from "../../shared/components/PageLink.jsx";
import TaskCard, { Face, Quote, Tag } from "../../shared/components/TaskCard.jsx";
import { when } from "../../shared/utils/when.js";
import Decided from "./Decided.jsx";
import { decidedKey } from "./folders.js";
import Work from "./Work.jsx";
import "../../shared/components/mailbox.css";

const MANY = 8; // from more things on, finding one needs help
const PATHS = { waiting: "communication", working: "communication/working", done: "communication/done" };
const EMPTY = {
  waiting: ["You’re all caught up", "New questions and requests will appear here."],
  working: ["No tasks in progress", "Ask in the chat, for example: “Tell me when this task is completed.”"],
  done: ["No completed items yet", ""],
};
const count = (n, what) => `${n} ${what}${n === 1 ? "" : "s"}`;

function introOf(folder, { waiting, running }) {
  if (folder === "done") return "Your past decisions and completed tasks.";
  if (folder === "working")
    return running ? `${count(running, "task")} in progress. No action needed.` : "No tasks in progress.";
  if (!waiting) return "You’re all caught up.";
  return `${count(waiting, "item")} need${waiting === 1 ? "s" : ""} your action. Nothing is sent or changed without your approval.`;
}

// A browser only asks for this right after a click.
function Alerts() {
  const [asked, setAsked] = useState(!("Notification" in window) || Notification.permission !== "default");
  if (asked) return null;
  return (
    <div className="mail-alerts">
      <span>Get desktop notifications for new questions.</span>
      <Button onClick={() => Notification.requestPermission().then(() => setAsked(true))}>Turn on</Button>
    </div>
  );
}

function Row({ one, now, onClick }) {
  return (
    <button className="mail-row" aria-current={now || undefined} onClick={onClick}>
      <Face name={one.name} icon={one.icon} />
      <span>
        <b>{one.title}</b>
        {one.short && <span>{one.short}</span>}
        {one.tag && <Tag {...one.tag} />}
      </span>
    </button>
  );
}

// Everything between the user, their bot and others: what waits for a click, what goes on by
// itself, and what is over. `folder` is the one of these that is open.
export default function Communication({ folder, folders, go, actions, changes, version, onAction, jobs, requests, onOpenChat }) {
  const [chosen, setChosen] = useState({}); // folder -> key of what is open in it
  const [detail, setDetail] = useState(""); // the key that a phone shows instead of the list
  const [find, setFind] = useState("");
  const [last, setLast] = useState(null); // what the latest click led to
  const places = useRef({}); // folder -> where in the list it was, for what comes after it
  const known = useRef(new Set()); // what was open once; anything else is still on its way

  const all = folders[folder];
  const word = find.trim().toLowerCase();
  const shown = word
    ? all.filter((one) => [one.title, one.short, ...one.words].some((text) => text?.toLowerCase().includes(word)))
    : all;
  const at = shown.findIndex((one) => one.key === chosen[folder]);
  const current = shown[at] ?? shown[Math.min(places.current[folder] ?? 0, shown.length - 1)];
  const isOpen = current !== undefined && detail === current.key;

  // What is open stays open when something new arrives above it: the user may be typing.
  useEffect(() => {
    if (!current || word) return;
    places.current[folder] = shown.indexOf(current);
    if (current.key !== chosen[folder] && (!chosen[folder] || known.current.has(chosen[folder])))
      setChosen((before) => ({ ...before, [folder]: current.key }));
    known.current.add(current.key);
  });
  useEffect(() => {
    setFind("");
    setDetail((key) => (folders[folder].some((one) => one.key === key) ? key : ""));
  }, [folder]);

  function open(next, key) {
    if (!folders[next].some((one) => one.key === key)) known.current.delete(key); // it is about to come back
    setChosen((before) => ({ ...before, [next]: key }));
    setDetail(key);
    if (next !== folder) go(PATHS[next]);
  }
  function visit(next) {
    setLast(null);
    setDetail("");
    go(PATHS[next]);
  }

  // Does something and says it above the list. Returns what went wrong, for where it was clicked.
  async function run(action, line) {
    try {
      await action();
      if (line) setLast(line);
      return "";
    } catch (e) {
      return e.message;
    } finally {
      await requests.refresh();
    }
  }
  const decidedOf = (kind) => (list) => {
    const status = actionWords.overall(list);
    const bad = ["failed", "unknown"].includes(status);
    setLast({
      text: (kind === "changes" ? changeWords : actionWords).overTitle(list),
      good: status === "done", bad, look: bad && decidedKey(kind, list[0]),
    });
  };
  const settled = (text) => async () => {
    setLast({ text, good: true });
    onAction();
  };

  const toChat = (one) => one.chat && (
    <Button className="link brand" onClick={() => onOpenChat(one.chat).catch((e) => setLast({ text: e.message, bad: true }))}>
      Open chat →
    </Button>
  );
  function pane(one) {
    const from = `Requested in chat ${when(one.at)}`;
    const card = { key: one.key, version, onChange: onAction, from, chat: toChat(one) };
    switch (one.kind) {
      case "question": return <Question key={one.key} item={one.item} run={run} />;
      case "notice": return <Notice key={one.key} item={one.item} run={run} />;
      case "actions": return <ActionCard {...card} key={one.key} items={one.items} onDecided={decidedOf("actions")} />;
      case "changes": return <ChangeCard {...card} key={one.key} items={one.items} onDecided={decidedOf("changes")} />;
      case "log": return <Exchange key={one.key} line={one.line} go={go} />;
      case "helping": return (
        <TaskCard key={one.key} icon={one.icon} title={one.title} from={`Since ${when(one.at)}`} note="Nothing is sent without your approval."
          buttons={<button className="primary" onClick={() => open("waiting", `request ${one.item.id}`)}>Open question</button>}>
          <Quote>{one.item.question}</Quote>
        </TaskCard>
      );
      case "decided": return (
        <Decided key={one.key} entry={one} chat={toChat(one)} onSettled={settled("Marked as done")}
          onReopened={async () => {
            onAction();
            setLast({ text: "It needs your approval again", good: true });
            open("waiting", `${one.of} ${one.chat} 0`);
          }} />
      );
      default: return one.job.status === "waiting"
        ? <JobCard key={one.key} job={one.job} onChange={jobs.refresh} onDecided={setLast} chat={toChat(one)} />
        : <Work key={one.key} job={one.job} onChange={jobs.refresh} onDecided={setLast} chat={toChat(one)}
            onAgain={async (job) => {
              await jobs.refresh();
              setLast({ text: "Review it and send it to ask again", good: true });
              open("waiting", `job ${job.id}`);
            }} />;
    }
  }

  const loading = !(actions.loaded && changes.loaded && jobs.loaded && requests.loaded) && !all.length;
  const problems = [...new Set([actions.error, changes.error, jobs.error, requests.error].filter(Boolean))];
  const offline = problems.some((text) => /failed to fetch|network|load failed/i.test(text));
  const groups = Object.entries(Object.groupBy(shown, (one) => one.group));
  const { counts } = folders;
  const menu = [
    ["waiting", "Needs your action", ClockIcon, counts.waiting > 0 && <span className="count">{counts.waiting}</span>],
    ["working", "In progress", BotIcon, (
      <>
        {counts.running > 0 && <span>{counts.running}</span>}
        {counts.results > 0 && <span className="dot" role="img" aria-label="New result" />}
      </>
    )],
    ["done", "Completed", CheckIcon, counts.checks > 0 && <span className="dot amber" role="img" aria-label="Needs review" />],
  ];

  return (
    <main className={`mail${isOpen ? " at-item" : ""}`}>
      <header>
        <p role="status" className={last?.bad ? "bad" : last?.good ? "ok" : ""}>
          {last ? <>{last.good && "✓ "}{last.text}</> : loading ? "Loading…" : all.length ? introOf(folder, counts) : ""}
          {last?.look && <> <button className="link" onClick={() => { setLast(null); open("done", last.look); }}>View details</button></>}
        </p>
      </header>
      {problems.length > 0 && (
        <div className="notice error mail-offline" role="alert">
          <span>{offline ? "You’re offline. Information may be out of date, and you can’t send anything until you reconnect." : problems.join(" ")}</span>
          <Button onClick={() => { onAction(); return Promise.all([jobs.refresh(), requests.refresh()]); }}>Try again</Button>
        </div>
      )}
      {jobs.problem && folder !== "done" && <p className="notice">{jobs.problem}</p>}
      <div className="mail-box">
        <nav aria-label="Communication">
          {menu.map(([key, label, Icon, tail]) => (
            <PageLink key={key} to={PATHS[key]} go={() => visit(key)} aria-current={key === folder ? "page" : undefined}>
              <Icon /><span>{label}</span>{tail}
            </PageLink>
          ))}
        </nav>
        {loading ? (
          <div className="mail-none"><Loader label="Loading" /></div>
        ) : !all.length ? (
          <div className="mail-none">
            <span className="mail-tick"><CheckIcon /></span>
            <h2>{EMPTY[folder][0]}</h2>
            {EMPTY[folder][1] && <p>{EMPTY[folder][1]}</p>}
            {folder === "waiting" && requests.data?.configured && <Alerts />}
          </div>
        ) : (
          <>
            <div className="mail-list">
              {(all.length > MANY || word) && (
                <div className="mail-find">
                  <input type="search" aria-label="Search" placeholder="Search by name or keyword" value={find}
                    onChange={(e) => setFind(e.target.value)} />
                </div>
              )}
              <div>
                {groups.map(([name, items]) => (
                  <section key={name} aria-label={name}>
                    <h2>{name}</h2>
                    {items.map((one) => (
                      <Row key={one.key} one={one} now={one === current} onClick={() => open(folder, one.key)} />
                    ))}
                  </section>
                ))}
                {!shown.length && <p>No results found</p>}
              </div>
              {folder === "waiting" && requests.data?.configured && <Alerts />}
            </div>
            <Edge name="mail-list" label="Width of the list" least={220} most={560} normal={340} share={0.55} />
            <div className="mail-pane" key={current?.key}>
              <button className="link brand mail-back" onClick={() => setDetail("")}><BackIcon /> All</button>
              {current && pane(current)}
            </div>
          </>
        )}
      </div>
    </main>
  );
}
