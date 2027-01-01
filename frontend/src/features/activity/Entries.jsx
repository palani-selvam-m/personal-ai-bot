import { useEffect, useState } from "react";
import Button from "../../shared/components/Button.jsx";
import Loader from "../../shared/components/Loader.jsx";
import { apiGet } from "../../shared/api/client.js";
import Trace from "./Trace.jsx";
import { BADGE, STATUS, count, moment, money, time, traceName, why } from "./words.js";

// A list that goes on page by page. `path` has everything that is asked for.
export default function Entries({ path, version, events = false }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [open, setOpen] = useState("");
  const [other, setOther] = useState(null); // a linked request that is not in this list

  useEffect(() => {
    let shown = true;
    setData(null);
    setError("");
    setOther(null);
    apiGet(path).then((d) => shown && setData(d), (e) => shown && setError(e.message));
    return () => { shown = false; };
  }, [path, version]);

  async function next() {
    try {
      const last = data.items[data.items.length - 1].id;
      const page = await apiGet(`${path}&before=${last}`);
      setData((d) => ({ ...page, items: [...d.items, ...page.items] }));
    } catch (e) {
      setError(e.message);
    }
  }

  function show(trace) {
    const listed = data.items.some((t) => t.id === trace.id);
    setOther(listed ? null : trace);
    setOpen(trace.id);
    if (listed) document.getElementById(`t-${trace.id}`)?.scrollIntoView({ block: "center" });
  }

  const row = (t) => (
    <li key={t.id} id={`t-${t.id}`}>
      <button className="entry" aria-expanded={events ? undefined : open === t.id} disabled={events}
        onClick={() => setOpen(open === t.id ? "" : t.id)}>
        <span className="what">
          <strong>{traceName(t)}</strong>
          <small>{t.person || (t.user_id ? "Local user" : "Not known who")} · {moment(t.started_at)}{t.error && ` · ${why(t.error)}`}</small>
        </span>
        {!events && (
          <span className="sums">
            {time(t.seconds)}{t.ai_calls > 0 && <> · {count(t.input_tokens + t.output_tokens)} tokens · {money(t.cost, t.unpriced)}</>}
          </span>
        )}
        {t.rating && <span className={`badge ${t.rating === "up" ? "done" : "failed"}`}>{t.rating === "up" ? "Good" : "Bad"} answer</span>}
        <span className={`badge ${BADGE[t.status]}`}>{STATUS[t.status]}</span>
      </button>
      {open === t.id && <Trace id={t.id} onOpen={show} />}
    </li>
  );

  return (
    <section className="card entries">
      {error && <p className="notice error" role="alert">{error}</p>}
      {!data && !error && <Loader label="Reading the entries" />}
      {data?.items.length === 0 && <p className="muted">Nothing in this time.</p>}
      {other && <ul className="linked">{row(other)}</ul>}
      {data && <ul>{data.items.map(row)}</ul>}
      {data?.more && <Button onClick={next}>Show earlier ones</Button>}
    </section>
  );
}
