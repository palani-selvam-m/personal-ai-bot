import { useState } from "react";
import Loader from "../../shared/components/Loader.jsx";
import PageLink from "../../shared/components/PageLink.jsx";
import Past from "../../shared/components/Past.jsx";
import Tabs from "../../shared/components/Tabs.jsx";
import Followup from "../jobs/Followup.jsx";
import RunningCard from "./RunningCard.jsx";
import "./progress.css";

const OVER = ["done", "failed", "cancelled"];
const KINDS = [
  ["watch", "Watching"],
  ["colleague", "Waiting for a colleague"],
  ["ask", "Asked in Teams"],
  ["poll", "Regular checks"],
];

// Whatever goes on without the user: what it waits for, when it is looked at again, and what
// came of it. What needs their click is in the Action Center instead.
export default function Progress({ go, jobs, requests, onOpenChat }) {
  const [tab, setTab] = useState("all");
  const [failed, setFailed] = useState("");
  const of = (kind) => jobs.items.filter((j) => kind === "all" || j.kind === kind || (kind === "colleague" && ["chain", "notice"].includes(j.kind)) || (kind === "poll" && j.kind === "schedule"));
  const isRunning = (j) => j.status === "running";
  const running = of(tab).filter(isRunning);
  const over = of(tab).filter((j) => OVER.includes(j.status));
  const fresh = over.filter((j) => j.unseen);
  const old = over.filter((j) => !j.unseen);
  const drafts = tab === "all" ? (requests.data?.pending ?? []).filter((r) => r.status === "drafting") : [];
  const toStart = jobs.items.filter((j) => j.status === "waiting").length;

  const openChat = (id) =>
    onOpenChat(id).then(() => setFailed(""), (e) => setFailed(e.message));
  const list = (some) => (
    <ul className="follows">
      {some.map((j) => (
        <Followup key={j.id} job={j} onChange={jobs.refresh} onOpenChat={openChat} />
      ))}
    </ul>
  );

  return (
    <main className="canvas">
      <div className="canvas-inner">
        <div className="page-title">
          <div>
            <h1>In Progress</h1>
            <p>What your assistant is working on or waiting for. Nothing here needs you.</p>
          </div>
          <PageLink to="actions" go={go} className="button">← Action Center</PageLink>
        </div>
        <Tabs label="Show" value={tab} onChange={setTab} items={[
          ["all", `All (${of("all").filter(isRunning).length})`],
          ...KINDS.map(([kind, label]) => [kind, `${label} (${of(kind).filter(isRunning).length})`]),
        ]} />

        {[failed, jobs.error].filter(Boolean).map((text) => (
          <p key={text} className="notice error" role="alert">{text}</p>
        ))}
        {jobs.problem && <p className="notice">{jobs.problem}</p>}
        {toStart > 0 && (
          <p className="notice">
            {toStart === 1 ? "One follow-up has" : `${toStart} follow-ups have`} not started yet.{" "}
            <PageLink to="actions" go={go} className="link">Confirm in the Action Center →</PageLink>
          </p>
        )}
        {!jobs.loaded && <Loader label="Looking for what is running" cards={2} />}

        {fresh.length > 0 && (
          <section className="card stack fresh">
            <h2>New results</h2>
            {list(fresh)}
          </section>
        )}
        {running.map((j) => (
          <RunningCard key={j.id} job={j} onChange={jobs.refresh} onOpenChat={openChat} />
        ))}
        {drafts.length > 0 && (
          <section className="card stack">
            <h2>Your assistant is working for others</h2>
            <ul className="follows">
              {drafts.map((r) => (
                <li key={r.id} className="drafting">
                  <span><span className="dot running" /> Writing a draft reply for <strong>{r.from}</strong></span>
                  <PageLink to="actions" go={go} className="link">Open in the Action Center →</PageLink>
                </li>
              ))}
            </ul>
          </section>
        )}
        {jobs.loaded && !running.length && !fresh.length && !drafts.length && (
          <div className="card nothing">
            <strong>Nothing is running.</strong>
            <p className="muted">
              Ask in the chat, for example: “Tell me when this task moves to Pending Review”, or
              “Check every hour until tonight whether the client replied”. It appears here once you confirm it.
            </p>
          </div>
        )}
        {jobs.loaded && <Past title="Finished" count={old.length}>{list(old)}</Past>}
      </div>
    </main>
  );
}
