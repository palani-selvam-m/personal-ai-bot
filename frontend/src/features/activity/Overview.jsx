import { KINDS, count, moment, money, plain, time } from "./words.js";

function Tile({ label, value, note }) {
  return (
    <div className="card sum-tile">
      <span className="muted">{label}</span>
      <strong>{value}</strong>
      {note && <small className="muted">{note}</small>}
    </div>
  );
}

// `columns`: [title, what to show, is it a number]. `bar`: the number that the first column's bar shows.
function Table({ title, about, rows, columns, bar }) {
  const most = bar ? Math.max(...rows.map(bar), 0) : 0;
  return (
    <section className="card stack">
      <div>
        <h2>{title}</h2>
        {about && <p className="muted">{about}</p>}
      </div>
      {rows.length === 0 && <p className="muted">No activity in this period</p>}
      {rows.length > 0 && (
        <div className="sideways">
          <table className="figures">
            <thead>
              <tr>{columns.map(([name, , number]) => <th key={name} className={number ? "number" : ""}>{name}</th>)}</tr>
            </thead>
            <tbody>
              {rows.map((row, i) => (
                <tr key={i}>
                  {columns.map(([name, show, number], n) => (
                    <td key={name} className={number ? "number" : ""}>
                      {show(row)}
                      {n === 0 && most > 0 && (
                        <span className="share" aria-hidden="true"><i style={{ width: `${(100 * bar(row)) / most}%` }} /></span>
                      )}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export default function Overview({ data, onPerson }) {
  const t = data.totals;
  const cost = (r) => money(r.cost, r.unpriced);
  return (
    <>
      <div className="sums-row">
        <Tile label="Questions" value={count(t.questions)} note={`${count(t.people)} ${t.people === 1 ? "person" : "people"} active`} />
        <Tile label="Failed" value={count(t.failures)} note="requests of every kind" />
        <Tile label="Typical answer" value={time(t.typical)} note={t.slowest == null ? "" : `slowest ${time(t.slowest)}`} />
        <Tile label="AI tokens" value={count(t.input_tokens + t.output_tokens)}
          note={`${count(t.input_tokens)} in, ${count(t.output_tokens)} out, ${count(t.ai_calls)} calls`} />
        <Tile label="AI cost at list price" value={cost(t)} note={data.free ? "the free Gemini plan is used, so nothing is billed" : ""} />
        <Tile label="Rated good / bad" value={`${count(data.ratings.good)} / ${count(data.ratings.bad)}`}
          note={`${count(data.ratings.examples)} may be used as examples`} />
      </div>
      {t.unpriced > 0 && (
        <p className="notice">
          The price or the tokens of {count(t.unpriced)} AI {t.unpriced === 1 ? "call is" : "calls are"} not known. They are missing from the cost, marked with “+”.
        </p>
      )}
      {data.lost > 0 && (
        <p className="notice">{count(data.lost)} entries were lost since the app started, because the database could not be used.</p>
      )}
      <Table title="By person" about="AI use counts for the person whose assistant did the work, also when a colleague asked."
        rows={data.people} bar={(r) => r.cost} columns={[
          ["Person", (r) => <button className="link" onClick={() => onPerson(r)}>{r.person || "Local user"}</button>],
          ["Last sign-in", (r) => moment(r.last_sign_in)],
          ["Questions", (r) => count(r.questions), true],
          ["Failed", (r) => count(r.failures), true],
          ["Tokens", (r) => count(r.tokens), true],
          ["Cost", cost, true],
          ...(data.langfuse ? [["Code in Langfuse", (r) => <code>{r.code}</code>]] : []),
        ]} />
      <Table title="By kind of work" rows={data.work} bar={(r) => r.cost} columns={[
        ["Work", (r) => KINDS[r.name] || r.name],
        ["Times", (r) => count(r.calls), true],
        ["Average time", (r) => time(r.seconds), true],
        ["Tokens", (r) => count(r.tokens), true],
        ["Cost", cost, true],
      ]} />
      <Table title="By AI model" rows={data.models} bar={(r) => r.cost} columns={[
        ["Model", (r) => r.name || "unknown"],
        ["Calls", (r) => count(r.calls), true],
        ["Failed", (r) => count(r.failures), true],
        ["Tokens in", (r) => count(r.input_tokens), true],
        ["Tokens out", (r) => count(r.output_tokens), true],
        ["Cost", cost, true],
      ]} />
      <Table title="Lookups" about="Those that fail most often come first, then the slowest."
        rows={data.tools} bar={(r) => r.seconds} columns={[
          ["Lookup", (r) => plain(r.name)],
          ["Times", (r) => count(r.calls), true],
          ["Failed", (r) => count(r.failures), true],
          ["Average time", (r) => time(r.seconds), true],
          ["Slowest", (r) => time(r.slowest), true],
        ]} />
    </>
  );
}
