import { useOnce } from "../utils/useOnce.js";
import "./loader.css";

// Use this for everything that reaches the server or opens a tab: if `onClick` returns a promise,
// the button shows that it works and cannot be pressed again until it is done. `busy` is for a
// form, whose work is not started by the button itself.
export default function Button({ onClick, busy = false, disabled, className = "", children, ...rest }) {
  const [run, working] = useOnce(onClick ?? (() => {}));
  const on = working || busy;
  return (
    <button {...rest} className={`${className}${on ? " busy" : ""}`} disabled={disabled || on}
      aria-busy={on || undefined} onClick={onClick ? run : undefined}>
      {on && <span className="spinner" aria-hidden="true" />}
      {children}
    </button>
  );
}
