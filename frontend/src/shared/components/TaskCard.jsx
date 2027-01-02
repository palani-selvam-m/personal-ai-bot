import { useId } from "react";
import { ChevronIcon } from "./Icons.jsx";
import Initials from "./Initials.jsx";
import "./task.css";

// A person's initials, or a drawing of what it is about.
export function Face({ name, icon: Icon }) {
  return name
    ? <span className="face"><Initials name={name} look="soft" /></span>
    : <span className="face drawn" aria-hidden="true"><Icon /></span>;
}

// `tone`: "ok", "warn", "bad" or "plain".
export const Tag = ({ text, tone = "plain" }) => <span className={`tag ${tone}`}>{text}</span>;

// One thing in plain words: what it is, what it says, what the user can do. Everything else is
// under "More options". The same in the chat and under Communication.
export default function TaskCard({ name, icon, title, from, tag, error, children, buttons, note, more, moreLabel = "More options", moreOpen = false }) {
  return (
    <section className="task" aria-label={title}>
      <header>
        <Face name={name} icon={icon} />
        <div>
          <h3>{title}</h3>
          {from && <p>{from}</p>}
        </div>
        {tag && <Tag {...tag} />}
      </header>
      {error && <p className="notice error" role="alert">{error}</p>}
      {children}
      {(buttons || note) && (
        <footer>{buttons}{note && <span>{note}</span>}</footer>
      )}
      {more && (
        <details className="task-more" open={moreOpen || undefined}>
          <summary>{moreLabel} <ChevronIcon /></summary>
          <div>{more}</div>
        </details>
      )}
    </section>
  );
}

export const Quote = ({ children }) => <blockquote className="task-quote">“{children}”</blockquote>;

export const Say = ({ label, children }) => (
  <div className="task-say"><strong>{label}</strong><div>{children}</div></div>
);

// `rows`: [name, value] each. Those without a value are left out.
export function Facts({ rows }) {
  const shown = rows.filter((row) => row && row[1]);
  if (!shown.length) return null;
  return (
    <dl className="task-facts">
      {shown.map(([name, value], i) => <div key={i}><dt>{name}</dt><dd>{value}</dd></div>)}
    </dl>
  );
}

// Lines of a name and some words. With `isOn` and `toggle` each can be ticked.
// `items`: { key, name, info, warn, extra, toggles } each.
export function Lines({ label, items, isOn, toggle, disabled }) {
  const id = useId();
  return (
    <div className="task-list">
      <strong id={id}>{label}</strong>
      <ul aria-labelledby={id}>
        {items.map((item) => {
          const Row = toggle && item.toggles !== false ? "label" : "div";
          return (
            <li key={item.key}>
              <Row className="task-line">
                {Row === "label" && (
                  <input type="checkbox" checked={isOn(item.key)} disabled={disabled} onChange={() => toggle(item.key)} />
                )}
                <span>
                  <b>{item.name}</b>
                  {item.info && <span>{item.info}</span>}
                  {item.warn && <span className="warn">{item.warn}</span>}
                </span>
              </Row>
              {item.extra}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

// A few ways to do it, of which one is chosen. `options`: [value, text, disabled] each.
export function Choice({ label, options, value, onChange, disabled, children }) {
  const id = useId();
  return (
    <fieldset className="task-choice" disabled={disabled}>
      <legend>{label}</legend>
      <div>
        {options.map(([key, text, off]) => (
          <label key={key} className={key === value ? "chosen" : ""}>
            <input type="radio" name={id} checked={key === value} disabled={off} onChange={() => onChange(key)} />
            {text}
          </label>
        ))}
      </div>
      {children}
    </fieldset>
  );
}

// Where more about it can be read, in one line.
export const Links = ({ children }) => (children ? <div className="chips answered">{children}</div> : null);

export const Extra = ({ info, children }) => <div className="task-extra">{children}<span>{info}</span></div>;
