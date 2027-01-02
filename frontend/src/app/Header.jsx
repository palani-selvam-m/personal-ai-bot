import Bell from "../features/arrivals/Bell.jsx";
import { MemoryIcon, SidebarIcon } from "../shared/components/Icons.jsx";
import PageLink from "../shared/components/PageLink.jsx";

// Every other page has its title as its own heading, so it is not repeated here.
export default function Header({ page, go, open, onToggle, rules, waiting, arrivals, onDraft }) {
  const label = open ? "Hide sidebar" : "Show sidebar";
  return (
    <header className="topbar">
      <button className="icon-button" onClick={onToggle} aria-label={label} title={label}
        aria-expanded={open} aria-controls="rail">
        <SidebarIcon />
      </button>
      {page === "chat" && (
        <div className="where">
          <strong>Assistant Chat</strong>
        </div>
      )}
      <span className="spacer" />
      <PageLink to="memory" go={go} className="pill">
        <MemoryIcon /> {rules} Active {rules === 1 ? "Rule" : "Rules"}
      </PageLink>
      {/* The sidebar leads there too, so this only says that something waits. */}
      {waiting > 0 && !page.startsWith("communication") && (
        <PageLink to="communication" go={go} className="pill waiting">
          Needs your action <span className="count">{waiting}</span>
        </PageLink>
      )}
      <Bell arrivals={arrivals} go={go} onDraft={onDraft} />
    </header>
  );
}
