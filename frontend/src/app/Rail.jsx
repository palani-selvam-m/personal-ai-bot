import History from "../features/history/History.jsx";
import {
  ActivityIcon,
  ChartTreeIcon,
  ChatIcon,
  ClipboardIcon,
  ClockIcon,
  MemoryIcon,
  PlugIcon,
  PlusIcon,
  ShieldIcon,
} from "../shared/components/Icons.jsx";
import PageLink from "../shared/components/PageLink.jsx";
import ProfileMenu from "./ProfileMenu.jsx";

export default function Rail({ me, name, page, go, counts, history, onRobot, onSignOut }) {
  const { waiting, running, results, memories, sources } = counts;
  const live = sources?.filter((s) => s.on).length;
  const items = [
    ["chat", "Assistant Chat", ChatIcon],
    ["actions", "Action Center", ClipboardIcon,
      waiting > 0 && <span className="count" aria-label={`${waiting} waiting`}>{waiting}</span>],
    ["progress", "In Progress", ClockIcon,
      (running > 0 || results > 0) && (
        <span className="tail" aria-label={`${running} running${results ? `, ${results} new` : ""}`}>
          {results > 0 && <span className="dot amber" />} {running}
        </span>
      ), "sub"],
    ["memory", "Memory & Rules", MemoryIcon,
      memories > 0 && <span className="tail">{memories}</span>],
    ["connections", "Connections", PlugIcon,
      sources && (
        <span className={`tail${live ? " live" : ""}`} aria-label={`${live} of ${sources.length} connected`}>
          <span className={`dot${live ? "" : " off"}`} /> {live}/{sources.length}
        </span>
      )],
    me.may_edit_chart && ["team", "Team Chart", ChartTreeIcon],
    me.may_see_activity && ["activity", "Monitoring & Metrics", ActivityIcon],
  ].filter(Boolean);

  return (
    <aside className="rail" id="rail">
      <div className="rail-inner">
        <div className="rail-top">
          <button className="primary" onClick={history.onNew}>
            <PlusIcon /> New chat
          </button>
          <p className="caps">Workspace</p>
          <nav aria-label="Pages">
            {items.map(([key, label, Icon, tail, level]) => (
              <PageLink key={key} to={key} go={go} className={level} aria-current={key === page ? "page" : undefined}>
                <Icon />
                <span>{label}</span>
                {tail}
              </PageLink>
            ))}
          </nav>
        </div>
        <History {...history} />
        <div className="rail-foot">
          <p className="trust">
            <ShieldIcon /> {me.tools_open ? "Changes what you ask for at once" : "Zero silent writes • Approval-gated"}
          </p>
          <ProfileMenu me={me} name={name} go={go} onRobot={onRobot} onSignOut={onSignOut} />
        </div>
      </div>
    </aside>
  );
}
