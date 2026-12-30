import { useEffect, useState } from "react";
import Loader from "../../shared/components/Loader.jsx";
import { apiGet } from "../../shared/api/client.js";
import { STATUS, count, moment, money, stepName, time, traceName, why } from "./words.js";

// In the order they began, each below the step it was done for.
function tree(steps, parent = "", depth = 0) {
  return steps
    .filter((s) => s.parent_id === parent)
    .sort((a, b) => new Date(a.started_at) - new Date(b.started_at))
    .flatMap((s) => [{ ...s, depth }, ...tree(steps, s.id, depth + 1)]);
}

function more(s) {
  const parts = [];
  if (s.kind === "ai" && s.model) parts.push(s.model);
  if (s.first_words != null) parts.push(`first words after ${time(s.first_words)}`);
  if (s.waited > 0.05) parts.push(`${time(s.waited)} waiting for our request limit`);
  if (s.cached_tokens) parts.push(`${count(s.cached_tokens)} in from cache`);
  if (s.thinking_tokens) parts.push(`${count(s.thinking_tokens)} out for thinking`);
  if (s.status !== "done") parts.push(`${STATUS[s.status]}${s.error ? ` (${why(s.error)})` : ""}`);
  return parts.join(" · ");
}

// Everything that was done for one request, on one line of time.
export default function Trace({ id, onOpen }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let shown = true;
    apiGet(`/activity/requests/${id}`).then((d) => shown && setData(d), (e) => shown && setError(e.message));
    return () => { shown = false; };
  }, [id]);

  if (error) return <p className="notice error" role="alert">{error}</p>;
  if (!data) return <Loader label="Opening the steps" />;

  const began = new Date(data.started_at).getTime();
  const steps = tree(data.steps);
  const whole = Math.max(data.seconds, 0.001,
    ...steps.map((s) => (new Date(s.started_at) - began) / 1000 + s.seconds));
  const place = (s) => {
    const left = Math.min(99.5, Math.max(0, (new Date(s.started_at) - began) / 10 / whole));
    return { left: `${left}%`, width: `${Math.max(0.5, Math.min(100 - left, (100 * s.seconds) / whole))}%` };
  };
  const others = [...new Set(steps.map((s) => s.user_id))].length > 1;
  const link = (t) => (
    <button className="link" onClick={() => onOpen(t)}>{traceName(t)}, {moment(t.started_at)}</button>
  );

  return (
    <div className="trace">
      {data.cause && <p>Began with: {link(data.cause)}</p>}
      {steps.length === 0 && (
        <p className="muted">{data.kind === "question" || data.ai_calls ? "The steps are deleted after 90 days." : "This was a single step."}</p>
      )}
      {steps.length > 0 && (
        <div className="sideways">
          <table className="figures steps-table">
            <thead>
              <tr><th>Step</th><th className="line">When, over {time(whole)}</th><th className="number">Time</th>
                <th className="number">Tokens in / out</th><th className="number">Cost</th></tr>
            </thead>
            <tbody>
              {steps.map((s) => (
                <tr key={s.id} className={s.status === "done" ? "" : "bad"}>
                  <td style={{ paddingLeft: `${0.2 + s.depth * 1.2}rem` }}>
                    {stepName(s)}{others && s.kind === "colleague" && s.person ? ` (${s.person})` : ""}
                    {more(s) && <small>{more(s)}</small>}
                  </td>
                  <td className="line">
                    <span className="track" title={`${stepName(s)}: ${time(s.seconds)}`}>
                      <i className={s.kind === "ai" ? "ai" : ""} style={place(s)} />
                    </span>
                  </td>
                  <td className="number">{time(s.seconds)}</td>
                  <td className="number">{s.kind === "ai" ? (s.input_tokens == null ? "–" : `${count(s.input_tokens)} / ${count(s.output_tokens)}`) : ""}</td>
                  <td className="number">{s.kind === "ai" ? money(s.cost) : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {steps.length > 0 && <p className="key muted"><i className="ai" /> AI call <i /> everything else</p>}
      {data.led_to.length > 0 && (
        <div>
          <p>What it led to:</p>
          <ul>{data.led_to.map((t) => <li key={t.id}>{link(t)}</li>)}</ul>
        </div>
      )}
      <p className="muted">
        Trace <code>{data.id}</code>
        {data.langfuse && <> · <a href={data.langfuse} target="_blank" rel="noreferrer">Open in Langfuse ↗</a></>}
      </p>
    </div>
  );
}
