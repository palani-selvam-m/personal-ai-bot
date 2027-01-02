import { useDecisions } from "../actions/useDecisions.js";
import { overall, TAGS } from "../actions/words.js";
import Button from "../../shared/components/Button.jsx";
import Loader from "../../shared/components/Loader.jsx";
import TaskCard, { Facts, Lines, Links, Quote } from "../../shared/components/TaskCard.jsx";
import { useKept } from "../../shared/utils/useKept.js";
import { askTitle, buttonsOf, iconOf, nameOf, overTitle, textLabel } from "./words.js";

const LONGEST = 4000;
const PLACES = { teams: "Chat", erp: "Record", gmail: "Email" };

// What it is about, looked up by the server and not told by the AI.
export const factsOf = (c) => [
  [PLACES[c.connector] ?? "Where", c.place],
  ...c.details.map(([name, value]) => [name, value || "empty"]),
];

const warn = (c) =>
  c.status === "waiting" && [
    !c.checked && "Some details couldn’t be verified. Review before approving.",
    c.kind === "final" && "This can’t be undone.",
  ].filter(Boolean).join(" ");

// What the bot wanted to do and may not do without a click. Exactly what is shown is done.
export default function ChangeCard({ items, ids, version, onChange, onDecided, from, chat }) {
  const { all, waiting, selected: ticked, isChosen, toggle, decide, busy, loaded, error } = useDecisions({
    path: "/changes", items, ids, version, onChange, onDecided,
    advice: "Look there before you try again.",
  });
  const [texts, setTexts] = useKept("texts of changes", {}); // messages the user edited, by ID
  const one = all.length === 1 && all[0]; // needs no tick: its buttons say what happens
  const selected = one ? waiting : ticked;
  const written = (c) => texts[c.id] ?? c.text;
  const empty = selected.some((c) => c.text && !written(c).trim());
  const by = new Map(all.map((c) => [c.id, c]));
  const field = (c, label) => (
    <textarea rows={c.connector === "gmail" ? 5 : 3} maxLength={LONGEST} value={written(c)} disabled={busy !== ""}
      aria-label={label} onChange={(e) => setTexts({ ...texts, [c.id]: e.target.value })} />
  );

  function confirm() {
    const edited = selected.filter((c) => c.text && written(c) !== c.text);
    return decide("confirm", selected, { texts: Object.fromEntries(edited.map((c) => [c.id, written(c)])) });
  }

  const [yes, no] = buttonsOf(selected, one);
  return (
    <TaskCard icon={iconOf(all)} from={from} error={error}
      title={waiting.length ? askTitle(waiting) : all.length ? overTitle(all) : "Changes"}
      tag={!waiting.length && TAGS[overall(all)]}
      note={waiting.length > 0 && "Nothing happens until you approve."}
      buttons={waiting.length > 0 && (
        <>
          <Button className="primary" busy={busy === "confirm"} disabled={busy !== "" || !selected.length || empty}
            onClick={confirm}>
            {yes}
          </Button>
          <Button disabled={busy !== ""} busy={busy === "dismiss"} onClick={() => decide("dismiss", waiting)}>{no}</Button>
        </>
      )}>
      {!loaded && !error && <Loader label="Loading" />}
      {one && warn(one) && <p className="notice">{warn(one)}</p>}
      {one && <Facts rows={[...factsOf(one), ["Result", one.result]]} />}
      {one && one.text && (one.status === "waiting"
        ? <label className="labelled">{textLabel(one)}{field(one)}</label>
        : <Quote>{one.text}</Quote>)}
      {all.length > 1 && (
        <Lines label={waiting.length ? "Only selected items will be updated" : "What it was"} disabled={busy !== ""}
          isOn={(id) => isChosen(by.get(id))} toggle={(id) => toggle(by.get(id))}
          items={all.map((c) => ({
            key: c.id,
            name: nameOf(c),
            toggles: c.status === "waiting",
            info: [
              ...factsOf(c).filter(([, value]) => value).map(([name, value]) => `${name}: ${value}`),
              c.status !== "waiting" && c.text && `“${c.text}”`,
              c.status !== "waiting" && `${TAGS[c.status].text}. ${c.result}`,
            ].filter(Boolean).join("\n"),
            warn: warn(c),
            extra: c.text && c.status === "waiting" && field(c, `Text: ${c.title}, ${c.place}`),
          }))} />
      )}
      <Links>{chat}</Links>
    </TaskCard>
  );
}
