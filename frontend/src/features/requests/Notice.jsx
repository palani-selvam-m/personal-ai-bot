import { useState } from "react";
import { apiPost } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
import TaskCard, { Quote } from "../../shared/components/TaskCard.jsx";
import { desktop } from "../../shared/utils/desktop.js";
import { useKept } from "../../shared/utils/useKept.js";
import { fromLine } from "./Question.jsx";

const GOT_IT = "Got it.";

// A message from someone above. One click confirms it, and a reply is possible.
export default function Notice({ item, run }) {
  const [reply, setReply] = useKept(`reply ${item.id}`, "");
  const [error, setError] = useState("");
  const typed = reply.trim();

  const send = async () => setError(await run(
    async () => {
      await apiPost(`/requests/${item.id}`, { send: true, text: typed || GOT_IT });
      desktop?.report({ mood: "sent" });
    },
    { text: typed ? `Your reply was sent to ${item.from}` : `${item.from} has been notified that you read this`, good: true },
  ));

  return (
    <TaskCard name={item.from} title={`Message from ${item.from}`} from={fromLine(item, "reply")} error={error}
      note={`${item.from.split(" ")[0]} sees ${typed ? "your reply" : "that you read it"}.`}
      buttons={<Button className="primary" onClick={send}>{typed ? "Send reply" : "Mark as read"}</Button>}>
      <Quote>{item.question}</Quote>
      <label className="labelled">
        Reply (optional)
        <textarea rows={2} value={reply} maxLength={4000} onChange={(e) => setReply(e.target.value)} />
      </label>
    </TaskCard>
  );
}
