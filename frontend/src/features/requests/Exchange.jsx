import { useEffect, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { apiGet } from "../../shared/api/client.js";
import Initials from "../../shared/components/Initials.jsx";
import Loader from "../../shared/components/Loader.jsx";
import Modal from "../../shared/components/Modal.jsx";
import { RobotFace } from "../../shared/components/Robot.jsx";
import { MARKDOWN } from "../chat/Message.jsx";
import { DECISIONS, NAMES } from "./names.js";
import Timeline from "./Timeline.jsx";

// What a colleague's assistant asked about the user, what was decided, and exactly what was said.
export default function Exchange({ line, onClose }) {
  const [texts, setTexts] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let shown = true;
    apiGet(`/requests/log/${line.id}`)
      .then((found) => shown && setTexts(found))
      .catch((e) => shown && setError(e.message));
    return () => { shown = false; };
  }, [line.id]);

  const from = [line.requester, line.role].filter(Boolean).join(" • ");
  const sources = line.requests.filter((r) => r !== "question").map((r) => NAMES[r] || r);
  const steps = texts?.steps ?? []; // older ones have none
  return (
    <Modal title="Conversation between assistants" onClose={onClose}>
      <p className="muted">{new Date(line.at).toLocaleString()}</p>
      {error && <p className="notice error" role="alert">{error}</p>}
      {!texts && !error && <Loader label="Opening the conversation" />}
      {texts && (
        <>
          <section className="told">
            <Initials name={line.requester} look="soft" />
            <div>
              <small className="muted">{from}, through {line.through || "their assistant"}</small>
              {texts.question && <blockquote>{texts.question}</blockquote>}
            </div>
          </section>
          {steps.length > 0 && (
            <section aria-label="Timeline">
              <h3 className="caps">Timeline</h3>
              <Timeline steps={steps} open notes={{
                received: line.through && `${line.requester} asked it first.`,
                looked: line.outcome === "allowed" && "You always share this, so you were not asked.",
              }} />
            </section>
          )}
          {!steps.length && <section className="decision">
            <strong>{DECISIONS[line.outcome] ?? line.outcome}</strong>
            {sources.length > 0 && <span className="muted">Could look in: {sources.join(", ")}</span>}
            {texts.note && <span className="muted">{texts.note}</span>}
          </section>}
          {!steps.length && texts.answer && (
            <section className="told">
              <span className="speaker" aria-hidden="true"><RobotFace /></span>
              <div>
                <small className="muted">
                  {line.outcome === "answered" ? "You replied" : "Your assistant replied"}
                </small>
                <div className="message assistant">
                  <Markdown remarkPlugins={[remarkGfm]} components={MARKDOWN}>{texts.answer}</Markdown>
                </div>
              </div>
            </section>
          )}
          <small className="muted">Only you can read this here. It is deleted after 30 days.</small>
        </>
      )}
    </Modal>
  );
}
