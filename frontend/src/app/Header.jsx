import { MemoryIcon, SidebarIcon } from "../shared/components/Icons.jsx";
import PageLink from "../shared/components/PageLink.jsx";

const TITLES = {
  chat: ["Assistant Chat"],
  actions: ["Action Center & Requests", "Approvals, colleague questions and sharing"],
  progress: ["Action Center › In Progress", "What your assistant is working on or waiting for"],
  memory: ["Memory, Rules & Playbooks", "What your assistant keeps in mind"],
  connections: ["Connected Sources", "Accounts and what may be looked up"],
  team: ["Team Reporting Chart", "Who reports to whom"],
  activity: ["Monitoring & Metrics", "Steps, time, tokens and cost"],
};

function grounded(sources) {
  const names = sources?.filter((s) => s.on).map((s) => s.label);
  if (!names) return "";
  if (!names.length) return "No source connected yet";
  const last = names.pop();
  return `Grounded in ${names.length ? `${names.join(", ")} & ${last}` : last}`;
}

export default function Header({ page, go, open, onToggle, sources, rules, waiting }) {
  const [title, about = grounded(sources)] = TITLES[page];
  const live = sources?.filter((s) => s.on).length;
  const label = open ? "Hide sidebar" : "Show sidebar";
  return (
    <header className="topbar">
      <button className="icon-button" onClick={onToggle} aria-label={label} title={label}
        aria-expanded={open} aria-controls="rail">
        <SidebarIcon />
      </button>
      <div className="where">
        <strong>{title}</strong>
        {about && <small>{about}</small>}
      </div>
      <span className="spacer" />
      {sources && (
        <PageLink to="connections" go={go} className="pill">
          <span className={`dot${live ? "" : " off"}`} /> {live} {live === 1 ? "Source" : "Sources"} Live
        </PageLink>
      )}
      <PageLink to="memory" go={go} className="pill">
        <MemoryIcon /> {rules} Active {rules === 1 ? "Rule" : "Rules"}
      </PageLink>
      <PageLink to="actions" go={go} className={`pill${waiting ? " waiting" : ""}`}>
        Action Center {waiting > 0 && <span className="count">{waiting}</span>}
      </PageLink>
    </header>
  );
}
