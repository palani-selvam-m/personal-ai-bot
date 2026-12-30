import { useEffect, useRef, useState } from "react";
import { CloseIcon, MinusIcon } from "../../shared/components/Icons.jsx";
import { RobotDrawing } from "../../shared/components/Robot.jsx";
import { useCompanion } from "../../shared/components/useCompanion.js";
import { desktop, useDesktop } from "../../shared/utils/desktop.js";
import "./desktop.css";

const HELLO = 7000; // milliseconds
const PICK_UP = 180; // a press this long, or one that moves, picks the robot up
const LANDING = 700;
const FLASH = 2600; // how long the robot shows that something just happened

// The robot over all apps. Its window is transparent and lets clicks through, except on the robot.
export default function RobotWindow() {
  const { agent, theme, scale, offline, signedIn, waiting, busy, note, mood, moodAt, listening } =
    useDesktop();
  const [flash, setFlash] = useState(""); // what just happened
  const [greets, setGreets] = useState(true);
  const [hovered, setHovered] = useState(false);
  const [waves, setWaves] = useState(0);
  const pressed = useRef(false);
  const [carried, setCarried] = useState(""); // "held" while dragged, then "dropped" as it lands
  const grip = useRef(null); // { x, y, timer, lifted } of the press going on

  useEffect(() => {
    const timer = setTimeout(() => setGreets(false), HELLO);
    return () => clearTimeout(timer);
  }, []);

  useEffect(() => {
    if (!moodAt) return undefined;
    setFlash(mood);
    const timer = setTimeout(() => setFlash(""), FLASH);
    return () => clearTimeout(timer);
  }, [mood, moodAt]);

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
    const timer = setTimeout(lift, PICK_UP);
    grip.current = { x: event.screenX, y: event.screenY, timer, lifted: false };
    desktop.do("press");
  }

  function lift() {
    if (!grip.current || grip.current.lifted) return;
    grip.current.lifted = true;
    setCarried("held");
  }

  function drag(event) {
    const from = grip.current;
    if (from && Math.hypot(event.screenX - from.x, event.screenY - from.y) > 5) lift();
  }

  function up() {
    if (!pressed.current) return;
    pressed.current = false;
    clearTimeout(grip.current.timer);
    // Put down, it lands. A click waves instead.
    if (grip.current.lifted) setCarried("dropped");
    else setWaves((n) => n + 1);
    grip.current = null;
    desktop.do("release");
  }

  useEffect(() => {
    if (carried !== "dropped") return undefined;
    const timer = setTimeout(() => setCarried(""), LANDING);
    return () => clearTimeout(timer);
  }, [carried]);

  // The hand stays closed wherever the pointer is while the robot is carried.
  useEffect(() => {
    document.documentElement.classList.toggle("carrying", carried === "held");
  }, [carried]);

  const { ref, act, pet, perform } = useCompanion(`${waiting} ${busy} ${note} ${moodAt}`);
  useEffect(() => {
    if (flash === "dance") perform("dance");
  }, [flash, perform]);

  // The one that matters most now.
  const pose =
    carried ||
    (offline && "offline") ||
    (listening && "listening") ||
    flash ||
    (!busy && act) ||
    (!busy && waiting > 0 && "waiting") ||
    "";

  const hello = signedIn === false ? "Click me to sign in" : "Hi! I'm here 👋";
  const says =
    (carried === "held" && "Whoa, up we go! 🫳") ||
    (carried === "dropped" && "Nice spot! 👍") ||
    (offline && "Can't reach the app") ||
    (busy && "Working on it…") ||
    note ||
    (greets && hello) ||
    (act === "happy" && "That tickles! 🥰") ||
    (act === "sleep" && "Zzz…") ||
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
        <button className="floating-robot" ref={ref} aria-label={`Open ${agent}`} onPointerDown={down}
          onPointerMove={(e) => {
            drag(e);
            pet(e);
          }}
          onPointerUp={up} onPointerCancel={up} onLostPointerCapture={up}>
          <RobotDrawing waves={waves} mood={pose} />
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
