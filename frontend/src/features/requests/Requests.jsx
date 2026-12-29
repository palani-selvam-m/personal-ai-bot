import { useCallback, useEffect, useState } from "react";
import { apiGet, apiPost, apiPut } from "../../shared/api/client.js";
import {
  CheckIcon,
} from "../../shared/components/Icons.jsx";

const NAMES = {
  task_status: "Task status",
  messages_summary: "Messages summary",
  mail_summary: "Mail summary",
  view_attendance: "View attendance requests",
  approve_attendance: "Approve attendance",
  request_attendance: "Request attendance",
  attendance_status: "Attendance status",
  question: "Question",
};
const CHOICES = { off: "Never", ask: "Ask me each time", allow: "Always" };

export default function Requests() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");

  const load = useCallback(
    () => apiGet("/requests").then(setData).catch((e) => setError(e.message)),
    [],
  );

  useEffect(() => {
    load();
    const timer = setInterval(load, 15000); // requests arrive while the page is open
    return () => clearInterval(timer);
  }, [load]);

  async function run(action) {
    setError("");
    try {
      await action();
    } catch (e) {
      setError(e.message);
    }
    await load();
  }

  return (
    <main className="requests">
      <div>
        {error && <p className="notice error" role="alert">{error}</p>}
        {!data && !error && <p className="muted">Loading…</p>}
        {data && (
          <>
            <div className="card">
              <h3>Waiting for your approval</h3>
              {data.pending.length === 0 && <p className="muted">Nothing is waiting.</p>}
              {data.pending.map((r) => (
                <div key={r.id} className="waiting">
                  <span>{r.requester} asks for: {NAMES[r.request]}</span>
                  <button className="primary"
                    onClick={() => run(() => apiPost(`/requests/${r.id}`, { approve: true }))}>
                    <CheckIcon /> Approve
                  </button>
                  <button onClick={() => run(() => apiPost(`/requests/${r.id}`, { approve: false }))}>
                    Reject
                  </button>
                </div>
              ))}
            </div>
            <div className="card">
              <h3>What those above you may get</h3>
              {Object.entries(data.sharing).map(([request, choice]) => (
                <label key={request}>
                  {NAMES[request]}
                  <select value={choice}
                    onChange={(e) =>
                      run(() => apiPut("/requests/sharing", { request, choice: e.target.value }))
                    }>
                    {Object.entries(CHOICES).map(([value, label]) => (
                      <option key={value} value={value}>{label}</option>
                    ))}
                  </select>
                </label>
              ))}
            </div>
            <div className="card">
              <h3>Who asked about you</h3>
              {data.log.length === 0 && <p className="muted">No requests yet.</p>}
              {data.log.map((r, i) => (
                <p key={i} className="muted">
                  {new Date(r.at).toLocaleString()}: {r.requester}, {NAMES[r.request] || r.request},{" "}
                  {r.outcome.replace("_", " ")}
                </p>
              ))}
            </div>
          </>
        )}
      </div>
    </main>
  );
}
