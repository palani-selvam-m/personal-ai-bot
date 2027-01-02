import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { readPreference, savePreference } from "../utils/preferences.js";
import "./edge.css";

const STEP = 16;
const HIDE = 130; // dragged this narrow, a side that can be hidden is hidden

// The edge between a side in the first column of a grid and what is next to it, to drag with the mouse, a
// finger or the arrow keys. The width goes to the CSS variable `--{name}-width`, so nothing else has to be
// drawn again meanwhile, and is remembered on this device. `share` is how much of the grid the side may take
// at most, which the CSS of the grid has to say as well.
export default function Edge({ name, label, least, most, normal, share, onHide }) {
  const within = (value, top = most) => Math.round(Math.max(least, Math.min(top, value)));
  const [width, setWidth] = useState(() => within(Number(readPreference(`${name}-width`)) || normal));
  const line = useRef(null);
  const drag = useRef(null);

  useLayoutEffect(() => {
    document.documentElement.style.setProperty(`--${name}-width`, `${width}px`);
  }, [name, width]);
  useEffect(() => () => document.documentElement.classList.remove("resizing"), []);

  const room = () => Math.max(least, Math.min(most, line.current.parentElement.clientWidth * share));
  const shown = () => Math.min(width, room());

  function keep(next) {
    setWidth(next);
    savePreference(`${name}-width`, String(next));
  }

  function start(event) {
    if (event.button !== 0) return;
    event.preventDefault(); // no text is selected meanwhile
    line.current.focus({ preventScroll: true });
    line.current.setPointerCapture(event.pointerId);
    drag.current = { x: event.clientX, from: shown() };
    document.documentElement.classList.add("resizing");
  }

  function move(event) {
    if (!drag.current) return;
    const wanted = drag.current.from + event.clientX - drag.current.x;
    if (onHide && wanted < HIDE) {
      end();
      keep(normal);
      onHide();
    } else if (event.clientX !== drag.current.x || drag.current.width) {
      drag.current.width = within(wanted, room());
      setWidth(drag.current.width);
    }
  }

  // Also when the system takes the pointer away.
  function end() {
    if (!drag.current) return;
    if (drag.current.width) savePreference(`${name}-width`, String(drag.current.width));
    drag.current = null;
    document.documentElement.classList.remove("resizing");
  }

  function press(event) {
    const next = { ArrowLeft: shown() - STEP, ArrowRight: shown() + STEP, Home: least, End: most }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    keep(within(next, room()));
  }

  return (
    <div ref={line} className="edge" role="separator" tabIndex={0} aria-orientation="vertical" aria-label={label}
      aria-valuenow={width} aria-valuemin={least} aria-valuemax={most}
      title="Drag to resize. Double-click to reset."
      onPointerDown={start} onPointerMove={move} onPointerUp={end} onLostPointerCapture={end}
      onDoubleClick={() => keep(normal)} onKeyDown={press} />
  );
}
