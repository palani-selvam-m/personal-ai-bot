import Button from "../../shared/components/Button.jsx";
import { TaskIcon } from "../../shared/components/Icons.jsx";
import Loader from "../../shared/components/Loader.jsx";
import TaskCard, { Facts, Lines, Links } from "../../shared/components/TaskCard.jsx";
import { useDecisions } from "./useDecisions.js";
import { askTitle, buttonOf, changeOf, overall, overTitle, TAGS } from "./words.js";

const look = (a) => a.needs_attention && a.status === "waiting" && "Review this carefully.";

// Changes the assistant suggests. Nothing happens to a record until the button is pressed.
// `items` are the suggestions, or for a reopened chat only their `ids`.
export default function ActionCard({ items, ids, version, onChange, onDecided, from, chat }) {
  const { all, waiting, selected: ticked, isChosen, toggle, decide, busy, loaded, error } = useDecisions({
    path: "/actions", items, ids, version, onChange, onDecided,
    startsOn: (a) => !a.needs_attention,
    advice: "Check the ERP before you try again.",
  });
  const one = all.length === 1 && all[0]; // needs no tick: its buttons say what happens
  const selected = one ? waiting : ticked;
  const by = new Map(all.map((a) => [a.id, a]));

  return (
    <TaskCard icon={TaskIcon} from={from} error={error}
      title={waiting.length ? askTitle(waiting) : all.length ? overTitle(all) : "Changes in the ERP"}
      tag={!waiting.length && TAGS[overall(all)]}
      note={waiting.length > 0 && "This can’t be undone automatically."}
      buttons={waiting.length > 0 && (
        <>
          <Button className="primary" busy={busy === "confirm"} disabled={busy !== "" || !selected.length}
            onClick={() => decide("confirm", selected)}>
            {buttonOf(selected, waiting)}
          </Button>
          <Button disabled={busy !== ""} busy={busy === "dismiss"} onClick={() => decide("dismiss", waiting)}>
            Cancel
          </Button>
        </>
      )}>
      {!loaded && !error && <Loader label="Loading" />}
      {one && look(one) && <p className="notice">{look(one)}</p>}
      {one && (
        <Facts rows={[
          ["What changes", changeOf(one)],
          ["Person", one.person],
          ["Number", one.record],
          ["Why", one.reason],
          ["Result", one.result],
        ]} />
      )}
      {all.length > 1 && (
        <Lines label={waiting.length ? "Only selected items will be updated" : "In the ERP"} disabled={busy !== ""}
          isOn={(id) => isChosen(by.get(id))} toggle={(id) => toggle(by.get(id))}
          items={all.map((a) => ({
            key: a.id,
            name: a.title,
            toggles: a.status === "waiting",
            info: [
              `${[a.person, a.record].filter(Boolean).join(", ")}. ${changeOf(a)}`,
              a.status === "waiting" ? a.reason && `Why: ${a.reason}` : `${TAGS[a.status].text}. ${a.result}`,
            ].filter(Boolean).join("\n"),
            warn: look(a),
          }))} />
      )}
      <Links>{chat}</Links>
    </TaskCard>
  );
}
