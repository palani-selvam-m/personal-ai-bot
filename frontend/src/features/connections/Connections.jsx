import { useEffect, useState } from "react";
import ErpCard from "./ErpCard.jsx";
import GmailCard from "./GmailCard.jsx";
import MailCard from "./MailCard.jsx";
import TeamsCard from "./TeamsCard.jsx";
import ToolsModal from "./ToolsModal.jsx";
import Button from "../../shared/components/Button.jsx";
import {
  AlertIcon,
  CheckIcon,
  ErpLogo,
  GearIcon,
  GmailLogo,
  OutlookLogo,
  PlugIcon,
  RetryIcon,
  TeamsLogo,
} from "../../shared/components/Icons.jsx";
import Loader from "../../shared/components/Loader.jsx";
import "./connections.css";

const SOURCES = {
  gmail: { name: "Gmail", about: "Client mail and threads", Logo: GmailLogo, Card: GmailCard },
  outlook: { name: "Outlook", about: "Office mail", Logo: OutlookLogo, Card: MailCard },
  erp: { name: "ERP", about: "Projects and tasks", Logo: ErpLogo, Card: ErpCard },
  teams: { name: "Microsoft Teams", about: "Chats, mentions and follow-ups", Logo: TeamsLogo, Card: TeamsCard },
};

const BADGES = {
  connected: { label: "Connected", Icon: CheckIcon },
  disconnected: { label: "Not connected", Icon: PlugIcon },
  not_configured: { label: "Set up needed", Icon: GearIcon },
  broken: { label: "Reconnect", Icon: AlertIcon },
  error: { label: "Error", Icon: AlertIcon },
};

function subtitle(item, about, me) {
  if (item.status === "broken") return "The sign-in has stopped working, so your assistant cannot read this. Connect it again.";
  if (item.status === "error") return item.detail || "It could not be reached.";
  if (item.name === "erp" && me.employee_id)
    return <>Bound to Employee ID <strong>{me.employee_id}</strong> • You see what your ERP role allows</>;
  if (item.name !== "erp" && item.detail) return <>Signed in as <strong>{item.detail}</strong></>;
  return item.detail || about;
}

// `compact`: as a step of the sign-in, without a title of its own.
export default function Connections({ me, connections, compact = false }) {
  const { data, error, load, run } = connections;
  const [tools, setTools] = useState(""); // the source whose tools are shown

  // A sign-in may have finished while another page was open.
  useEffect(() => {
    if (data) load();
  }, []);

  const refresh = (
    <Button onClick={() => run(async () => {})}>
      <RetryIcon /> Sync all connectors
    </Button>
  );
  const items = data?.items ?? [];
  const shown = items.find((i) => i.name === tools);

  const list = (
    <>
      {error && <p className="notice error" role="alert">{error}</p>}
      {!data && !error && <Loader label="Checking your sources" cards={3} />}
      {data && !data.editable && (
        <p className="notice">Change connections on the computer running the app.</p>
      )}
      {items.map((item) => {
        const { about, Logo, ...source } = SOURCES[item.name];
        // With sign-in on, the Google client is set for everyone, so it is not entered here.
        const Card = item.name === "gmail" && me.enabled ? MailCard : source.Card;
        const name = item.name === "erp" && me.company ? `${me.company} ERP` : source.name;
        const verified = item.name === "erp" && me.employee_id && item.status === "connected";
        const badge = BADGES[item.status];
        const allowed = item.tools.filter((t) => t.allowed).length;
        const canChoose = data.editable && !data.open && item.name === "erp" && item.status !== "not_configured" &&
          (item.signed_in || item.status === "connected");
        return (
          <section key={item.name} className="card source" aria-label={name}>
            <header>
              <span className={`source-logo ${item.name}`}><Logo /></span>
              <div className="source-title">
                <h2>
                  {name}
                  <span className={`badge ${item.status}`}>
                    <badge.Icon /> {verified ? "Employee Verified" : badge.label}
                  </span>
                </h2>
                <p>{subtitle(item, about, me)}</p>
              </div>
              {canChoose ? (
                <button className={item.status === "connected" && !compact ? "primary" : ""}
                  onClick={() => setTools(item.name)}>
                  Configure Tools{item.tools.length > 0 && ` (${allowed} of ${item.tools.length})`}
                </button>
              ) : (
                item.tools.length > 0 && (
                  <button onClick={() => setTools(item.name)}>
                    Tools ({allowed} of {item.tools.length})
                  </button>
                )
              )}
            </header>
            {data.editable && (
              <div className="source-body">
                <Card
                  me={me}
                  email={me.email}
                  source={item.name}
                  name={name}
                  status={item.status}
                  tools={item.tools}
                  open={data.open}
                  signedIn={item.signed_in}
                  savedUrl={data.erp_url}
                  run={run}
                  reload={load}
                />
              </div>
            )}
          </section>
        );
      })}
      {shown && (
        <ToolsModal
          title={`Tools: ${SOURCES[shown.name].name}`}
          tools={shown.tools}
          editable={shown.name === "erp" && data.editable && !data.open}
          run={run}
          onClose={() => setTools("")}
        />
      )}
    </>
  );

  if (compact) {
    return (
      <div className="sources-step">
        {list}
        <div className="end">{refresh}</div>
      </div>
    );
  }
  return (
    <main className="canvas">
      <div className="canvas-inner">
        <div className="page-title">
          <div>
            <h1>Connected Sources &amp; Tool Scopes</h1>
            <p>Manage your own accounts, and see exactly what the assistant may {data?.open ? "use" : "look up"} in each.</p>
          </div>
          {refresh}
        </div>
        {list}
        {me.enabled && (
          <p className="muted">
            Sign-ins, connections and use of the assistant (times, tokens and cost) are recorded.
            Everyone who may open Monitoring &amp; Metrics can see them, but never what you ask or get back.
          </p>
        )}
      </div>
    </main>
  );
}
