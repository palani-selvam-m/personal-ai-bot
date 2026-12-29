import { useEffect, useState } from "react";
import { TrashIcon } from "../../shared/components/Icons.jsx";
import Loader from "../../shared/components/Loader.jsx";
import Initials from "../../shared/components/Initials.jsx";
import PageLink from "../../shared/components/PageLink.jsx";
import { apiDelete, apiGet, apiPut } from "../../shared/api/client.js";
import { useOnce } from "../../shared/utils/useOnce.js";
import "./team.css";

const FIRST_ROLE = "tl"; // for someone placed at the top who has no role yet

export default function TeamChart({ me, go, onChange }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [over, setOver] = useState(null); // where a dragged person is: an ID, or "" for the top
  const [picked, setPicked] = useState(""); // for placing by click, where dragging is not possible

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

  // One change after the other: the next one builds on the chart as it is then.
  const [change, saving] = useOnce(async (work) => {
    setError("");
    setOver(null);
    setPicked("");
    try {
      await work();
      onChange(); // it may have been the user's own place
    } catch (e) {
      setError(e.message);
    }
    await load();
  });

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
  const about = (p) => [p.title, p.employee_id].filter(Boolean).join(" • ");

  function node(person) {
    const { id, name, role, active } = person;
    const you = person.employee_id === me.employee_id;
    const members = team(id);
    return (
      <li key={id}>
        <div className={`person${over === id || picked === id ? " over" : ""}`} {...dragged(id)}
          {...target(id)}>
          <Initials name={name} look={you ? "brand" : role === "employee" ? "" : "dark"} />
          {/* A button for the keyboard; its click is handled by the card around it. */}
          <button className="person-name" aria-pressed={picked === id}>
            <span>{name}{you && <b className="you">You</b>}</span>
            <small>{about(person)}</small>
          </button>
          {!active && <span className="badge disconnected">Not active</span>}
          <select value={role} disabled={saving} aria-label={`Role of ${name}`} onClick={(e) => e.stopPropagation()}
            onChange={(e) => save(id, e.target.value, person.reports_to)}>
            {roles.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
          </select>
          <button className="tool-btn" disabled={saving} onClick={(e) => { e.stopPropagation(); remove(id); }}
            aria-label={`Take ${name} off the chart`} title="Take off the chart">
            <TrashIcon />
          </button>
        </div>
        {members.length > 0 && <ul>{members.map(node)}</ul>}
      </li>
    );
  }

  return (
    <main className="canvas">
      <div className="canvas-inner wide">
        <div className="page-title">
          <div>
            <h1>Team Reporting Hierarchy</h1>
            <p>
              Everyone above can ask about the work of the people below them. Click a person, then who
              they report to. Each change is saved at once, with your name.
            </p>
          </div>
          <PageLink to="chat" go={go} className="button">← Back to Chat</PageLink>
        </div>
        {error && <p className="notice error" role="alert">{error}</p>}
        {!data && !error && <Loader label="Opening the team chart" cards={2} />}
        {data && !data.configured && (
          <p className="notice">
            The team chart needs sign-in and a database. Set ONBOARDING_ENABLED and DATABASE_URL in
            .env, then restart.
          </p>
        )}
        {saving && <Loader label="Saving" />}
        {picked && (
          <p className="notice with-icon picking" role="status">
            <span>
              Who does <strong>{find(picked)?.name}</strong> report to? Click that person, or “Nobody
              above”.
            </span>
            <button className="link" onClick={() => setPicked("")}>Cancel</button>
          </p>
        )}
        {data?.configured && (
          <div className="team">
            <section className="card not-placed" aria-label="Not placed"
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault();
                const id = e.dataTransfer.getData("text/plain");
                if (find(id)?.role) remove(id);
              }}>
              <header>
                <h2 className="caps">Not placed ({waiting.length})</h2>
                {waiting.length > 0 && <small className="muted">Click to assign</small>}
              </header>
              {waiting.map((p) => (
                <button key={p.id} className={`person${picked === p.id ? " over" : ""}`}
                  {...dragged(p.id)} aria-pressed={picked === p.id}
                  onClick={() => setPicked(picked === p.id ? "" : p.id)}>
                  <span className="person-name">
                    <span>{p.name}{p.employee_id === me.employee_id && <b className="you">You</b>}</span>
                    <small>{about(p)}</small>
                  </span>
                  <span className="select">{picked === p.id ? "Selected" : "Select →"}</span>
                </button>
              ))}
              <p className="muted">
                {waiting.length === 0 && "Everyone is on the chart. "}
                People appear here once they have signed in and the ERP has confirmed them.
              </p>
            </section>
            <section className="card tree" aria-label="Chart">
              <ul className="chart">{tops.map(node)}</ul>
              <button className={`drop-top${over === "" ? " over" : ""}`} {...target("")}
                disabled={!people.length}>
                Nobody above: click or drop someone here for the top of the chart
              </button>
            </section>
          </div>
        )}
      </div>
    </main>
  );
}
