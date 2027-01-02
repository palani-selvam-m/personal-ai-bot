import { useEffect } from "react";
import Button from "../../shared/components/Button.jsx";
import { AlertIcon, CheckIcon, GearIcon, PlugIcon } from "../../shared/components/Icons.jsx";
import Loader from "../../shared/components/Loader.jsx";
import { APPS, STATES, accountOf, nameOf, problemOf } from "./apps.js";
import { useSignIn } from "./useSignIn.jsx";
import "./connections.css";

const ICONS = { connected: CheckIcon, disconnected: PlugIcon, not_configured: GearIcon };

function Source({ item, me, connections }) {
  const { join, leave, leaveText, details } = useSignIn({ item, me, connections });
  const { Logo } = APPS[item.name];
  const Icon = ICONS[item.status] ?? AlertIcon;
  const name = nameOf(item.name, me);
  return (
    <section className="card source" aria-label={name}>
      <header>
        <span className="source-logo"><Logo /></span>
        <div className="source-title">
          <h2>{name} <span className={`badge ${item.status}`}><Icon /> {STATES[item.status]}</span></h2>
          <p>{problemOf(item, me) || accountOf(item, me)}</p>
        </div>
        {connections.data.editable && (
          <>
            {join && <Button className="primary" aria-label={`Connect ${name}`} onClick={join}><PlugIcon /> Connect</Button>}
            {leave && <Button className="link danger" aria-label={`${leaveText}: ${name}`} onClick={leave}>{leaveText}</Button>}
            {details && <div className="source-more">{details}</div>}
          </>
        )}
      </header>
    </section>
  );
}

// A step of the first sign-in: the sign-ins only. What Autobot may do is chosen later, on the Connections page.
export default function ConnectStep({ me, connections }) {
  const { data, error, load } = connections;
  useEffect(() => {
    if (data) load(); // a sign-in may have finished while another page was open
  }, []);
  return (
    <div className="sources-step">
      {error && <p className="notice error" role="alert">{error}</p>}
      {!data && !error && <Loader label="Loading" cards={3} />}
      {data && !data.editable && <p className="notice">Connections can’t be changed from here. Contact your administrator.</p>}
      {data && Object.keys(APPS).map((app) => {
        const item = data.items.find((i) => i.name === app);
        return item && <Source key={app} item={item} me={me} connections={connections} />;
      })}
    </div>
  );
}
