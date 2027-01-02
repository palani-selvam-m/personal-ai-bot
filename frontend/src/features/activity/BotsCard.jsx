import { useState } from "react";
import { apiPut } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
import { clock } from "./words.js";

// Stops assistants from answering each other, or lets them go on.
export default function BotsCard({ state }) {
  const [error, setError] = useState("");
  if (!state) return null;
  const { paused, by_hand, until } = state;

  async function set(next) {
    setError("");
    await apiPut("/activity/bots", { paused: next }).catch((e) => setError(e.message));
  }

  return (
    <section className="card bots-card">
      <div>
        <h2>
          Automatic replies between assistants{" "}
          <span className={`badge ${paused ? "attention" : "done"}`}>{paused ? "Paused" : "On"}</span>
        </h2>
        <p className="muted">
          {by_hand
            ? "Someone paused this. It stays paused until someone turns it on again."
            : paused
              ? `It failed several times in a row, so it paused by itself. One question is tried after ${clock(until)}.`
              : "It pauses by itself for 10 minutes if it fails 5 times in a row."}{" "}
          While it is paused, questions go to the person. Everyone's own chat goes on.
        </p>
        {error && <p className="notice error" role="alert">{error}</p>}
      </div>
      <Button className={paused ? "primary" : ""} onClick={() => set(!paused)}>
        {paused ? "Turn on again" : "Pause"}
      </Button>
    </section>
  );
}
