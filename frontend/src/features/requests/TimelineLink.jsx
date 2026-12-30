import { useEffect, useState } from "react";
import { apiGet } from "../../shared/api/client.js";
import { ErpLogo, GmailLogo, TeamsLogo } from "../../shared/components/Icons.jsx";
import Modal from "../../shared/components/Modal.jsx";
import { NAMES } from "./names.js";
import Timeline from "./Timeline.jsx";

const LOGOS = { task_status: ErpLogo, messages_summary: TeamsLogo, mail_summary: GmailLogo };

// Who the answer came from, and where they had it: only places in which something was found.
function origins(steps) {
  const found = new Map();
  for (const s of steps) {
    const kept = found.get(s.name) ?? { places: new Set(), self: false };
    if (s.kind === "looked" && s.found !== "none") s.places.forEach((p) => kept.places.add(p));
    if (s.kind === "sent") kept.self = true;
    if (kept.places.size || kept.self) found.set(s.name, kept);
  }
  return [...found];
}

// Under an answer that came from others, like the sources under any other: who gave it, through
// whom, and the whole way on demand. `job` where it is at hand, otherwise only its `id`.
export default function TimelineLink({ job: given, id }) {
  const [read, setRead] = useState(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (!id) return undefined;
    let shown = true;
    // Extra to the answer above: if it cannot be read, that still stands on its own.
    apiGet(`/jobs?ids=${id}`).then((d) => shown && setRead(d.items[0] ?? null)).catch(() => {});
    return () => { shown = false; };
  }, [id]);

  const job = given ?? read;
  if (!job?.steps?.length) return null;
  const from = origins(job.steps);
  const names = from.map(([name]) => name);
  const through = [...new Set(job.steps.filter((s) => s.kind === "passed" && !s.mine).map((s) => s.name))]
    .filter((name) => !names.includes(name));
  return (
    <>
    <div className="chips answered">
      {from.length > 0 && <span>Answered by</span>}
      {from.map(([name, { places, self }]) => [
        ...[...places].map((place) => {
          const Logo = LOGOS[place];
          return <span key={name + place} className="chip">{Logo && <Logo />}{name}: {NAMES[place] || place}</span>;
        }),
        self && <span key={name} className="chip">{name}: own reply</span>,
      ])}
      {through.length > 0 && <span>through {through.join(", ")}</span>}
      <button type="button" className="link brand" onClick={() => setOpen(true)}>View timeline →</button>
    </div>
      {open && (
        <Modal title="How this was answered" onClose={() => setOpen(false)}>
          <section className="told"><div>
            <small className="muted">You asked</small>
            <blockquote>{job.details.question}</blockquote>
          </div></section>
          <section aria-label="Timeline">
            <h3 className="caps">Timeline</h3>
            <Timeline steps={job.steps} asker open />
          </section>
        </Modal>
      )}
    </>
  );
}
