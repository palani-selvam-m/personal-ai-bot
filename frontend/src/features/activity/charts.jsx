import {
  Area, AreaChart, Bar, BarChart, BarStack, CartesianGrid, Cell, LabelList, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { count } from "./words.js";

const INK = { fill: "var(--text-secondary)", fontSize: 12 };
const MARGIN = { top: 18, right: 8, bottom: 0, left: 0 };

export function Legend({ series, line = false }) {
  return (
    <ul className="legend">
      {series.map(([key, name, color]) => <li key={key}><i className={line ? "line" : ""} style={{ background: color }} />{name}</li>)}
    </ul>
  );
}

function Tip({ active, payload, title, series, show, total }) {
  const row = active && payload?.[0]?.payload;
  if (!row) return null;
  const listed = series.filter(([key]) => row[key] != null);
  return (
    <div className="tip">
      <strong>{title(row)}</strong>
      {listed.length === 0 && <span>No answers</span>}
      {listed.map(([key, name, color]) => (
        <span key={key}><i style={{ background: color }} />{name}<b>{show(row[key])}</b></span>
      ))}
      {total && <span>All<b>{show(listed.reduce((sum, [key]) => sum + row[key], 0))}</b></span>}
    </div>
  );
}

// `rows`: one for each part of the time, with `label` below it. `onPick` gets the row that was clicked.
function picked(rows, onPick) {
  if (!onPick) return undefined;
  return (state, event) => {
    const row = rows[Number(state?.activeTooltipIndex ?? -1)];
    if (!row) return; // beside the bars: the click is for the card
    event?.stopPropagation?.();
    onPick(row);
  };
}

const grid = <CartesianGrid vertical={false} stroke="var(--chart-grid)" />;
const below = (
  <XAxis dataKey="label" tick={INK} tickLine={false} axisLine={{ stroke: "var(--chart-grid)" }} minTickGap={18} tickMargin={6} />
);

function Mark({ x, y, width, text, atEnd }) {
  return text ? <text className="mark" x={atEnd ? x + width : x + width / 2} y={y - 6} textAnchor={atEnd ? "end" : "middle"}>{text}</text> : null;
}

// `series`: [key, name, colour] from the bottom up. `mark`: text above a bar, or nothing.
export function Bars({ rows, series, title, show = count, tick = show, height = 230, onPick, mark, chosen, total = false, whole = false }) {
  const last = series.length - 1;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={rows} margin={MARGIN} maxBarSize={24} barCategoryGap="22%" onClick={picked(rows, onPick)}
        className={onPick ? "pickable" : ""}>
        {grid}
        {below}
        <YAxis tick={INK} tickLine={false} axisLine={false} width={52} tickFormatter={tick} allowDecimals={!whole} />
        <Tooltip cursor={{ fill: "var(--chart-hover)", stroke: "none" }} isAnimationActive={false}
          content={<Tip title={title} series={series} show={show} total={total} />} />
        <BarStack stackId="all" radius={[4, 4, 0, 0]}>
          {series.map(([key, name, color], n) => (
            <Bar key={key} dataKey={key} name={name} fill={color} isAnimationActive={false}
              stroke={series.length > 1 ? "var(--bg-card)" : "none"} strokeWidth={1}>
              {chosen && rows.map((row) => <Cell key={row.at} fillOpacity={row.at === chosen ? 1 : 0.35} />)}
              {/* Just after the range has changed, a label can still be for a bar that is gone. */}
              {mark && n === last && <LabelList content={(at) => <Mark {...at} atEnd={rows.length > 12 && at.index > rows.length - 4} text={at.index in rows && mark(rows[at.index])} />} />}
            </Bar>
          ))}
        </BarStack>
      </BarChart>
    </ResponsiveContainer>
  );
}

