import { useState } from "react";
import { Bars, Heat, Legend, Lines, Ranked } from "./charts.jsx";
import { DONE_FAILED, LOOKUPS, SPEEDS, dollars, rowsOf, seconds } from "./Dashboard.jsx";
import Entries from "./Entries.jsx";
import { GROUPS, RANGES, cost, failedShare, percent, span, worstFirst } from "./figures.js";
import Table from "./Table.jsx";
import { KINDS, STATUS, count, moment, plain, time, why } from "./words.js";

const TALL = 300;
const LENGTHS = { 0: "Up to 5 s", 5: "5 to 10 s", 10: "10 to 20 s", 20: "20 to 30 s", 30: "30 to 60 s", 60: "1 to 2 min", 120: "More than 2 min" };
const kindOf = (name) => KINDS[name] || name;
const reason = (name) => (name ? sentence(why(name)) : "Cut off by a restart");
const sentence = (text) => text[0].toUpperCase() + text.slice(1);

function Card({ title, about, children }) {
  return (
    <section className="card panel still">
      <header><h2>{title}</h2></header>
      {about && <p className="muted">{about}</p>}
      {children}
    </section>
  );
}

// The same numbers as a chart, for whoever reads better from a table.
function AsTable({ rows, title, columns }) {
  return (
    <details className="as-table">
      <summary>Show as a table</summary>
      <Table rows={[...rows].reverse()} columns={[["Time", title], ...columns]} />
    </details>
  );
}

function Sums({ items }) {
  return (
    <dl className="sums-list">
      {items.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}
    </dl>
  );
}

const query = (wanted) =>
  Object.entries(wanted).filter(([, v]) => v !== "" && v != null).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join("&");

// The requests of the part that was clicked, or of the whole range.
function List({ title, about, data, part, ...wanted }) {
  const when = part ? { since: part.at, until: part.until } : { since: data.since };
  return (
    <section className="list-part">
      <h2>{title}</h2>
      {about && <p className="muted">{about}</p>}
      <Entries path={`/activity/requests?${query({ ...when, ...wanted })}`} />
    </section>
  );
}

function Select({ label, value, onChange, all, options }) {
  return (
    <label>{label}
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">{all}</option>
        {options.map(([key, name]) => <option key={key} value={key}>{name}</option>)}
      </select>
    </label>
  );
}

function PartSelect({ rows, title, part, onPart }) {
  // The part may have left the range while the page was open.
  const listed = part && !rows.some((r) => r.at === part.at) ? [part, ...rows] : rows;
  return (
    <Select label="Time" value={part?.at ?? ""} all="All of it" options={[...listed].reverse().map((r) => [r.at, title(r)])}
      onChange={(at) => onPart(listed.find((r) => r.at === at) ?? null)} />
  );
}

function Requests({ data, range, rows, title, part, onPart, person, onPerson }) {
  const [kind, setKind] = useState("");
  const [status, setStatus] = useState("");
  const { totals, ratings } = data;
  return (
    <>
      <Sums items={[
        ["Requests", count(totals.requests)], ["Questions", count(totals.questions)], ["Failed", count(totals.failures)],
        ["People active", count(totals.people)], ["Rated good / bad", `${count(ratings.good)} / ${count(ratings.bad)}`],
        ["May be used as examples", count(ratings.examples)],
      ]} />
      <Card title="Requests over time" about={`Everyone's. ${RANGES[range].each}. Click a bar to see its requests below.`}>
        <Legend series={DONE_FAILED} />
        <Bars rows={rows} series={DONE_FAILED} title={title} height={TALL} whole onPick={onPart} chosen={part?.at} />
        <AsTable rows={rows} title={title} columns={[
          ["Questions", (r) => count(r.questions), true], ["All requests", (r) => count(r.requests), true],
          ["Failed", (r) => count(r.failures), true],
        ]} />
      </Card>
      <Card title="Kinds of work">
        <Table rows={[...data.work].sort((a, b) => b.requests - a.requests)} bar={(r) => r.requests} columns={[
          ["Work", (r) => <button className="link" onClick={() => setKind(r.name)}>{kindOf(r.name)}</button>],
          ["Requests", (r) => count(r.requests), true], ["Failed", (r) => count(r.failures), true],
          ["Average time", (r) => time(r.seconds / r.requests), true],
        ]} />
      </Card>
      <div className="filters">
        <PartSelect {...{ rows, title, part, onPart }} />
        <Select label="Person" value={person} onChange={onPerson} all="Everyone" options={data.people.map((p) => [p.user_id, p.person || "Local user"])} />
        <Select label="Kind" value={kind} onChange={setKind} all="All" options={Object.entries(KINDS)} />
        <Select label="Result" value={status} onChange={setStatus} all="All" options={[...Object.entries(STATUS), ["bad", "Failed or interrupted"]]} />
      </div>
      <List title={part ? title(part) : RANGES[range].last} about="Who, when and how long. Never what was asked or answered."
        {...{ data, part, person, kind, status }} />
    </>
  );
}

