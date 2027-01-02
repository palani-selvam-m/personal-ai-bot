import { RobotFace } from "../shared/components/Robot.jsx";
import { APP_NAME } from "../shared/utils/appName.js";

// The logo and the name: in the sidebar, and in the line on top while the sidebar is hidden.
export default function Brand({ company }) {
  return (
    <div className="app-name">
      <span className="mark"><RobotFace alive /></span>
      <span className="who">
        <strong>{APP_NAME}</strong>
        {company && <small>{company} Workspace</small>}
      </span>
    </div>
  );
}
