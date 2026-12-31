import { useRef, useState } from "react";
import Button from "../../shared/components/Button.jsx";
import Loader from "../../shared/components/Loader.jsx";
import PageLink from "../../shared/components/PageLink.jsx";
import Past from "../../shared/components/Past.jsx";
import Tabs from "../../shared/components/Tabs.jsx";
import ActionCard, { ActionLine } from "../actions/ActionCard.jsx";
import ChangeCard, { ChangeLine } from "../changes/ChangeCard.jsx";
import JobCard from "../jobs/JobCard.jsx";
import Exchange from "../requests/Exchange.jsx";
import Notice from "../requests/Notice.jsx";
import Question from "../requests/Question.jsx";
import { NAMES, OUTCOMES } from "../requests/names.js";
import "./actionCenter.css";

const AT_ONCE = { actions: 20, changes: 50 }; // one card can confirm this many at most

// One card per chat, so that each can lead back to where it was suggested.
function cardsOf(actions, most) {
  const chats = new Map();
  for (const action of actions) {
    const key = action.conversation_id;
    chats.set(key, [...(chats.get(key) ?? []), action.id]);
  }
  return [...chats].flatMap(([chat, ids]) =>
    Array.from({ length: Math.ceil(ids.length / most) }, (_, i) => ({
      chat,
      ids: ids.slice(i * most, (i + 1) * most),
    })),
  );
}

// A browser only asks for this right after a click.
function Alerts() {
  const [asked, setAsked] = useState(!("Notification" in window) || Notification.permission !== "default");
  if (asked) return null;
  return (
    <p className="notice alerts">
      Get a message on this computer when a colleague's question arrives.{" "}
      <Button onClick={() => Notification.requestPermission().then(() => setAsked(true))}>Turn on</Button>
    </p>
  );
}