function Failures({ data, range, rows, title, part, onPart }) {
  const [error, setError] = useState(null); // "" is a reason too: cut off
  const { totals } = data;
  const series = [["failures", "Failed", "var(--chart-failed)"]];
  return (
    <>
      <Sums items={[["Failed", count(totals.failures)], ["Of all requests", percent(failedShare(totals))]]} />
      <div className="panels uneven">
        <Card title="Failed requests over time" about={`${RANGES[range].each}. Click a bar to see what failed.`}>
          <Bars rows={rows} series={series} title={title} height={TALL} whole onPick={onPart} chosen={part?.at} />
          <AsTable rows={rows} title={title} columns={[
            ["Failed", (r) => count(r.failures), true], ["Of all", (r) => percent(failedShare(r)), true],
          ]} />
        </Card>
        <Card title="Why they failed" about={`${RANGES[range].last}. Click a reason to see its requests.`}>
          {data.reasons.length === 0 && <p className="muted">Nothing failed in this period</p>}
          <Ranked rows={data.reasons} name={(r) => reason(r.name)} value={(r) => r.count} color="var(--chart-failed)"
            chosen={error} onPick={(r) => setError(error === r.name ? null : r.name)} />
        </Card>
      </div>
      <div className="filters">
        <PartSelect {...{ rows, title, part, onPart }} />
        <label>Reason
          <select value={error === null ? "*" : error} onChange={(e) => setError(e.target.value === "*" ? null : e.target.value)}>
            <option value="*">All</option>
            {data.reasons.map((r) => <option key={r.name} value={r.name}>{reason(r.name)}</option>)}
          </select>
        </label>
      </div>
      <List title={part ? title(part) : RANGES[range].last} about="Select a request to see it step by step."
        data={data} part={part} {...(error === "" ? { status: "interrupted" } : { status: "bad", error })} />
    </>
  );
}

function AnswerTime({ data, range, rows, title }) {
  const { totals } = data;
  const lengths = data.lengths.map((l) => ({ ...l, at: l.from, label: LENGTHS[l.from] }));
  return (
    <>
      <Sums items={[["Typical", time(totals.typical)], ["Slow", time(totals.slow)], ["Slowest", time(totals.slowest)]]} />
      <Card title="Answer time" about="Half of the answers are faster than “typical”. 1 in 20 is slower than “slow”. Only questions in chat that were answered.">
        <Legend series={SPEEDS} line />
        <Lines rows={rows} series={SPEEDS} title={title} show={time} tick={seconds} height={TALL} />
        <AsTable rows={rows} title={title} columns={[
          ["Typical", (r) => time(r.typical), true], ["Slow", (r) => time(r.slow), true], ["Questions", (r) => count(r.questions), true],
        ]} />
      </Card>
      <Card title="How long the answers took" about="How many answers were that fast.">
        <Bars rows={lengths} series={[["count", "Answers", "var(--chart-1)"]]} title={(r) => r.label} whole mark={(r) => (r.count ? count(r.count) : "")} />
      </Card>
      <List title="The slowest answers" about={`${RANGES[range].last}. Select one to see where the time went.`}
        data={data} kind="question" status="done" slowest="true" />
    </>
  );
}

function Cost({ data, range, rows, title }) {
  const { totals } = data;
  const used = GROUPS.filter(([key]) => rows.some((r) => r[key] > 0));
  return (
    <>
      <Sums items={[
        ["Cost at list price", cost(totals)], ["AI calls", count(totals.ai_calls)],
        ["Tokens in", count(totals.input_tokens)], ["Tokens out", count(totals.output_tokens)],
        ["Cost of one request", totals.requests ? cost({ cost: totals.cost / totals.requests, unpriced: totals.unpriced }) : "–"],
      ]} />
      {data.free && <p className="notice">The free Gemini plan is used, so nothing is billed.</p>}
      {totals.unpriced > 0 && (
        <p className="notice">
          The price or the tokens of {count(totals.unpriced)} AI {totals.unpriced === 1 ? "call is" : "calls are"} not known. They are missing from the cost, marked with “+”.
        </p>
      )}
      <Card title="Cost by kind of work" about={`At list price. ${RANGES[range].each}.`}>
        <Legend series={used} />
        <Bars rows={rows} series={used} title={title} show={dollars} height={TALL} total />
        <AsTable rows={rows} title={title} columns={[
          ...used.map(([key, name]) => [name, (r) => dollars(r[key]), true]), ["All", cost, true],
        ]} />
      </Card>
      <div className="panels">
        <Card title="By kind of work">
          <Table rows={data.work.filter((w) => w.ai_calls)} bar={(r) => r.cost} columns={[
            ["Work", (r) => kindOf(r.name)], ["Requests", (r) => count(r.requests), true],
            ["Tokens", (r) => count(r.input_tokens + r.output_tokens), true], ["Cost", cost, true],
          ]} />
        </Card>
        <Card title="By AI model">
          <Table rows={data.models} bar={(r) => r.cost} columns={[
            ["Model", (r) => r.name || "unknown"], ["Calls", (r) => count(r.calls), true], ["Failed", (r) => count(r.failures), true],
            ["Tokens", (r) => count(r.input_tokens + r.output_tokens), true], ["Cost", cost, true],
          ]} />
        </Card>
      </div>
      <Card title="By person" about="It counts for the person whose assistant did the work, also when a colleague asked.">
        <Long rows={[...data.people].filter((p) => p.tokens).sort((a, b) => b.cost - a.cost)} bar={(r) => r.cost} columns={[
          ["Person", (r) => r.person || "Local user"], ["Tokens", (r) => count(r.tokens), true], ["Cost", cost, true],
        ]} />
      </Card>
    </>
  );
}

