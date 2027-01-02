import { useEffect, useState } from "react";
import { apiGet, apiPut } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
import { confirm } from "../../shared/components/Confirm.jsx";
import Edge from "../../shared/components/Edge.jsx";
import { AlertIcon, BackIcon, BellIcon, UnplugIcon } from "../../shared/components/Icons.jsx";
import Loader from "../../shared/components/Loader.jsx";
import { useOnce } from "../../shared/utils/useOnce.js";
import { APPS, LEVELS, SHARING, STATES, accountOf, isUsable, nameOf, needsLook, problemOf } from "./apps.js";
import { useSignIn } from "./useSignIn.jsx";
import "../../shared/components/mailbox.css";
import "./connections.css";

// "Asha (Team Lead) and Karin (PM)"
const people = (list) => new Intl.ListFormat("en").format(list.map((p) => `${p.name} (${p.role})`));

// One of several, each with what it means. Buttons, because the arrow keys of a radio would save at every step.
function Choice({ title, options, value, onChoose, children }) {
  const [picked, setPicked] = useState("");
  const [choose, saving] = useOnce(async (next) => {
    setPicked(next);
    await onChoose(next);
    setPicked("");
  });
  const now = picked || value;
  return (
    <section>
      <h3>{title} {saving && <span className="spinner" role="status" aria-label="Saving" />}</h3>
      <div className="connection-choice" role="group" aria-label={title}>
        {options.map(([key, name, about]) => (
          <button key={key} type="button" aria-pressed={now === key} disabled={saving}
            onClick={() => now !== key && choose(key)}>
            <i /><span><b>{name}</b><small>{about}</small></span>
          </button>
        ))}
      </div>
      {children}
    </section>
  );
}

