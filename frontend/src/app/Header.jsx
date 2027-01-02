import Bell from "../features/arrivals/Bell.jsx";
import WindowButtons from "../features/desktop/WindowButtons.jsx";
import { MemoryIcon, MoonIcon, SunIcon } from "../shared/components/Icons.jsx";
import PageLink from "../shared/components/PageLink.jsx";
import Brand from "./Brand.jsx";
import SidebarButton from "./SidebarButton.jsx";

// The names of the pages, as in the menu.
export const TITLES = {
  chat: "Assistant Chat",
  communication: "Communication",
  memory: "Memory & Rules",
  connections: "Connections",
  team: "Team Chart",
  activity: "Monitoring & Metrics",
};

// The one line on top. It names the page, so a page has no heading of its own. `framed`: the desktop
// app's full window, which has no frame, so the line moves it and holds its buttons.
export default function Header({ page, go, open, onToggle, rules, waiting, arrivals, onDraft, theme, onTheme, framed }) {
  const other = theme === "dark" ? "light" : "dark";
  const change = `Switch to the ${other} theme`;
  return (
    <header className="topbar">
      <SidebarButton open={open} onToggle={onToggle} />
      <Brand />
      <h1>{TITLES[page.split("/")[0]]}</h1>
      <span className="spacer" />
      {/* The sidebar leads there too, so this only says that something waits. */}
      {waiting > 0 && !page.startsWith("communication") && (
        <PageLink to="communication" go={go} className="pill waiting" title="Needs your action">
          <span className="words">Needs your action</span> <span className="count">{waiting}</span>
        </PageLink>
      )}
      <PageLink to="memory" go={go} className="pill rules" title="Active rules">
        <MemoryIcon /> {rules} {rules === 1 ? "rule" : "rules"}
      </PageLink>
      <button className="icon-button plain" onClick={() => onTheme(other)} aria-label={change} title={change}>
        {other === "dark" ? <MoonIcon /> : <SunIcon />}
      </button>
      <Bell arrivals={arrivals} go={go} onDraft={onDraft} />
      {framed && <WindowButtons />}
    </header>
  );
}
