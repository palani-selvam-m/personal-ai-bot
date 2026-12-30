import { useRef, useState } from "react";
import { apiPut } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
import Loader from "../../shared/components/Loader.jsx";
import PageLink from "../../shared/components/PageLink.jsx";
import Past from "../../shared/components/Past.jsx";
import Tabs from "../../shared/components/Tabs.jsx";
import ActionCard, { ActionLine } from "../actions/ActionCard.jsx";
import JobCard from "../jobs/JobCard.jsx";
import Exchange from "../requests/Exchange.jsx";
import Notice from "../requests/Notice.jsx";
import Question from "../requests/Question.jsx";
import { CHOICES, NAMES, OUTCOMES } from "../requests/names.js";
import { useOnce } from "../../shared/utils/useOnce.js";
import "./actionCenter.css";

const AT_ONCE = 20; // one card can confirm this many at most

// One card per chat, so that each can lead back to where it was suggested.
function cardsOf(actions) {
  const chats = new Map();
  for (const action of actions) {
    const key = action.conversation_id;
    chats.set(key, [...(chats.get(key) ?? []), action.id]);
  }
  return [...chats].flatMap(([chat, ids]) =>
    Array.from({ length: Math.ceil(ids.length / AT_ONCE) }, (_, i) => ({
      chat,
      ids: ids.slice(i * AT_ONCE, (i + 1) * AT_ONCE),
    })),
  );
}

function Choice({ request, choice, run }) {
  const [save, saving] = useOnce((e) => {
    const body = { request, choice: e.target.value };
    return run(() => apiPut("/requests/sharing", body));
  });
  return (
    <label className="choice">
      {NAMES[request] || request}
      <span className="chosen">
        {saving && <span className="spinner" role="status" aria-label="Saving" />}
        <select value={choice} disabled={saving} onChange={save}>
          {Object.entries(CHOICES).map(([value, label]) => (
            <option key={value} value={value}>{label}</option>
          ))}
        </select>
      </span>
    </label>
  );
}

function Sharing({ sharing, run }) {
  return (
    <section className="card stack">
      <div>
        <h2>Privacy boundaries</h2>
        <p className="muted">
          What your assistant may tell the people above you on the team chart. “Always share” answers
          at once, without asking you. If they ask through your lead, your lead sees it too. Your memory and your chats with the assistant are never used.
        </p>
      </div>
      {Object.entries(sharing).map(([request, choice]) => (
        <Choice key={request} request={request} choice={choice} run={run} />
      ))}
    </section>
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
export default function ActionCenter({ go, actions, version, onAction, jobs, requests, onOpenChat }) {
  const [tab, setTab] = useState("all");
  const [failed, setFailed] = useState("");
  const [done, setDone] = useState("");
  const [opened, setOpened] = useState(null); // a line of "Who asked about you"
  const seen = useRef(new Set()); // decided here just now: they stay, so that the result is seen

  const waitingActions = actions.items.filter((a) => a.status === "waiting");
  waitingActions.forEach((a) => seen.current.add(a.id));
  const cards = cardsOf(actions.items.filter((a) => seen.current.has(a.id)));
  const decided = actions.items.filter((a) => a.status !== "waiting" && !seen.current.has(a.id));
  const waitingJobs = jobs.items.filter((j) => j.status === "waiting");
  waitingJobs.forEach((j) => seen.current.add(j.id));
  const jobCards = jobs.items.filter(
    (j) => seen.current.has(j.id) && !["dismissed", "expired"].includes(j.status),
  );
  const { data } = requests;
  const pending = data?.pending ?? [];
  const all = waitingActions.length + pending.length + waitingJobs.length;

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
  const problems = [failed, actions.error, jobs.error, requests.error].filter(Boolean);
  const loading = !(actions.loaded && jobs.loaded && requests.loaded);
  const nothing = !loading && {
    all: all === 0 && !cards.length && !jobCards.length,
    actions: !cards.length,
    questions: !pending.length,
    jobs: !jobCards.length,
  }[tab];

  return (
    <main className="canvas">
      <div className="canvas-inner">
        <div className="page-title">
          <div>
            <h1>Action Center &amp; Requests</h1>
            <p>Everything waiting for your explicit confirmation: ERP changes, colleague questions and follow-ups to start.</p>
          </div>
          <PageLink to="chat" go={go} className="button">← Back to Chat</PageLink>
        </div>
        <Tabs label="Show" value={tab} onChange={setTab} items={[
          ["all", `All Waiting (${all})`],
          ["actions", `ERP Approvals (${waitingActions.length})`],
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
        {shows("jobs") && jobCards.map((j) => (
          <JobCard key={j.id} job={j} onChange={jobs.refresh}
            extra={j.status === "waiting" ? toChat(j.conversation_id) : (
              <PageLink to="progress" go={go} className="link brand">See In Progress →</PageLink>
            )} />
        ))}

        {shows("questions") && data?.configured && <Sharing sharing={data.sharing} run={run} />}
        {data && !data.configured && shows("questions") && (
          <p className="notice">Questions between people need the database, which is not set up.</p>
        )}

        {shows("actions") && (
          <Past title="Decided changes" count={decided.length}>
            <ul className="follows">
              {decided.map((a) => (
                <li key={a.id} className="action">
                  <ActionLine action={a}>
                    {a.result && <span className={`result ${a.status}`}>{a.result}</span>}
                    <span className="muted">
                      {new Date(a.decided_at ?? a.created_at).toLocaleString()}
                    </span>
                  </ActionLine>
                </li>
              ))}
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