// One app: its sign-in and notifications in the bar, and below what the bot may do and what others get from it.
function App({ item, me, connections, channel, rules, sharing, sameAsGmail, onToGmail, save, reloadRules, refreshSharing,
  refreshArrivals, say, onBack }) {
  const app = item.name;
  const { Logo, about, what, can, levels, shares, told, risk } = APPS[app];
  const { join, leave, leaveText, waiting, details } = useSignIn({ item, me, connections });
  const { editable } = connections.data;
  const name = nameOf(app, me);
  const usable = isUsable(item);
  const problem = problemOf(item, me);
  const level = rules?.levels[app];
  const expired = item.status === "broken";

  async function turnBell() {
    const on = !channel.on;
    if (on && risk && !(await confirm({ title: `Turn on ${name} notifications?`, text: risk, action: "Turn on" }))) return;
    await save(() => apiPut("/arrivals/settings", { channel: app, on }), refreshArrivals,
      `Notifications turned ${on ? "on" : "off"}`);
  }
  async function end() {
    if (await leave()) say({ text: app === "erp" ? `Signed out of ${name}` : `${name} disconnected` });
  }

  function begin() {
    say(null);
    return join();
  }

  return (
    <div className="mail-pane with-bar connection-pane">
      <div className="mail-bar">
        <button type="button" className="icon-button plain mail-back" onClick={onBack} aria-label="Back to the list"
          title="Back to the list"><BackIcon /></button>
        <span className={`connection-state ${item.status}`}>{waiting ? "Waiting for your sign-in" : STATES[item.status]}</span>
        {usable && channel && (
          <Button className="mail-switch" role="switch" aria-checked={channel.on} aria-label={`Notifications from ${name}`}
            title={`Notifications are ${channel.on ? "on" : "off"}`} onClick={turnBell}>
            <BellIcon /><span>Notifications</span><i />
          </Button>
        )}
        {editable && join && (
          <Button className="primary" aria-label={`${expired ? "Reconnect" : "Connect"} ${name}`} onClick={begin}>
            {expired ? "Reconnect" : "Connect"}
          </Button>
        )}
        {editable && leave && (
          <Button className="icon-button plain" aria-label={`${leaveText}: ${name}`}
            title={leaveText} onClick={end}><UnplugIcon /></Button>
        )}
      </div>
      <article>
        <header>
          <span className="source-logo"><Logo /></span>
          <div><h2>{name}</h2><p>{usable || expired ? accountOf(item, me) : about}</p></div>
        </header>
        {problem && <p className="notice with-icon" role="status"><AlertIcon /> <span>{problem}</span></p>}
        {usable && channel?.on && channel.problem && (
          <p className="notice with-icon" role="status"><AlertIcon /> <span>{channel.problem}</span></p>
        )}
        {item.status === "disconnected" && !waiting && (
          <section>
            <h3>Once connected, Autobot can</h3>
            <ul>{can.map((text) => <li key={text}>{text}</li>)}</ul>
            {levels && rules?.configured && <p>You choose below what it may do as soon as it is connected.</p>}
          </section>
        )}
        {editable && details && <div className="connection-details">{details}</div>}

        {usable && level && levels && (
          <Choice title="What Autobot can do" value={level}
            options={Object.entries(LEVELS).map(([key, text]) => [key, text, levels[key]])}
            onChoose={(next) => save(() => apiPut("/access", { connector: app, level: next }), reloadRules)}>
            {item.only_reads && (
              <p>
                You connected Gmail before Autobot could send email, so it can only read for now. Disconnect and
                connect once to change that.
              </p>
            )}
            {level === "some" && <p>When Autobot follows a playbook, every change still needs your approval.</p>}
          </Choice>
        )}
        {usable && !levels && (
          <section>
            <h3>What Autobot can do</h3>
            <p>Read your {what}. It can’t send, change or delete anything there.</p>
          </section>
        )}
        {usable && sharing && (sameAsGmail ? (
          <section>
            <h3>When someone above you asks about your {what}</h3>
            <p>
              Same as for Gmail: {SHARING[sharing[shares]][0]}.{" "}
              <button type="button" className="link" onClick={onToGmail}>Change it there</button>
            </p>
          </section>
        ) : (
          <Choice title={`When someone above you asks about your ${what}`} value={sharing[shares]}
            options={Object.entries(SHARING).map(([key, [text, meaning]]) => [key, text, meaning])}
            onChoose={(next) => save(() => apiPut("/requests/sharing", { request: shares, choice: next }), refreshSharing)}>
            {rules && (
              <p>
                {rules.asking.length > 0
                  ? `${people(rules.asking)} can ask your Autobot questions, but never have it send or change something for you.`
                  : "Nobody is above you on the team chart, so nobody can ask your Autobot yet."}{" "}
                Your private chats with Autobot are never shared.
              </p>
            )}
          </Choice>
        ))}
        {usable && channel && told && <p>Notifications tell you about {told}.</p>}
      </article>
    </div>
  );
}

