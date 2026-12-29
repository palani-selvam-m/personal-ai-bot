import { THEMES } from "../utils/useShell.js";
import { RobotFace } from "./Robot.jsx";

// The dark bar at the top of every page, also before signing in.
export default function BrandBar({ name, company, theme, onTheme, children }) {
  return (
    <div className="brandbar">
      <span className="mark"><RobotFace alive /></span>
      <strong>{name}</strong>
      {company && <span className="workspace-name">{company} Workspace</span>}
      <span className="spacer" />
      <div className="themes" role="group" aria-label="Theme">
        {Object.entries(THEMES).map(([key, look]) => (
          <button key={key} aria-pressed={theme === key} title={look.name} onClick={() => onTheme(key)}>
            <i style={{ background: look.dot }} />
            <span>{look.name}</span>
          </button>
        ))}
      </div>
      {children}
    </div>
  );
}
