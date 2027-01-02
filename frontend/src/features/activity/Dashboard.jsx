import PageLink from "../../shared/components/PageLink.jsx";
import { Bars, Heat, Legend, Lines, Ranked, Spark } from "./charts.jsx";
import { GROUPS, RANGES, STATE, costs, failedShare, finding, moved, percent, span, tick, worstFirst } from "./figures.js";
import Table from "./Table.jsx";
import { appName, clock, count, plain, time } from "./words.js";

const SHOWN = 5;
export const DONE_FAILED = [["done", "Done", "var(--chart-1)"], ["failures", "Failed", "var(--chart-failed)"]];
export const SPEEDS = [["typical", "Typical", "var(--chart-1)"], ["slow", "Slow", "var(--chart-2)"]];
export const dollars = (n) => {
  const digits = n < 0.1 && n > 0 ? 3 : 2;
  return `$${n.toLocaleString("en", { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
};
export const seconds = (n) => (n >= 60 ? `${Math.round(n / 6) / 10} min` : `${Math.round(n)} s`);

// The parts of the time, with what the charts need.
export const rowsOf = (data, range) =>
  data.parts.map((p) => ({ ...p, ...costs(p), done: p.requests - p.failures - p.running, label: tick(p, range, data.zone) }));

// What is being done at this moment, and how each app is doing.
function Now({ data, go }) {
  const apps = new Map(data.apps.map((a) => [a.name, a]));
  const names = ["ai", "erp", "teams", "gmail", ...(apps.has("outlook") ? ["outlook"] : [])];
  return (
    <section className="card now" aria-label="Right now">
      <div>
        <span>Running now</span>
        <strong>{count(data.running.count)}</strong>
        <small>{data.running.count ? `since ${clock(data.running.since, data.zone)}` : "no requests"}</small>
      </div>
      <div>
        <span>People online</span>
        <strong>{count(data.online)}</strong>
        <small>with Autobot open</small>
      </div>
      {names.map((name) => {
        const app = apps.get(name);
        const [word, badge] = STATE[app?.state ?? "quiet"];
        return (
          <PageLink key={name} to={name === "ai" ? "activity/cost" : "activity/lookups"} go={go}>
            <span>{name === "ai" ? "AI" : appName(name)}</span>
            <span className={`badge ${badge}`}>{word}</span>
            <small>{app ? `${time(app.typical)} typical` : "in the last hour"}</small>
          </PageLink>
        );
      })}
    </section>
  );
}

function Attention({ data, range, go, onPart }) {
  const found = data.attention;
  if (!found.length) return <p className="notice ok">Everything looks good. Nothing needs a look.</p>;
  const failed = found.find((f) => f.what === "failures");
  return (
    <div className="notice look" role="status">
      <p>
        <strong>{found.length === 1 ? "One thing needs a look" : `${found.length} things need a look`}</strong>{" "}
        {found.map((f) => finding(f, range, data.zone)).join(". ")}.
      </p>
      {failed
        ? <button className="link" onClick={() => onPart("failures", failed)}>See the {count(failed.failures)} failures</button>
        : <PageLink className="link" go={go} to={found[0].name === "ai" ? "activity/cost" : "activity/lookups"}>See the details</PageLink>}
    </div>
  );
}

function Tile({ to, go, label, value, change, before, rows, of, color = "var(--chart-1)" }) {
  return (
    <PageLink to={`activity/${to}`} go={go} className="card metric">
      <span className="muted">{label}</span>
      <span className="metric-line">
        <strong>{value}</strong>
        {change && (
          <span className={`change ${change.mood || ""}`} title={`Compared with ${before}`}>
            <span aria-hidden="true">{change.up ? "↑" : "↓"}</span>
            <span className="sr-only">{change.up ? "up" : "down"}</span> {change.text}
          </span>
        )}
      </span>
      <Spark rows={rows} value={of} color={color} />
    </PageLink>
  );
}

// The whole card opens its details. The link in the heading is for the keyboard, and what can be
// clicked inside the card keeps its own click.
function Panel({ to, go, title, about, children }) {
  return (
    <section className="card panel" onClick={() => go(`activity/${to}`)}>
      <header>
        <h2>{title}</h2>
        <PageLink to={`activity/${to}`} go={go} className="link more" aria-label={`Details: ${title}`}
          onClickCapture={(e) => e.stopPropagation()}>Details ›</PageLink>
      </header>
      {about && <p className="muted">{about}</p>}
      {children}
    </section>
  );
}

// Health at a glance: every card opens its details.
export default function Dashboard({ data, range, go, onPart, onPerson }) {
  const { totals, before, zone } = data;
  const words = RANGES[range];
  const rows = rowsOf(data, range);
  const title = (row) => span(row, range, zone);
  const most = Math.max(...rows.map((r) => r.failures));
  const worst = most > 0 ? rows.find((r) => r.failures === most).at : null;
  const people = data.people.filter((p) => p.questions).slice(0, SHOWN);
  const used = GROUPS.filter(([key]) => rows.some((r) => r[key] > 0));
  const tile = { go, rows, before: words.before };
  return (
    <>
      <Attention data={data} range={range} go={go} onPart={onPart} />
      <Now data={data} go={go} />
      <div className="metrics">
        <Tile {...tile} to="requests" label="Questions" value={count(totals.questions)}
          change={moved("questions", totals, before)} of={(r) => r.questions} />
        <Tile {...tile} to="failures" label="Failed requests" value={percent(failedShare(totals))}
          change={moved("failed", totals, before)} of={(r) => failedShare(r)} color="var(--chart-failed)" />
        <Tile {...tile} to="time" label="Typical answer" value={time(totals.typical)}
          change={moved("time", totals, before)} of={(r) => r.typical} />
        <Tile {...tile} to="cost" label="AI cost" value={dollars(totals.cost) + (totals.unpriced ? " +" : "")}
          change={moved("cost", totals, before)} of={(r) => r.cost} />
      </div>
      <div className="panels">
        <Panel to="requests" go={go} title="Requests" about={`${words.each}. Click a bar to see its requests.`}>
          <Legend series={DONE_FAILED} />
          <Bars rows={rows} series={DONE_FAILED} title={title} whole onPick={(row) => onPart("requests", row)}
            mark={(row) => (row.at === worst ? `${count(row.failures)} failed` : "")} />
        </Panel>
        <Panel to="time" go={go} title="Answer time" about="Half of the answers are faster than “typical”. 1 in 20 is slower than “slow”.">
          <Legend series={SPEEDS} line />
          <Lines rows={rows} series={SPEEDS} title={title} show={time} tick={seconds} />
        </Panel>
        <Panel to="cost" go={go} title="AI cost by kind of work" about={`At list price. ${words.each}.`}>
          <Legend series={used} />
          <Bars rows={rows} series={used} title={title} show={dollars} total />
        </Panel>
        <Panel to="hours" go={go} title="Busiest hours" about="Questions by weekday and hour, last 7 days">
          <Heat hours={data.hours} />
        </Panel>
        <Panel to="lookups" go={go} title="Lookups" about="What needs a look comes first.">
          <Table rows={worstFirst(data.tools).slice(0, SHOWN)} columns={LOOKUPS} />
        </Panel>
        <Panel to="people" go={go} title="Most active people" about="By questions. Click a name to see their requests.">
          {people.length === 0 && <p className="muted">No questions in this period</p>}
          <Ranked rows={people} name={(p) => p.person || "Local user"} value={(p) => p.questions} onPick={onPerson} />
        </Panel>
      </div>
    </>
  );
}

const state = (row) => <span className={`badge ${STATE[row.state][1]}`}>{STATE[row.state][0]}</span>;
export const LOOKUPS = [
  ["Lookup", (r) => plain(r.name)],
  ["Times", (r) => count(r.calls), true],
  ["Failed", (r) => count(r.failures), true],
  ["Typical", (r) => time(r.typical), true],
  ["State", state],
];
