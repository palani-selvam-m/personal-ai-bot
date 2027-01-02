import History from "../features/history/History.jsx";
import {
  ActivityIcon,
  ChartTreeIcon,
  ChatIcon,
  MailIcon,
  MemoryIcon,
  PlugIcon,
  PlusIcon,
  ShieldIcon,
} from "../shared/components/Icons.jsx";
import PageLink from "../shared/components/PageLink.jsx";
import ProfileMenu from "./ProfileMenu.jsx";

export default function Rail({ me, name, page, go, counts, history, onRobot, onSignOut }) {
  const { waiting, news, memories, sources } = counts;
  const live = sources?.filter((s) => s.on).length;
  const items = [
    ["chat", "Assistant Chat", ChatIcon],
    ["communication", "Communication", MailIcon,
      (waiting > 0 || news > 0) && (
        <span className="tail">
          {news > 0 && <span className="dot" role="img" aria-label="Something new to read" />}
          {waiting > 0 && <span className="count" aria-label={`${waiting} waiting for you`}>{waiting}</span>}
        </span>
      )],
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
            {items.map(([key, label, Icon, tail]) => (
              <PageLink key={key} to={key} go={go} aria-current={key === page.split("/")[0] ? "page" : undefined}>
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
            <ShieldIcon /> You control what Autobot can do
          </p>
          <ProfileMenu me={me} name={name} go={go} onRobot={onRobot} onSignOut={onSignOut} />
        </div>
      </div>
    </aside>
  );
}