// The connected apps, like a mailbox: a list of them, and the one that is open.
export default function Connections({ me, connections, requests, arrivals }) {
  const { data, error, load, run } = connections;
  const [rules, setRules] = useState(null);
  const [failed, setFailed] = useState("");
  const [chosen, setChosen] = useState("");
  const [detail, setDetail] = useState(false); // whether a phone shows the app instead of the list
  const [last, setLast] = useState(null); // what the latest click led to

  const loadRules = () =>
    apiGet("/access").then((found) => {
      setRules(found);
      setFailed("");
    }, (e) => setFailed(e.message));
  useEffect(() => {
    if (data) load(); // a sign-in may have finished while another page was open
    loadRules();
  }, []);
  useEffect(() => {
    arrivals.refresh(); // an account may have been connected or disconnected
  }, [data]);

  async function save(change, reload, text = "Saved") {
    setLast(null);
    try {
      await change();
      await reload();
      setLast({ text });
    } catch (e) {
      await reload();
      setLast({ text: e.message, bad: true });
    }
  }

  const problem = error || failed;
  const loading = !problem && !(data && rules); // both are shown at once, so that nothing moves
  const items = Object.keys(APPS).flatMap((app) => data?.items.find((i) => i.name === app) ?? []);
  const groups = [
    ["Needs your attention", items.filter(needsLook)],
    ["Connected", items.filter((i) => i.status === "connected")],
    ["Not connected", items.filter((i) => ["disconnected", "not_configured"].includes(i.status))],
  ].filter(([, group]) => group.length);
  const current = items.find((i) => i.name === chosen) ?? groups[0]?.[1][0];
  // What is open stays open when it moves to another group.
  useEffect(() => {
    if (current && !loading && !chosen) setChosen(current.name);
  });

  const channels = arrivals.data?.channels ?? {};
  const levelOf = ({ name, only_reads }) =>
    !APPS[name].levels || only_reads || (rules && !rules.configured) ? LEVELS.look : LEVELS[rules?.levels[name]] ?? STATES.connected;
  function open(app) {
    setChosen(app);
    setDetail(true);
    setLast(null);
  }

  return (
    <main className={`mail${detail && current ? " at-item" : ""}`}>
      <header>
        <p role="status" className={last?.bad ? "bad" : last ? "ok" : ""}>
          {last ? <>{!last.bad && "✓ "}{last.text}</> : "Choose what Autobot can do in each app. Only you can change this."}
        </p>
      </header>
      {problem && (
        <div className="notice error mail-offline" role="alert">
          <span>{problem}</span>
          <Button onClick={() => Promise.all([run(() => {}), loadRules()])}>Try again</Button>
        </div>
      )}
      {data && !data.editable && <p className="notice">Connections can’t be changed from here. Contact your administrator.</p>}
      {rules && !rules.configured && (
        <p className="notice">Autobot can only look things up, because the database isn’t set up yet. Contact your administrator.</p>
      )}
      {(loading || current) && (
        <div className="mail-box">
          {loading ? <div className="mail-none"><Loader label="Loading" /></div> : (
            <>
              <div className="mail-list">
                <div>
                  {groups.map(([title, group]) => (
                    <section key={title} aria-label={title}>
                      <h2>{title}</h2>
                      {group.map((item) => {
                        const { Logo, about } = APPS[item.name];
                        const { status } = item;
                        return (
                          <button key={item.name} className="mail-row connection-row" aria-current={item === current || undefined}
                            onClick={() => open(item.name)}>
                            <i className="source-logo"><Logo /></i>
                            <span>
                              <b>{nameOf(item.name, me)}</b>
                              <span className={needsLook(item) ? "warn" : ""}>
                                {status === "connected" ? levelOf(item) : status === "disconnected" ? about : STATES[status]}
                              </span>
                            </span>
                            {isUsable(item) && channels[item.name]?.on && (
                              <em role="img" aria-label="Notifications are on" title="Notifications are on"><BellIcon /></em>
                            )}
                          </button>
                        );
                      })}
                    </section>
                  ))}
                </div>
                {me.enabled && (
                  <p className="connection-note">
                    Sign-ins, connections and use of Autobot (times, tokens and cost) are recorded. Everyone who may open
                    Monitoring &amp; Metrics can see them, but never what you ask or get back.
                  </p>
                )}
              </div>
              <Edge name="mail-list" label="Width of the list" least={220} most={560} normal={340} share={0.55} />
              <App
                key={current.name}
                item={current}
                me={me}
                connections={connections}
                channel={channels[current.name]}
                rules={rules}
                sharing={(requests.data?.configured && requests.data.sharing) || null}
                sameAsGmail={current.name === "outlook" && isUsable(items.find((i) => i.name === "gmail"))}
                onToGmail={() => open("gmail")}
                save={save}
                reloadRules={loadRules}
                refreshSharing={requests.refresh}
                refreshArrivals={arrivals.refresh}
                say={setLast}
                onBack={() => setDetail(false)}
              />
            </>
          )}
        </div>
      )}
    </main>
  );
}
