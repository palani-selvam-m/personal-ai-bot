import { CloseIcon, MinusIcon, ShrinkIcon, SquareIcon } from "../../shared/components/Icons.jsx";
import { desktop } from "../../shared/utils/desktop.js";
import "./desktop.css";

const BUTTONS = [
  ["shrink", "Shrink to the small chat", ShrinkIcon],
  ["minimize", "Minimise", MinusIcon],
  ["maximize", "Maximise", SquareIcon],
  ["close", "Close", CloseIcon],
];

// The full window has no frame of its own, so its buttons are in the line on top.
export default function WindowButtons() {
  return (
    <div className="window-buttons">
      {BUTTONS.map(([action, label, Icon]) => (
        <button key={action} className="tool-btn" aria-label={label} title={label}
          onClick={() => desktop.do(action)}>
          <Icon />
        </button>
      ))}
    </div>
  );
}
