import { useEffect, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { apiGet } from "../../shared/api/client.js";
import Loader from "../../shared/components/Loader.jsx";
import PageLink from "../../shared/components/PageLink.jsx";
import TaskCard, { Extra, Facts, Quote, Say } from "../../shared/components/TaskCard.jsx";
import { upper, when } from "../../shared/utils/when.js";
import { MARKDOWN } from "../chat/Message.jsx";
import { decisionOf, NAMES, outcomeOf } from "./names.js";
import Timeline from "./Timeline.jsx";

// What a colleague asked about the user, what was decided, and exactly what was said.
export default function Exchange({ line, go }) {
  const [texts, setTexts] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!line.id) return undefined; // from before the texts were kept
    let shown = true;
    apiGet(`/requests/log/${line.id}`)
      .then((found) => shown && setTexts(found))
      .catch((e) => shown && setError(e.message));
    return () => { shown = false; };
  }, [line.id]);

  const sources = line.requests.filter((r) => r !== "question").map((r) => NAMES[r] || r);
  const steps = texts?.steps ?? []; // older ones have none
  const from = [upper(when(line.at)), line.role, line.through && `Through ${line.through}`].filter(Boolean).join(". ");
  return (
    <TaskCard name={line.requester} {...outcomeOf(line)} from={from} error={error}
      note={line.id ? "Only you can read this here. It is deleted after 30 days." : "What was said was not kept."}
      more={line.outcome === "allowed" && (
        <Extra info="Opens Connections.">
          <PageLink to="connections" go={go} className="button">Manage sharing settings</PageLink>
        </Extra>
      )}>
      {line.id && !texts && !error && <Loader label="Loading" />}
      {texts && (
        <>
          {!steps.length && texts.question && <Quote>{texts.question}</Quote>}
          <Timeline steps={steps} question={texts.question} notes={{
            asked: line.through && `${line.requester} asked it first.`,
            mine: line.outcome === "allowed" && "You always share this, so you were not asked.",
          }} />
          {!steps.length && texts.answer && (
            <Say label={line.outcome === "answered" ? "You answered" : "Autobot answered"}>
              <div className="message assistant">
                <Markdown remarkPlugins={[remarkGfm]} components={MARKDOWN}>{texts.answer}</Markdown>
              </div>
            </Say>
          )}
        </>
      )}
      <Facts rows={[
        ["What happened", !steps.length && decisionOf(line)],
        ["Could search", !steps.length && sources.join(", ")],
        ["Why", !steps.length && texts?.note],
      ]} />
    </TaskCard>
  );
}
