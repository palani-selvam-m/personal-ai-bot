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
import Brand from "./Brand.jsx";
import { TITLES } from "./Header.jsx";
import ProfileMenu from "./ProfileMenu.jsx";
import SidebarButton from "./SidebarButton.jsx";

export default function Rail({ me, name, page, go, open, onToggle, counts, history, onRobot, onSignOut }) {
  const { waiting, news, memories, sources } = counts;
  const live = sources?.filter((s) => s.on).length;
  const items = [
    ["chat", ChatIcon],
    ["communication", MailIcon,
      (waiting > 0 || news > 0) && (
        <span className="tail">
          {news > 0 && <span className="dot" role="img" aria-label="Something new to read" />}
          {waiting > 0 && <span className="count" aria-label={`${waiting} waiting for you`}>{waiting}</span>}
        </span>
      )],
    ["memory", MemoryIcon,
      memories > 0 && <span className="tail">{memories}</span>],
    ["connections", PlugIcon,
      sources && (
        <span className={`tail${live ? " live" : ""}`} aria-label={`${live} of ${sources.length} connected`}>
          <span className={`dot${live ? "" : " off"}`} /> {live}/{sources.length}
        </span>
      )],
    me.may_edit_chart && ["team", ChartTreeIcon],
    me.may_see_activity && ["activity", ActivityIcon],
  ].filter(Boolean);

  return (
    <aside className="rail" id="rail">
      <div className="rail-inner">
        <div className="rail-brand">
          <Brand company={me.company} />
          <SidebarButton open={open} onToggle={onToggle} />
        </div>
        <div className="rail-top">
          <button className="primary" onClick={history.onNew}>
            <PlusIcon /> New chat
          </button>
          <nav aria-label="Pages">
            {items.map(([key, Icon, tail]) => (
              <PageLink key={key} to={key} go={go} aria-current={key === page.split("/")[0] ? "page" : undefined}>
                <Icon />
                <span>{TITLES[key]}</span>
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
