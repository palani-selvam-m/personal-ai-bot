import { useEffect, useState } from "react";
import Announce from "./Announce.jsx";
import ErpCard from "./ErpCard.jsx";
import GmailCard from "./GmailCard.jsx";
import MailCard from "./MailCard.jsx";
import Rules from "./Rules.jsx";
import TeamsCard from "./TeamsCard.jsx";
import { apiGet } from "../../shared/api/client.js";
import {
  AlertIcon,
  CheckIcon,
  ErpLogo,
  GearIcon,
  GmailLogo,
  OutlookLogo,
  PlugIcon,
  TeamsLogo,
} from "../../shared/components/Icons.jsx";
import Loader from "../../shared/components/Loader.jsx";
import "./connections.css";

// In the order they are shown.
const SOURCES = {
  teams: { name: "Microsoft Teams", about: "Your chats and groups", Logo: TeamsLogo, Card: TeamsCard },
  erp: { name: "ERP", about: "Your projects and tasks", Logo: ErpLogo, Card: ErpCard },
  gmail: { name: "Gmail", about: "Your email", Logo: GmailLogo, Card: GmailCard },
  outlook: { name: "Outlook", about: "Your office email", Logo: OutlookLogo, Card: MailCard },
};

const BADGES = {
  connected: { label: "Connected", Icon: CheckIcon },
  disconnected: { label: "Not connected", Icon: PlugIcon },
  not_configured: { label: "Setup required", Icon: GearIcon },
  broken: { label: "Reconnect required", Icon: AlertIcon },
  error: { label: "Error", Icon: AlertIcon },
};

function subtitle({ status, name, detail }, label, about, me) {
  if (status === "broken") return "Your sign-in has expired. Reconnect to continue.";
  if (status === "error") return detail || "It could not be reached.";
  if (status === "not_configured" && name !== "erp" && name !== "teams" && me.enabled)
    return `${label} sign-in is not set up yet. Ask the person running the app.`;
  if (name === "erp" && me.employee_id) return <>Signed in as employee <strong>{me.employee_id}</strong></>;
  if (name !== "erp" && detail) return <>Signed in as <strong>{detail}</strong></>;
  return detail || about;
}

// "Asha (Team Lead) and Karin (PM)"
const people = (list) => new Intl.ListFormat("en").format(list.map((p) => `${p.name} (${p.role})`));

// Each app with its sign-in, what the bot may do with it and what others get from it.
// `compact`: as a step of the sign-in, with the sign-ins only and without a title of its own.
export default function Connections({ me, connections, requests, arrivals, compact = false }) {
  const { data, error, load, run } = connections;
  const [rules, setRules] = useState(null);
  const [failed, setFailed] = useState("");

  const loadRules = () => apiGet("/access").then(setRules).catch((e) => setFailed(e.message));
  useEffect(() => {
    if (data) load(); // a sign-in may have finished while another page was open
    if (!compact) loadRules();
  }, []);
  useEffect(() => {
    arrivals?.refresh(); // an account may have been connected or disconnected
  }, [data]);

  async function save(change, reload) {
    setFailed("");
    try {
      await change();
    } catch (e) {
      setFailed(e.message);
    }
    await reload();
  }

  const items = Object.keys(SOURCES).flatMap((name) => data?.items.find((i) => i.name === name) ?? []);
  const usable = (name) => ["connected", "error"].includes(items.find((i) => i.name === name)?.status);
  const sharing = (requests?.data?.configured && requests.data.sharing) || null;
  const problem = error || failed;
  // Both are shown at once, so that nothing moves under the pointer.
  const loading = !problem && !(data && (compact || rules));

  const list = (
    <>
      {problem && <p className="notice error" role="alert">{problem}</p>}
      {loading && <Loader label="Loading" cards={3} />}
      {data && !data.editable && (
        <p className="notice">Change connections on the computer running the app.</p>
      )}
      {rules && !rules.configured && (
        <p className="notice">Autobot can only look things up, because the database is not set up.</p>
      )}
      {!loading && items.map((item) => {
        const { about, Logo, ...source } = SOURCES[item.name];
        // With sign-in on, the Google client is set for everyone, so it is not entered here.
        const Card = item.name === "gmail" && me.enabled ? MailCard : source.Card;
        const name = item.name === "erp" && me.company ? `${me.company} ERP` : source.name;
        const badge = BADGES[item.status];
        return (
          <section key={item.name} className="card source" aria-label={name}>
            <header>
              <span className={`source-logo ${item.name}`}><Logo /></span>
              <div className="source-title">
                <h2>
                  {name}
                  <span className={`badge ${item.status}`}><badge.Icon /> {badge.label}</span>
                </h2>
                <p>{subtitle(item, name, about, me)}</p>
              </div>
              {arrivals?.data?.channels[item.name] && usable(item.name) && (
                <Announce app={item.name} name={name} {...arrivals.data.channels[item.name]} save={save}
                  refresh={arrivals.refresh} />
              )}
              {data.editable && (
                <Card
                  me={me}
                  email={me.email}
                  source={item.name}
                  name={name}
                  status={item.status}
                  signedIn={item.signed_in}
                  savedUrl={data.erp_url}
                  run={run}
                  reload={load}
                />
              )}
            </header>
            {rules && usable(item.name) && (
              <Rules
                app={item.name}
                level={rules.levels[item.name]}
                sharing={sharing}
                sameAsGmail={item.name === "outlook" && usable("gmail")}
                onlyReads={item.only_reads}
                save={save}
                reload={loadRules}
                refresh={requests?.refresh}
              />
            )}
          </section>
        );
      })}
    </>
  );

  if (compact) return <div className="sources-step">{list}</div>;
  return (
    <main className="canvas">
      <div className="canvas-inner">
        <div className="page-title">
          <div>
            <h1>Connections</h1>
            <p>Connect your apps and choose what Autobot can do with each. Only you can change these settings.</p>
          </div>
        </div>
        {list}
        {rules?.configured && (
          <p className="muted">
            {sharing && (
              <>
                {rules.asking.length > 0
                  ? `${people(rules.asking)} can ask your Autobot questions, but never have it send or change something for you.`
                  : "Nobody is above you on the team chart, so nobody can ask your Autobot yet."}{" "}
                Your private chats with Autobot are never shared.{" "}
              </>
            )}
            When Autobot follows a playbook, every change needs your approval.
          </p>
        )}
        {me.enabled && (
          <p className="muted">
            Sign-ins, connections and use of Autobot (times, tokens and cost) are recorded.
            Everyone who may open Monitoring &amp; Metrics can see them, but never what you ask or get back.
          </p>
        )}
      </div>
    </main>
  );
}
