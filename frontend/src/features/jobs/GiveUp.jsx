import { useState } from "react";
import Button from "../../shared/components/Button.jsx";
import { Choice } from "../../shared/components/TaskCard.jsx";
import { when } from "../../shared/utils/when.js";

const HOUR = 60 * 60 * 1000;
const LONGEST = 14 * 24; // hours, which the server checks too
const LENGTHS = [[24, "1 day"], [72, "3 days"], [168, "1 week"]];
const DATE = "date";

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

// What is chosen. `value` is what the user chose, or null: then it is what the card came with,
// a length or a time the user named in the chat.
function chosenOf({ details }, value) {
  return value ?? (details.hours ? { hours: details.hours } : { until: local(new Date(details.deadline ?? details.until)) });
}
export function endTime(job, value) {
  const { hours, until } = chosenOf(job, value);
  return hours ? endOf(hours) : until && new Date(until);
}

// How long to wait.
export default function GiveUp({ job, value, onChange, disabled }) {
  const { deadline, until, reminders = [] } = job.details;
  const chosen = chosenOf(job, value);
  const last = Math.max(0, ...reminders.map((r) => new Date(r.at)));
  const end = endTime(job, value);
  const other = chosen.hours && !LENGTHS.some(([hours]) => hours === chosen.hours);

  return (
    <Choice label={job.kind === "watch" ? "Watch for" : "Wait for a reply for"}
      disabled={disabled} value={chosen.hours || DATE}
      options={[
        ...LENGTHS.map(([hours, text]) => [hours, text, endOf(hours) <= last]),
        ...(other ? [[chosen.hours, `${chosen.hours} hours`]] : []),
        [DATE, "Until a date"],
      ]}
      onChange={(next) => onChange(next === DATE
        ? { until: local(end || new Date(deadline ?? until)) }
        : { hours: next })}>
      {!chosen.hours && (
        <input type="datetime-local" aria-label="Until" value={chosen.until}
          min={local(new Date(Date.now() + HOUR))} max={local(new Date(Date.now() + LONGEST * HOUR))}
          onChange={(e) => onChange({ until: e.target.value })} />
      )}
      <small className="muted">
        {end ? `That is until ${when(end)}.` : "Choose a date and time."}
        {last > 0 && " It has to be after the last reminder."}
      </small>
    </Choice>
  );
}

// The same for something that is running already.
export function ChangeEnd({ job, save }) {
  const [choice, setChoice] = useState(null);
  const now = choice ?? { until: local(new Date(job.details.deadline ?? job.details.until)) };
  const sent = toSend(now);
  return (
    <div>
      <GiveUp job={job} value={now} onChange={setChoice} />
      {choice && (
        <div className="end">
          <Button onClick={() => setChoice(null)}>Cancel</Button>
          <Button className="primary" disabled={!sent} onClick={() => save(sent.give_up).then(() => setChoice(null))}>Save</Button>
        </div>
      )}
    </div>
  );
}
