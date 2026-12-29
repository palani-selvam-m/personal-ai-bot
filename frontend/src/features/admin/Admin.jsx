import { useEffect, useState } from "react";
import {
  BotIcon,
  ChatIcon,
  MoonIcon,
  SidebarIcon,
  SunIcon,
  TrashIcon,
} from "../../shared/components/Icons.jsx";
import { apiDelete, apiGet, apiPut } from "../../shared/api/client.js";
import { useSidebar, useTheme } from "../../shared/utils/useShell.js";

const FIRST_ROLE = "tl"; // for someone placed at the top who has no role yet

export default function Admin() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [over, setOver] = useState(null); // where a dragged person is: an ID, or "" for the top
  const [picked, setPicked] = useState(""); // for placing by click, where dragging is not possible
  const [theme, toggleTheme] = useTheme();
  const [open, toggleSidebar] = useSidebar();

  const load = () => apiGet("/admin/chart").then(setData).catch((e) => setError(e.message));

  useEffect(() => {
    load();
  }, []);

  const people = data?.people || [];
  const roles = data?.roles || []; // highest first
  const find = (id) => people.find((p) => p.id === id);
  const rank = (role) => roles.findIndex((r) => r.id === role);
  const team = (id) => people.filter((p) => p.reports_to === id);
  const tops = people.filter((p) => p.role && !p.reports_to);
  const waiting = people.filter((p) => !p.role);

  async function change(work) {
    setError("");
    setOver(null);
    setPicked("");
    try {
      await work();
    } catch (e) {
      setError(e.message);
    }
    await load();
  }

  const save = (id, role, above) =>
    change(() => apiPut(`/admin/chart/${id}`, { role, reports_to: above || null }));

  // Puts a person under `above`, or at the top for "". Their team stays with them.
  function place(id, above) {
    const person = find(id);
    if (!person || id === above) {
      setOver(null);
      setPicked("");
      return;
    }
    let role = person.role || FIRST_ROLE;
    if (above) {
      const leader = rank(find(above).role);
      if (!person.role || rank(role) <= leader) role = roles[leader + 1]?.id;
      if (!role) {
        setOver(null);
        setError(`${find(above).name} is a ${roles[leader].name}, so nobody can report to them.`);
        return;
      }
    }
    save(id, role, above);
  }

  function remove(id) {
    const { name } = find(id);
    const left = team(id).length;
    const about = left
      ? ` The ${left === 1 ? "person" : `${left} people`} reporting to them will have nobody above.`
      : "";
    if (window.confirm(`Take ${name} off the chart?${about}`)) {
      change(() => apiDelete(`/admin/chart/${id}`));
    } else {
      setOver(null);
    }
  }

  const dragged = (id) => ({
    draggable: true,
    onDragStart: (e) => {
      e.stopPropagation();
      e.dataTransfer.setData("text/plain", id);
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
      else setPicked(above);
    },
  });
  const about = (p) => [p.title, p.employee_id].filter(Boolean).join(" · ");

  function node(person) {
    const { id, name, role, active } = person;
    const members = team(id);
    return (
      <li key={id}>
        <div className={`person${over === id || picked === id ? " over" : ""}`} {...dragged(id)}
          {...target(id)}>
          <span className="logo small"><BotIcon /></span>
          <span className="card-title">
            {name}
            <small>{about(person)}</small>
          </span>
          {!active && <span className="badge disconnected">Not active</span>}
          <select value={role} aria-label={`Role of ${name}`} onClick={(e) => e.stopPropagation()}
            onChange={(e) => save(id, e.target.value, person.reports_to)}>
            {roles.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
          </select>
          <button className="icon-button" onClick={(e) => { e.stopPropagation(); remove(id); }}
            aria-label={`Take ${name} off the chart`} title="Take off the chart">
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
            e.preventDefault();
            const id = e.dataTransfer.getData("text/plain");
            if (find(id)?.role) remove(id);
          }}>
          <div className="brand">
            <span className="logo"><BotIcon /></span>
            <div>
              <h1>TL Agent</h1>
              <p>Team chart</p>
            </div>
          </div>
          {data?.configured && (
            <section className="connections">
              <div className="section-title">
                <h2>Not placed ({waiting.length})</h2>
              </div>
              {waiting.map((p) => (
                <button key={p.id} className={`person${picked === p.id ? " over" : ""}`}
                  {...dragged(p.id)} aria-pressed={picked === p.id}
                  onClick={() => setPicked(picked === p.id ? "" : p.id)}>
                  <span className="logo small"><BotIcon /></span>
                  <span className="card-title">
                    {p.name}
                    <small>{about(p)}</small>
                  </span>
                </button>
              ))}
              <p className="muted">
                {waiting.length === 0 && "Everyone is on the chart. "}
                People appear here once they have signed in and the ERP has confirmed them.
              </p>
            </section>
          )}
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
                Drag someone onto the person they report to, or click them and then that person.
                Everyone above can ask about the work of the people below them. Each change is
                saved at once, with your name.
              </p>
            </div>
            {error && <p className="notice error" role="alert">{error}</p>}
            {data && !data.configured && (
              <p className="notice">
                The team chart needs sign-in and a database. Set ONBOARDING_ENABLED and
                DATABASE_URL in .env, then restart.
              </p>
            )}
            {data?.configured && (
              <>
                <ul className="chart">{tops.map(node)}</ul>
                <div className={`drop-top${over === "" ? " over" : ""}`} {...target("")}>
                  Drop here for someone with nobody above them
                </div>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
