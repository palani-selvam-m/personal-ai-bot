import { useEffect, useRef } from "react";
import Initials from "../../shared/components/Initials.jsx";

export const optionId = (person) => `mention-${person.id}`;

// The people that fit what is typed after an @. The keys are handled by the chat box.
export default function MentionList({ people, active, onPick, onActive }) {
  const list = useRef(null);
  useEffect(() => {
    list.current.children[active]?.scrollIntoView({ block: "nearest" });
  }, [active]);
  return (
    <ul className="mentions" id="mentions" role="listbox" aria-label="People you can mention" ref={list}>
      {people.map((p, i) => (
        <li
          key={p.id}
          id={optionId(p)}
          role="option"
          aria-selected={i === active}
          aria-disabled={!p.ready}
          onMouseEnter={() => onActive(i)}
          onMouseDown={(e) => {
            e.preventDefault(); // the chat box keeps the cursor
            if (p.ready) onPick(p);
          }}
        >
          <Initials name={p.name} look="soft" />
          <span>
            <strong>{p.name}</strong>
            <small className="muted">{p.title}{!p.ready && " • Not on Autobot yet"}</small>
          </span>
        </li>
      ))}
    </ul>
  );
}
