import { useEffect, useRef, useState } from "react";
import { CloseIcon, MinusIcon } from "../../shared/components/Icons.jsx";
import { RobotDrawing } from "../../shared/components/Robot.jsx";
import { desktop, useDesktop } from "../../shared/utils/desktop.js";
import "./desktop.css";

const HELLO = 7000; // milliseconds

// The robot over all apps. Its window is transparent and lets clicks through, except on the robot.
export default function RobotWindow() {
  const { agent, theme, scale, offline, signedIn, waiting, busy, note } = useDesktop();
  const [greets, setGreets] = useState(true);
  const [hovered, setHovered] = useState(false);
  const [waves, setWaves] = useState(0);
  const pressed = useRef(false);

  useEffect(() => {
    const timer = setTimeout(() => setGreets(false), HELLO);
    return () => clearTimeout(timer);
  }, []);

  useEffect(() => {
    if (note) setWaves((n) => n + 1);
  }, [note]);

  useEffect(() => {
    document.documentElement.classList.add("robot-page");
    if (theme) document.documentElement.dataset.theme = theme;
  }, [theme]);

  // Moves reach this page even while clicks go through it.
  useEffect(() => {
    let over = false;
    const tell = (now) => {
      if (now === over || pressed.current) return;
      over = now;
      setHovered(now);
      desktop.do("hover", now);
    };
    const move = (e) => tell(Boolean(e.target.closest?.(".floating")));
    const leave = () => tell(false);
    desktop.do("hover", false);
    document.addEventListener("mousemove", move);
    document.documentElement.addEventListener("mouseleave", leave);
    return () => {
      document.removeEventListener("mousemove", move);
      document.documentElement.removeEventListener("mouseleave", leave);
    };
  }, []);

  // The program follows the mouse, and knows afterwards whether this was a click or a move.
  function down(event) {
    if (event.button !== 0) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    pressed.current = true;
    desktop.do("press");
  }

  function up() {
    if (!pressed.current) return;
    pressed.current = false;
    setWaves((n) => n + 1);
    desktop.do("release");
  }

  const hello = signedIn === false ? "Click me to sign in" : "Hi! I'm here 👋";
  const says =
    (offline && "Can't reach the app") ||
    (busy && "Working on it…") ||
    note ||
    (greets && hello) ||
    (hovered && (signedIn === false ? hello : agent));
  return (
    <div className="floating-stage" style={{ "--scale": scale }}>
      {says && <span className="floating-says" role="status">{says}</span>}
      <div
        className={`floating${busy ? " busy" : ""}${offline ? " offline" : ""}`}
        onContextMenu={(e) => {
          e.preventDefault();
          desktop.do("menu");
        }}
      >
        <button className="floating-robot" aria-label={`Open ${agent}`} onPointerDown={down}
          onPointerUp={up} onPointerCancel={up} onLostPointerCapture={up}>
          <RobotDrawing waves={waves} />
        </button>
        {waiting > 0 && <span className="count" title={`${waiting} waiting for you`}>{waiting}</span>}
        {hovered && (
          <div className="floating-buttons">
            <button aria-label="Quit" title="Quit" onClick={() => desktop.do("quit")}><CloseIcon /></button>
            <button aria-label="Hide" title="Hide. My icon next to the clock brings me back"
              onClick={() => desktop.do("hide")}><MinusIcon /></button>
          </div>
        )}
      </div>
    </div>
  );
}
