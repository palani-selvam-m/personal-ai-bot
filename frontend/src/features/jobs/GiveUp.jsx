import { useId, useState } from "react";
import Button from "../../shared/components/Button.jsx";
import { when } from "./JobCard.jsx";

const HOUR = 60 * 60 * 1000;
const LONGEST = 14 * 24; // hours, which the server checks too
const LENGTHS = [[24, "1 day"], [72, "3 days"], [168, "1 week"]];

// As `after` in the backend's policy for jobs: nobody is there on a Sunday.
function endOf(hours) {
  const end = new Date(Date.now() + hours * HOUR);
  if (end.getDay() === 0) end.setDate(end.getDate() + 1);
  return end;
}

const local = (date) => new Date(date - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);

// What looks once at a certain time does not wait for anything.
export const canGiveUp = ({ kind, details }) =>
  ["ask", "colleague", "chain", "notice"].includes(kind) || (kind === "watch" && !details.only_at_end);

// What the server gets: nothing if the user left it as it was, null while a date is missing.
export function toSend(choice) {
  if (!choice) return {};
  if (choice.hours) return { give_up: { hours: choice.hours } };
  return choice.until ? { give_up: { until: new Date(choice.until).toISOString() } } : null;
}

// How long to wait. `value` is what the user chose, or null: then it is what the card came with.
export default function GiveUp({ job, value, onChange, disabled }) {
  const id = useId();
  const { hours, deadline, until, reminders = [] } = job.details;
  const given = new Date(deadline ?? until);
  const fixed = !hours; // a time the user named in the chat, or the longest there is
  const chosen = value ?? (fixed ? { until: local(given) } : { hours });
  const last = Math.max(0, ...reminders.map((r) => new Date(r.at)));
  const isDate = !chosen.hours;
  const end = isDate ? chosen.until && new Date(chosen.until) : endOf(chosen.hours);

  return (
    <fieldset className="give-up" disabled={disabled}>
      <legend>Give up after</legend>
      <div className="choices">
        {LENGTHS.map(([length, label]) => (
          <label key={length} className={chosen.hours === length ? "chosen" : ""}>
            <input type="radio" name={id} checked={chosen.hours === length}
              disabled={endOf(length) <= last} onChange={() => onChange({ hours: length })} />
            {label}
          </label>
        ))}
        <label className={isDate ? "chosen" : ""}>
          <input type="radio" name={id} checked={isDate}
            onChange={() => onChange({ until: local(end || given) })} />
          Pick a date
        </label>
      </div>
      {isDate && (
        <input type="datetime-local" aria-label="Give up at" value={chosen.until}
          min={local(new Date(Date.now() + HOUR))} max={local(new Date(Date.now() + LONGEST * HOUR))}
          onChange={(e) => onChange({ until: e.target.value })} />
      )}
      <small className="muted">
        {end ? `Waits until ${when(end)}.` : "Choose a date and time."}
        {last > 0 && " It has to be after the last reminder."}
      </small>
    </fieldset>
  );
}

// The same for something that is running already.
export function ChangeEnd({ job, save, onClose }) {
  const [choice, setChoice] = useState({ until: local(new Date(job.details.deadline ?? job.details.until)) });
  const sent = toSend(choice);
  return (
    <div className="change-end">
      <GiveUp job={job} value={choice} onChange={setChoice} />
      <div className="end">
        <Button onClick={onClose}>Keep as it was</Button>
        <Button className="primary" disabled={!sent} onClick={() => save(sent.give_up)}>Save</Button>
      </div>
    </div>
  );
}