export function Lines({ rows, series, title, show, tick = show, height = 230, onPick }) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={rows} margin={MARGIN} onClick={picked(rows, onPick)} className={onPick ? "pickable" : ""}>
        {grid}
        {below}
        <YAxis tick={INK} tickLine={false} axisLine={false} width={52} tickFormatter={tick} />
        <Tooltip cursor={{ stroke: "var(--field-line)" }} isAnimationActive={false}
          content={<Tip title={title} series={series} show={show} />} />
        {series.map(([key, name, color]) => (
          <Line key={key} dataKey={key} name={name} stroke={color} strokeWidth={2} isAnimationActive={false}
            dot={alone(rows, key, color)} activeDot={{ r: 4, stroke: "var(--bg-card)", strokeWidth: 2 }} />
        ))}
      </LineChart>
    </ResponsiveContainer>
  );
}

// A value with nothing on either side makes no line, so it gets a dot; so does the newest one.
function alone(rows, key, color) {
  const has = (n) => rows[n]?.[key] != null;
  const newest = rows.findLastIndex((row) => row[key] != null);
  return ({ cx, cy, index }) =>
    has(index) && (index === newest || (!has(index - 1) && !has(index + 1)))
      ? <circle key={index} cx={cx} cy={cy} r={4} fill={color} stroke="var(--bg-card)" strokeWidth={2} /> : <g key={index} />;
}

// Only the shape of it: the number stands beside it, and the details have the axes.
export function Spark({ rows, value, color }) {
  return (
    <div className="spark" aria-hidden="true">
      <ResponsiveContainer width="100%" height={40}>
        <AreaChart data={rows.map((row) => ({ value: value(row) }))} margin={{ top: 4, right: 4, bottom: 2, left: 4 }} accessibilityLayer={false}>
          <YAxis hide domain={[0, "dataMax"]} />
          <Area dataKey="value" stroke={color} strokeWidth={2} fill={color} fillOpacity={0.12} isAnimationActive={false} />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const shade = (n, most) => (n ? Math.ceil((5 * n) / most) : 0);

// Questions by weekday and hour. Only the hours with questions, unless `full`.
export function Heat({ hours, full = false }) {
  if (!hours.length) return <p className="muted">No questions in the last 7 days</p>;
  const at = new Map(hours.map((h) => [`${h.day} ${h.hour}`, h.count]));
  const most = Math.max(...hours.map((h) => h.count));
  const first = full ? 0 : Math.min(...hours.map((h) => h.hour));
  const last = full ? 23 : Math.max(...hours.map((h) => h.hour));
  const columns = Array.from({ length: last - first + 1 }, (_, n) => first + n);
  return (
    <>
      <div className="sideways">
        <table className={`heat ${full ? "full" : ""}`}>
          <thead>
            <tr><th><span className="sr-only">Day</span></th>{columns.map((h) => <th key={h} scope="col">{h}</th>)}</tr>
          </thead>
          <tbody>
            {DAYS.map((name, n) => (
              <tr key={name}>
                <th scope="row">{name}</th>
                {columns.map((h) => {
                  const found = at.get(`${n + 1} ${h}`) ?? 0;
                  const says = `${name}, ${h}:00 to ${h + 1}:00: ${count(found)} ${found === 1 ? "question" : "questions"}`;
                  return <td key={h} className={`shade-${shade(found, most)}`} title={says}>{full ? found || "" : <span className="sr-only">{found}</span>}</td>;
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="heat-key muted">Fewer {[0, 1, 2, 3, 4, 5].map((n) => <i key={n} className={`shade-${n}`} />)} More questions</p>
    </>
  );
}

// Names with a number and a bar. With `onPick`, a name can be selected.
export function Ranked({ rows, name, value, show = count, color = "var(--chart-1)", onPick, chosen }) {
  const most = Math.max(...rows.map(value), 0);
  return (
    <ul className="ranked">
      {rows.map((row, i) => {
        const inside = (
          <>
            <span>{name(row)}</span><b>{show(value(row))}</b>
            <i aria-hidden="true"><u style={{ width: `${most ? (100 * value(row)) / most : 0}%`, background: color }} /></i>
          </>
        );
        return (
          <li key={row.user_id || row.name || i}>
            {onPick
              ? <button aria-pressed={chosen === undefined ? undefined : chosen === row.name} onClick={(e) => { e.stopPropagation(); onPick(row); }}>{inside}</button>
              : <div>{inside}</div>}
          </li>
        );
      })}
    </ul>
  );
}
