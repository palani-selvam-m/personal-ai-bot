import { THEMES } from "../utils/useShell.js";
import { MoonIcon, SunIcon } from "./Icons.jsx";
import { RobotFace } from "./Robot.jsx";

const ICONS = { light: SunIcon, dark: MoonIcon };

// The dark bar at the top of every page, also before signing in.
export default function BrandBar({ name, company, theme, onTheme, children }) {
  return (
    <div className="brandbar">
      <span className="mark"><RobotFace alive /></span>
      <strong>{name}</strong>
      {company && <span className="workspace-name">{company} Workspace</span>}
      <span className="spacer" />
      <div className="themes" role="group" aria-label="Theme">
        {Object.entries(THEMES).map(([key, look]) => {
          const Icon = ICONS[key];
          return (
            <button key={key} aria-pressed={theme === key} aria-label={look.name} title={look.name}
              onClick={() => onTheme(key)}>
              <Icon />
            </button>
          );
        })}
      </div>
      {children}
    </div>
  );
}