// Everything that waits for the user, from all chats and colleagues, and what became of the rest.
export default function ActionCenter({ go, actions, changes, version, onAction, jobs, requests, onOpenChat }) {
  const [tab, setTab] = useState("all");
  const [failed, setFailed] = useState("");
  const [done, setDone] = useState("");
  const [opened, setOpened] = useState(null); // a line of "Who asked about you"
  const seen = useRef(new Set()); // decided here just now: they stay, so that the result is seen

  const waitingActions = actions.items.filter((a) => a.status === "waiting");
  waitingActions.forEach((a) => seen.current.add(a.id));
  const cards = cardsOf(actions.items.filter((a) => seen.current.has(a.id)), AT_ONCE.actions);
  const waitingChanges = changes.items.filter((c) => c.status === "waiting");
  waitingChanges.forEach((c) => seen.current.add(c.id));
  const changeCards = cardsOf(changes.items.filter((c) => seen.current.has(c.id)), AT_ONCE.changes);
  const decided = [...actions.items, ...changes.items]
    .filter((a) => a.status !== "waiting" && !seen.current.has(a.id))
    .sort((a, b) => new Date(b.decided_at ?? b.created_at) - new Date(a.decided_at ?? a.created_at));
  const waitingJobs = jobs.items.filter((j) => j.status === "waiting");
  waitingJobs.forEach((j) => seen.current.add(j.id));
  const jobCards = jobs.items.filter(
    (j) => seen.current.has(j.id) && !["dismissed", "expired"].includes(j.status),
  );
  const { data } = requests;
  const pending = data?.pending ?? [];
  const toConfirm = waitingActions.length + waitingChanges.length;
  const all = toConfirm + pending.length + waitingJobs.length;

  async function run(action, message = "") {
    setFailed("");
    setDone("");
    try {
      await action();
      setDone(message);
    } catch (e) {
      setFailed(e.message);
    }
    await requests.refresh();
  }

  const openChat = (id) => onOpenChat(id).catch((e) => setFailed(e.message));
  const toChat = (id) =>
    id && (
      <Button className="link brand" onClick={() => openChat(id)}>Open in Chat →</Button>
    );
  const shows = (name) => tab === "all" || tab === name;
  const problems = [failed, actions.error, changes.error, jobs.error, requests.error].filter(Boolean);
  const loading = !(actions.loaded && changes.loaded && jobs.loaded && requests.loaded);
  const nothing = !loading && {
    all: all === 0 && !cards.length && !changeCards.length && !jobCards.length,
    actions: !cards.length && !changeCards.length,
    questions: !pending.length,
    jobs: !jobCards.length,
  }[tab];

  return (
    <main className="canvas">
      <div className="canvas-inner">
        <div className="page-title">
          <div>
            <h1>Action Center &amp; Requests</h1>
            <p>Everything waiting for your explicit confirmation: changes, colleague questions and follow-ups to start.</p>
          </div>
        </div>
        <Tabs label="Show" value={tab} onChange={setTab} items={[
          ["all", `All Waiting (${all})`],
          ["actions", `Changes to Confirm (${toConfirm})`],
          data && ["questions", `Colleague Questions (${pending.length})`],
          ["jobs", `Follow-ups to Start (${waitingJobs.length})`],
        ].filter(Boolean)} />

        {problems.map((text) => (
          <p key={text} className="notice error" role="alert">{text}</p>
        ))}
        {done && <p className="notice ok" role="status">{done}</p>}
        {jobs.problem && shows("jobs") && <p className="notice">{jobs.problem}</p>}
        {loading && <Loader label="Looking for what needs you" cards={2} />}
        {nothing && (
          <div className="card nothing">
            <strong>Nothing is waiting for you.</strong>
            <p className="muted">
              Ask in the chat to approve tasks, ask someone in Teams or watch a record. What needs
              your confirmation then appears here.
            </p>
          </div>
        )}

        {shows("questions") && data?.configured && <Alerts />}
        {shows("questions") && pending.map((r) => r.notice
          ? <Notice key={r.id} item={r} run={run} />
          : <Question key={r.id} item={r} run={run} />)}
        {shows("actions") && cards.map(({ chat, ids }) => (
          <ActionCard key={ids[0]} ids={ids} version={version} onChange={onAction} extra={toChat(chat)} />
        ))}
        {shows("actions") && changeCards.map(({ chat, ids }) => (
          <ChangeCard key={ids[0]} ids={ids} version={version} onChange={onAction} extra={toChat(chat)} />
        ))}
        {shows("jobs") && jobCards.map((j) => (
          <JobCard key={j.id} job={j} onChange={jobs.refresh}
            extra={j.status === "waiting" ? toChat(j.conversation_id) : (
              <PageLink to="progress" go={go} className="link brand">See In Progress →</PageLink>
            )} />
        ))}

        {shows("questions") && data?.configured && (
          <p className="muted">
            What others may get from your bot is set under{" "}
            <PageLink to="connections" go={go}>Connections</PageLink>.
          </p>
        )}
        {data && !data.configured && shows("questions") && (
          <p className="notice">Questions between people need the database, which is not set up.</p>
        )}

        {shows("actions") && (
          <Past title="Decided changes" count={decided.length}>
            <ul className="follows">
              {decided.map((a) => {
                const Line = a.connector ? ChangeLine : ActionLine;
                return (
                  <li key={a.id} className="action">
                    <Line action={a} change={a}>
                      {a.text && <q className="message-text">{a.text}</q>}
                      {a.result && <span className={`result ${a.status}`}>{a.result}</span>}
                      <span className="muted">
                        {new Date(a.decided_at ?? a.created_at).toLocaleString()}
                      </span>
                    </Line>
                  </li>
                );
              })}
            </ul>
          </Past>
        )}
        {shows("questions") && data?.configured && (
          <Past title="Who asked about you" count={data.log.length}>
            <ul className="follows">
              {data.log.map((r, i) => {
                const text = (
                  <>
                    <strong>{r.requester}</strong>
                    {r.role && <span className="muted"> ({r.role})</span>}
                    {r.through && `, through ${r.through}`}:{" "}
                    {r.requests.map((q) => NAMES[q] || q).join(", ")},{" "}
                    {OUTCOMES[r.outcome] || r.outcome.replaceAll("_", " ")}
                    <br />
                    <span className="muted">{new Date(r.at).toLocaleString()}</span>
                  </>
                );
                return (
                  <li key={r.id || i}>
                    {r.id ? (
                      <button className="exchange" onClick={() => setOpened(r)}>
                        <span>{text}</span>
                        <span className="open">View conversation →</span>
                      </button>
                    ) : (
                      <>
                        {text}
                        <span className="muted"> • Asked before conversations were kept</span>
                      </>
                    )}
                  </li>
                );
              })}
            </ul>
          </Past>
        )}
        {opened && <Exchange line={opened} onClose={() => setOpened(null)} />}
      </div>
    </main>
  );
}
