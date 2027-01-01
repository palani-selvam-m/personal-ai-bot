import { useEffect, useState } from "react";
import Button from "../../shared/components/Button.jsx";
import { RetryIcon } from "../../shared/components/Icons.jsx";
import Loader from "../../shared/components/Loader.jsx";
import Tabs from "../../shared/components/Tabs.jsx";
import { apiGet } from "../../shared/api/client.js";
import BotsCard from "./BotsCard.jsx";
import Entries from "./Entries.jsx";
import Overview from "./Overview.jsx";
import { KINDS, STATUS } from "./words.js";
import "./activity.css";

// What the app did, for how long and at what cost. The server decides who may open it.
export default function Activity({ bots }) {
  const [tab, setTab] = useState("overview");
  const [days, setDays] = useState(7);
  const [overview, setOverview] = useState(null);
  const [error, setError] = useState("");
  const [person, setPerson] = useState("");
  const [kind, setKind] = useState("");
  const [status, setStatus] = useState("");
  const [version, setVersion] = useState(0);

  const load = () =>
    apiGet(`/activity/overview?days=${days}`).then(
      (d) => { setOverview(d); setError(""); },
      (e) => setError(e.message),
    );
  useEffect(() => {
    let shown = true;
    setOverview(null);
    apiGet(`/activity/overview?days=${days}`).then(
      (d) => { if (shown) { setOverview(d); setError(""); } },
      (e) => shown && setError(e.message),
    );
    return () => { shown = false; };
  }, [days]);

  const people = overview?.people ?? [];
  const wanted = `days=${days}&kind=${kind}&status=${status}${person ? `&person=${person}` : ""}`;
  return (
    <main className="canvas">
      <div className="canvas-inner wide">
        <div className="page-title">
          <div>
            <h1>Monitoring &amp; Metrics</h1>
            <p>What the app did, how long it took and what it cost. Never what was asked or answered.</p>
          </div>
          <Button onClick={async () => { setVersion((n) => n + 1); await load(); }}><RetryIcon /> Refresh</Button>
        </div>
        <BotsCard state={bots} />
        <Tabs label="Show" value={tab} onChange={setTab}
          items={[["overview", "Overview"], ["requests", "Requests"], ["events", "Sign-ins & connections"]]} />
        <div className="filters">
          <label>Time
            <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
              <option value={1}>Last 24 hours</option>
              <option value={7}>Last 7 days</option>
              <option value={30}>Last 30 days</option>
            </select>
          </label>
          {tab === "requests" && (
            <>
              <label>Person
                <select value={person} onChange={(e) => setPerson(e.target.value)}>
                  <option value="">Everyone</option>
                  {people.map((p) => <option key={p.user_id} value={p.user_id}>{p.person || "Local user"}</option>)}
                </select>
              </label>
              <label>Kind
                <select value={kind} onChange={(e) => setKind(e.target.value)}>
                  <option value="">All</option>
                  {Object.entries(KINDS).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
                </select>
              </label>
              <label>Result
                <select value={status} onChange={(e) => setStatus(e.target.value)}>
                  <option value="">All</option>
                  {Object.entries(STATUS).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
                </select>
              </label>
            </>
          )}
        </div>
        {error && <p className="notice error" role="alert">{error}</p>}
        {tab === "overview" && !overview && !error && <Loader label="Adding it up" cards={3} />}
        {tab === "overview" && overview && (
          <Overview data={overview} onPerson={(p) => { setPerson(p.user_id); setTab("requests"); }} />
        )}
        {tab === "requests" && <Entries key="requests" path={`/activity/requests?${wanted}`} version={version} />}
        {tab === "events" && <Entries key="events" events path={`/activity/events?days=${days}`} version={version} />}
      </div>
    </main>
  );
}
