import { useState } from "react";
import { BackIcon } from "../../shared/components/Icons.jsx";
import Loader from "../../shared/components/Loader.jsx";
import PageLink from "../../shared/components/PageLink.jsx";
import Tabs from "../../shared/components/Tabs.jsx";
import BotsCard from "./BotsCard.jsx";
import Dashboard from "./Dashboard.jsx";
import { DETAILS, Detail } from "./Details.jsx";
import Entries from "./Entries.jsx";
import { RANGES } from "./figures.js";
import { useDashboard } from "./useDashboard.js";
import { clock, count } from "./words.js";
import "./activity.css";

const SIGN_INS = "sign-ins";

// What the app did, for how long and at what cost. The server decides who may open it.
// `view`: the details that are open, from the address, or nothing for the dashboard.
export default function Activity({ view, go, bots }) {
  const [wanted, setWanted] = useState("24h");
  const { data, range, changing, error } = useDashboard(wanted);
  const [part, setPart] = useState(null); // the hour or day that was clicked
  const [person, setPerson] = useState("");

  function open(next) {
    // From the dashboard a card shows everything; only a click on a bar or a name narrows it.
    setPart(null);
    setPerson("");
    go(next);
  }
  const openPart = (name, row) => { open(`activity/${name}`); setPart(row); };
  const openPerson = (p) => { open("activity/requests"); setPerson(p.user_id); };
  const choose = (next) => { setPart(null); setWanted(next); };

  const words = RANGES[wanted];
  return (
    <main className="canvas" key={view}>
      <div className="canvas-inner dash">
        {view && <PageLink to="activity" go={open} className="link back"><BackIcon /> Back to the dashboard</PageLink>}
        <div className="page-title">
          <div>
            {view && <h2>{DETAILS[view]?.[0] ?? "Sign-ins & connections"}</h2>}
            <p>{view === "hours" ? "The last 7 days" : words.last}{!view && `, compared with ${words.before}`}</p>
          </div>
          <div className="dash-tools">
            {data && !error && <span className="live" title={`Updated at ${clock(data.at)}. New requests show up by themselves.`}>Live</span>}
            {view !== "hours" && (
              <Tabs label="Time range" value={wanted} onChange={choose} items={Object.entries(RANGES).map(([key, r]) => [key, r.name])} />
            )}
          </div>
        </div>
        {error && <p className="notice error" role="alert">{error}</p>}
        {!data && !error && <Loader label="Loading" cards={3} />}
        {data?.lost > 0 && (
          <p className="notice">{count(data.lost)} entries were lost since the app started, because the database could not be used.</p>
        )}
        {bots?.paused && !view && <BotsCard state={bots} />}
        {data && (
          <div className="dash-body" aria-busy={changing}>
            {!view && <Dashboard {...{ data, range }} go={open} onPart={openPart} onPerson={openPerson} />}
            {DETAILS[view] && (
              <Detail name={view} {...{ data, range, part, person }} onPart={setPart} onPerson={setPerson} onOpenPerson={openPerson} />
            )}
            {view === SIGN_INS && <Entries events path={`/activity/events?since=${encodeURIComponent(data.since)}`} />}
          </div>
        )}
        {!view && data && (
          <>
            {!bots?.paused && <BotsCard state={bots} />}
            <p className="dash-end muted">
              It never shows what was asked or answered.{" "}
              <PageLink to={`activity/${SIGN_INS}`} go={open} className="link">See sign-ins &amp; connections</PageLink>
            </p>
          </>
        )}
      </div>
    </main>
  );
}
