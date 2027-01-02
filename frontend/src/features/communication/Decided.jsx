import { useState } from "react";
import { apiPost } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
import TaskCard, { Facts, Lines, Links, Quote } from "../../shared/components/TaskCard.jsx";
import { upper, when } from "../../shared/utils/when.js";
import { changeOf, TAGS } from "../actions/words.js";
import { factsOf } from "../changes/ChangeCard.jsx";
import { nameOf } from "../changes/words.js";

const LATE = "This request expired after 24 hours. Ask again in chat if you still need it.";

// What was confirmed, left or too late. `onSettled` and `onReopened` say what the user made of
// something that failed or that nobody knows about.
export default function Decided({ entry, onSettled, onReopened, chat }) {
  const { of, items } = entry;
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const unknown = items.filter((a) => a.status === "unknown");
  const open = unknown.length ? unknown : items.filter((a) => a.status === "failed");
  const one = items.length === 1 && items[0];
  const where = { gmail: "Gmail", teams: "Teams" }[open[0]?.connector] ?? "the ERP";

  async function decide(what, then) {
    setBusy(what);
    setError("");
    try {
      await apiPost(`/${of}/${what}`, { ids: open.map((a) => a.id) });
      await then();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy("");
    }
  }

  const again = (label) => (
    <Button busy={busy === "reopen"} disabled={busy !== ""} onClick={() => decide("reopen", onReopened)}>{label}</Button>
  );
  const sent = open.every((a) => /send|reply/.test(a.tool ?? ""));
  const info = (a) => (of === "actions"
    ? [`${[a.person, a.record].filter(Boolean).join(", ")}. ${changeOf(a)}`]
    : factsOf(a).filter(([, value]) => value).map(([name, value]) => `${name}: ${value}`));
  return (
    <TaskCard icon={entry.icon} title={entry.title} from={upper(when(entry.at))} tag={entry.tag} error={error}
      note={open.length > 0 ? "You’ll review it again before it runs."
        : items.some((a) => a.status === "expired") && LATE}
      buttons={unknown.length > 0 ? (
        <>
          <Button className="primary" busy={busy === "settle"} disabled={busy !== ""} onClick={() => decide("settle", onSettled)}>
            {sent ? "Mark as sent" : "Mark as done"}
          </Button>
          {again(sent ? "Send again" : "Try again")}
        </>
      ) : open.length > 0 && again("Try again")}>
      {unknown.length > 0 && <p className="notice">We couldn’t confirm this action. Check {where} before trying again to avoid duplicates.</p>}
      {one ? (
        <>
          {one.status === "failed" && one.result && <p className="notice error">{one.result}</p>}
          {one.text && <Quote>{one.text}</Quote>}
          <Facts rows={[
            ...(of === "actions"
              ? [["What changes", changeOf(one)], ["Person", one.person], ["Number", one.record]]
              : factsOf(one)),
            ["Result", one.status !== "failed" && one.result],
          ]} />
        </>
      ) : (
        <Lines label="What happened" items={items.map((a) => ({
          key: a.id,
          name: of === "actions" ? a.title : nameOf(a),
          info: [...info(a), a.text && `“${a.text}”`, ["done", "dismissed", "expired"].includes(a.status) && `${TAGS[a.status].text}. ${a.result}`]
            .filter(Boolean).join("\n"),
          warn: ["failed", "unknown", "running"].includes(a.status) && `${TAGS[a.status].text}. ${a.result}`,
        }))} />
      )}
      <Links>{chat}</Links>
    </TaskCard>
  );
}
