import { useState } from "react";
import Button from "../../shared/components/Button.jsx";
import { CloseIcon } from "../../shared/components/Icons.jsx";
import Modal from "../../shared/components/Modal.jsx";
import { RobotDrawing, RobotFace } from "../../shared/components/Robot.jsx";
import { desktop } from "../../shared/utils/desktop.js";
import { readPreference, savePreference } from "../../shared/utils/preferences.js";
import { pause } from "../../shared/utils/useOnce.js";
import "./desktop.css";

// The robot is a Windows program, and there has to be an installer on the server.
export const canGetRobot = (me) =>
  me.desktop_app && !desktop && /Windows/.test(navigator.userAgent);

// On the welcome screen, until it is closed once. The profile menu keeps offering it.
export function RobotOffer({ onOpen }) {
  const [closed, setClosed] = useState(() => readPreference("robot-offer") === "closed");
  if (closed) return null;

  function close() {
    savePreference("robot-offer", "closed");
    setClosed(true);
  }

  return (
    <div className="robot-offer">
      <span className="speaker"><RobotFace alive /></span>
      <span className="who">
        <strong>Keep me on your desktop</strong>
        <small>I float over your other apps, one click away.</small>
      </span>
      <button className="primary" onClick={onOpen}>Get the robot</button>
      <button className="tool-btn" onClick={close} aria-label="Not now" title="Not now"><CloseIcon /></button>
    </div>
  );
}

export default function GetRobot({ onClose }) {
  const [started, setStarted] = useState(false);
  return (
    <Modal title="Your assistant on your desktop" onClose={onClose}>
      <div className="get-robot">
        <RobotDrawing waves={started ? 1 : 0} />
        <ol>
          <li>
            <b>Download and open the file.</b> It installs by itself, without an administrator.
          </li>
          <li>
            <b>The robot appears.</b> Press “Continue in browser”, then “Allow”.
          </li>
          <li>
            <b>Click it to chat</b>, or press Ctrl + Shift + Space in any app.
          </li>
        </ol>
      </div>
      <p className="notice">
        Windows may say that the publisher is unknown, because the program is not signed yet. Choose
        “More info”, then “Run anyway”. If your company blocks this, ask your IT.
      </p>
      <p className="muted">
        It cannot see your screen or other apps. Already installed? Open “Work Agent” in the Start menu.
      </p>
      <div className="end">
        {started && <span className="muted" role="status">Downloading, about 110 MB. Then open the file.</span>}
        <Button className="primary large" onClick={() => {
          setStarted(true);
          window.location.assign("/api/auth/desktop/installer"); // a download, so the page stays
          return pause(15000);
        }}>
          Download for Windows
        </Button>
      </div>
    </Modal>
  );
}
