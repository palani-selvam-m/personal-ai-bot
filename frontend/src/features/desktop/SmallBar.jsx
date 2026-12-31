import Bell from "../arrivals/Bell.jsx";
import { CloseIcon, ExpandIcon, PlusIcon } from "../../shared/components/Icons.jsx";
import { RobotFace } from "../../shared/components/Robot.jsx";
import { desktop } from "../../shared/utils/desktop.js";
import "./desktop.css";

// The bar of the small chat, which also moves the window. Without `onNew` nobody is signed in.
export default function SmallBar({ name, waiting = 0, arrivals, go, onDraft, onNew, onWaiting }) {
  const button = (label, Icon, action) => (
    <button className="tool-btn" aria-label={label} title={label} onClick={action}><Icon /></button>
  );
  return (
    <div className="brandbar small">
      <span className="mark"><RobotFace alive /></span>
      <strong>{name}</strong>
      <span className="spacer" />
      {waiting > 0 && (
        <button className="pill waiting" onClick={onWaiting} title="Open the Action Center">
          <span className="count">{waiting}</span> waiting
        </button>
      )}
      {arrivals && <Bell arrivals={arrivals} go={go} onDraft={onDraft} />}
      {onNew && button("New chat", PlusIcon, onNew)}
      {onNew && button("Expand to the full app", ExpandIcon, () => desktop.do("expand"))}
      {button("Close", CloseIcon, () => desktop.do("close"))}
    </div>
  );
}
