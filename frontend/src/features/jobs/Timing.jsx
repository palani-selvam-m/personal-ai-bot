import { useId } from "react";
import "./timing.css";

export function spokenTiming({ every, cron, timing, until }) {
  if (cron.length) return timing || cron.join(", ");
  if (!every) return until ? `Once, ${new Date(until).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}` : "Once";
  if (every % 60) return `Every ${every} minutes`;
  return every === 60 ? "Every hour" : `Every ${every / 60} hours`;
}

// As the field for a date and time wants it: the local time, without a zone.
function local(time) {
  if (!time) return "";
  const at = new Date(time);
  return new Date(at - at.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

export const startTiming = ({ every, cron, until }) => ({
  how: cron.length ? "cron" : every ? "every" : "once",
  every: String(every || 60),
  cron: cron.join("; "),
  until: local(until),
});

// What the server gets, or null while something is missing. It checks the limits itself.
export function toSend({ how, every, cron, until }) {
  const end = until ? new Date(until).toISOString() : null;
  const minutes = Number(every);
  const times = cron.split(";").map((text) => text.trim()).filter(Boolean);
  if (how === "every") return Number.isInteger(minutes) && minutes > 0 && end ? { every: minutes, cron: [], until: end } : null;
  if (how === "cron") return times.length ? { every: 0, cron: times, until: end } : null;
  return end ? { every: 0, cron: [], until: end } : null;
}

// Free choice of when to check. No list of allowed times.
export default function Timing({ value, onChange, onCancel, disabled }) {
  const id = useId();
  const set = (key) => (e) => onChange({ ...value, [key]: e.target.value });
  return (
    <fieldset className="timing" disabled={disabled}>
      <label htmlFor={`${id}how`}>Check</label>
      <select id={`${id}how`} value={value.how} onChange={set("how")}>
        <option value="every">Every … minutes</option>
        <option value="cron">Custom schedule (cron)</option>
        <option value="once">Once</option>
      </select>
      {value.how === "every" && (
        <>
          <label htmlFor={`${id}every`}>Minutes</label>
          <input id={`${id}every`} type="number" min="15" step="1" value={value.every} onChange={set("every")} />
        </>
      )}
      {value.how === "cron" && (
        <>
          <label htmlFor={`${id}cron`}>Times</label>
          <span>
            <input id={`${id}cron`} value={value.cron} placeholder="0 9-18 * * 1-5" spellCheck="false" onChange={set("cron")} />
            <small className="muted">Minute, hour, day, month, weekday. Several with a semicolon.</small>
          </span>
        </>
      )}
      <label htmlFor={`${id}until`}>{value.how === "once" ? "When" : "Until"}</label>
      <input id={`${id}until`} type="datetime-local" value={value.until} onChange={set("until")} />
      <small className="muted note">At least 15 minutes apart, for at most 14 days. Once a day or less can go on without an end.</small>
      <button type="button" className="link" onClick={onCancel}>Cancel</button>
    </fieldset>
  );
}
