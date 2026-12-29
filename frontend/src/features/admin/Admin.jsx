import { useEffect, useState } from "react";
import {
  BotIcon,
  ChatIcon,
  CopyIcon,
  MoonIcon,
  SidebarIcon,
  SunIcon,
  TrashIcon,
} from "../../shared/components/Icons.jsx";
import { apiDelete, apiGet, apiPut } from "../../shared/api/client.js";
import { useSidebar, useTheme } from "../../shared/utils/useShell.js";

const EMPTY = { people: [], tops: [], links: {}, teams: [] };
const ROLES = { manager: "Manager", tl: "Team Lead", employee: "Member" };
const ROLE_BADGES = { manager: "disconnected", tl: "connected", employee: "" };

// Everyone under `email`, through every level, and `email` itself.
function branch(links, email) {
  const members = Object.keys(links).filter((member) => links[member] === email);
  return [email, ...members.flatMap((member) => branch(links, member))];
}

export default function Admin() {
  const [data, setData] = useState(EMPTY);
  const [error, setError] = useState("");
  const [over, setOver] = useState(null); // where a dragged person is: an email, or "" for the top
  const [picked, setPicked] = useState(""); // for placing by click, where dragging is not possible
  const [theme, toggleTheme] = useTheme();
  const [open, toggleSidebar] = useSidebar();

  const load = () => apiGet("/admin/chart").then(setData).catch((e) => setError(e.message));

  useEffect(() => {
    load();
  }, []);

  async function change(path, body) {
    setError("");
    try {
      await apiPut(path, body);
    } catch (e) {
      setError(e.message);
    }
    await load();
  }

  // Puts a person, with their team, under `above`; "" makes them a lead at the top.
  function place(email, above) {
    setOver(null);
    setPicked("");
    if (!email || email === above) return;
    if (above && branch(data.links, email).includes(above)) {
      setError("A person cannot go under their own team.");
      return;
    }
    const links = { ...data.links };
    const tops = data.tops.filter((top) => top !== email);
    delete links[email];
    if (above) links[email] = above;
    else tops.push(email);
    change("/admin/chart", { tops, links });
  }

  function remove(email) {
    const gone = branch(data.links, email);
    const links = Object.fromEntries(
      Object.entries(data.links).filter(([member]) => !gone.includes(member)),
    );
    change("/admin/chart", { tops: data.tops.filter((top) => top !== email), links });
  }

  const nameOf = (email) => data.people.find((p) => p.email === email)?.name || email;
  const placed = new Set([...data.tops, ...Object.keys(data.links)]);
  const waiting = data.people.filter((p) => !placed.has(p.email));
  const json = JSON.stringify(data.teams, null, 2);

  const dragged = (email) => ({
    draggable: true,
    onDragStart: (e) => {
      e.stopPropagation();
      e.dataTransfer.setData("text/plain", email);
    },
  });
  const target = (above) => ({
    onDragOver: (e) => {
      e.preventDefault();
      e.stopPropagation();
      setOver(above);
    },
    onDragLeave: () => setOver(null),
    onDrop: (e) => {
      e.preventDefault();
      e.stopPropagation();
      place(e.dataTransfer.getData("text/plain"), above);
    },
    onClick: (e) => {
      e.stopPropagation();
      if (picked) place(picked, above);
    },
  });

  function node({ email, role, members }) {
    return (
      <li key={email}>
        <div className={`person${over === email ? " over" : ""}`} {...dragged(email)}
          {...target(email)}>
          <span className="logo small"><BotIcon /></span>
          <span className="card-title">
            {nameOf(email)}
            <small>{nameOf(email) === email ? "bot" : email}</small>
          </span>
          <span className={`badge ${ROLE_BADGES[role]}`}>{ROLES[role]}</span>
          <button className="icon-button" onClick={(e) => { e.stopPropagation(); remove(email); }}
            aria-label={`Remove ${nameOf(email)} and their team from the chart`}
            title="Remove from the chart">
            <TrashIcon />
          </button>
        </div>
        {members.length > 0 && <ul>{members.map(node)}</ul>}
      </li>
    );
  }

  return (
    <div className={`shell${open ? " sidebar-open" : ""}`}>
      <aside className="sidebar" id="sidebar">
        <div className="sidebar-inner" onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            const email = e.dataTransfer.getData("text/plain");
            if (placed.has(email)) remove(email);
          }}>
          <div className="brand">
            <span className="logo"><BotIcon /></span>
            <div>
              <h1>TL Agent</h1>
              <p>Team setup</p>
            </div>
          </div>
          <section className="connections">
            <div className="section-title">
              <h2>Bots not placed ({waiting.length})</h2>
            </div>
            {waiting.map((p) => (
              <button key={p.email} className={`person${picked === p.email ? " over" : ""}`}
                {...dragged(p.email)} aria-pressed={picked === p.email}
                onClick={() => setPicked(picked === p.email ? "" : p.email)}>
                <span className="logo small"><BotIcon /></span>
                <span className="card-title">
                  {p.name}
                  <small>{p.email}</small>
                </span>
                <span className="badge">Test</span>
              </button>
            ))}
            {waiting.length === 0 && <p className="muted">Everyone is on the chart.</p>}
          </section>
        </div>
      </aside>
      <div className="backdrop" onClick={toggleSidebar} aria-hidden="true" />
      <div className="workspace">
        <header className="topbar">
          <button className="icon-button" onClick={toggleSidebar} aria-controls="sidebar"
            aria-expanded={open} aria-label={open ? "Hide sidebar" : "Show sidebar"}>
            <SidebarIcon />
          </button>
          <span className="spacer" />
          <a className="button top-link" href="/"><ChatIcon /><span>Back to chat</span></a>
          <button className="icon-button" onClick={toggleTheme}
            aria-label={theme === "dark" ? "Use light theme" : "Use dark theme"}>
            {theme === "dark" ? <SunIcon /> : <MoonIcon />}
          </button>
        </header>
        <div className="scroll">
          <div className="column">
            <div>
              <h2>Team chart</h2>
              <p className="muted">
                Drag a bot onto a Manager to make them a Team Lead, or onto a Team Lead to add
                them to that team. Or click a bot, then click where it goes.
              </p>
            </div>
            {error && <p className="notice error" role="alert">{error}</p>}
            <ul className="chart">{data.teams.map(node)}</ul>
            <div className={`drop-top${over === "" ? " over" : ""}`} {...target("")}>
              Drop here to add a Manager
            </div>
            <button onClick={async () => {
              setError("");
              await apiDelete("/admin/chart").catch((e) => setError(e.message));
              load();
            }}>
              Reset to the sample team
            </button>
            <details>
              <summary>Chart as JSON</summary>
              <button onClick={() => navigator.clipboard.writeText(json)}>
                <CopyIcon /> Copy
              </button>
              <pre className="chart-json">{json}</pre>
            </details>
          </div>
        </div>
      </div>
    </div>
  );
}