// A long table begins with the first few.
function Long({ rows, ...rest }) {
  const [all, setAll] = useState(false);
  return (
    <>
      <Table rows={all ? rows : rows.slice(0, 10)} {...rest} />
      {rows.length > 10 && <button className="link" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${count(rows.length)}`}</button>}
    </>
  );
}

function Hours({ data }) {
  const sum = (key) => Object.values(data.hours.reduce((all, h) => {
    all[h[key]] = { name: h[key], count: (all[h[key]]?.count ?? 0) + h.count };
    return all;
  }, {})).sort((a, b) => b.count - a.count)[0];
  const [day, hour] = [sum("day"), sum("hour")];
  const DAYS = ["", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
  return (
    <>
      {day && <Sums items={[["Busiest day", DAYS[day.name]], ["Busiest hour", `${hour.name}:00 to ${hour.name + 1}:00`]]} />}
      <Card title="Questions by weekday and hour" about={`Times are in ${data.zone}.`}>
        <Heat hours={data.hours} full />
      </Card>
    </>
  );
}

function Lookups({ data, range, rows, title }) {
  const [lookup, setLookup] = useState("");
  const [bad, setBad] = useState(false);
  const pick = (name, failed) => { setLookup(name); setBad(failed); };
  const times = LOOKUPS[1];
  const state = LOOKUPS.at(-1);
  const series = [["failed_lookups", "Failed lookups", "var(--chart-failed)"]];
  return (
    <>
      <Card title="Failed lookups over time" about={`${RANGES[range].each}. A lookup can fail and the answer still be complete.`}>
        <Bars rows={rows} series={series} title={title} whole />
        <AsTable rows={rows} title={title} columns={[
          ["Lookups", (r) => count(r.lookups), true], ["Failed", (r) => count(r.failed_lookups), true],
        ]} />
      </Card>
      <Card title="All lookups" about="“Slow” is more than twice as long as in the 7 days before. Click a name to see the requests that used it.">
        <Table rows={worstFirst(data.tools)} bar={(r) => r.typical} columns={[
          ["Lookup", (r) => <button className="link" onClick={() => pick(r.name, false)}>{plain(r.name)}</button>],
          times,
          ["Failed", (r) => (r.failures ? <button className="link" onClick={() => pick(r.name, true)}>{count(r.failures)}</button> : "0"), true],
          ["Typical", (r) => time(r.typical), true],
          ["Usually", (r) => time(r.usual), true],
          ["Slowest", (r) => time(r.slowest), true],
          state,
        ]} />
      </Card>
      {lookup && (
        <List key={`${lookup} ${bad}`} title={`${bad ? "Requests where it failed" : "Requests that used it"}: ${plain(lookup)}`}
          data={data} lookup={lookup} status={bad ? "bad" : ""} />
      )}
    </>
  );
}

function People({ data, onPerson }) {
  return (
    <Card title="Everyone who used Autobot" about="Click a name to see their requests. AI use counts for the person whose assistant did the work.">
      <Table rows={data.people} bar={(r) => r.questions} columns={[
        ["Person", (r) => <button className="link" onClick={() => onPerson(r)}>{r.person || "Local user"}</button>],
        ["Questions", (r) => count(r.questions), true], ["Failed", (r) => count(r.failures), true],
        ["Tokens", (r) => count(r.tokens), true], ["Cost", cost, true],
        ["Last sign-in", (r) => moment(r.last_sign_in)],
        ...(data.langfuse ? [["Code in Langfuse", (r) => <code>{r.code}</code>]] : []),
      ]} />
    </Card>
  );
}

// The pages below /activity: [title, what it shows].
export const DETAILS = {
  requests: ["Requests", Requests],
  failures: ["Failed requests", Failures],
  time: ["Answer time", AnswerTime],
  cost: ["AI cost", Cost],
  hours: ["Busiest hours", Hours],
  lookups: ["Lookups", Lookups],
  people: ["People", People],
};

export function Detail({ name, data, range, onOpenPerson, ...rest }) {
  const Show = DETAILS[name][1];
  const title = (row) => span(row, range, data.zone);
  return <Show {...{ data, range, title }} rows={rowsOf(data, range)} {...rest} {...(name === "people" && { onPerson: onOpenPerson })} />;
}
