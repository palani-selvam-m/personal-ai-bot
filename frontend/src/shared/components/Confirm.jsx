import { useEffect, useRef, useState } from "react";
import Modal from "./Modal.jsx";

let show = null; // set while the page is open

// Asks before something is done: `if (!(await confirm({ title, text, action }))) return;`
// Never use window.confirm: it stops the whole page, and Chrome can hang if it opens during a drag.
export function confirm(question) {
  return new Promise((answer) => (show ? show({ ...question, answer }) : answer(false)));
}

function Question({ title, text, action, danger, onAnswer }) {
  const cancel = useRef(null);
  useEffect(() => cancel.current.focus(), []); // so that Enter alone never deletes anything
  return (
    <Modal title={title} onClose={() => onAnswer(false)} small>
      {text && <p className="steps">{text}</p>}
      <div className="end">
        <button ref={cancel} type="button" onClick={() => onAnswer(false)}>Cancel</button>
        <button type="button" className={danger ? "primary danger" : "primary"} onClick={() => onAnswer(true)}>
          {action}
        </button>
      </div>
    </Modal>
  );
}

// Once for the whole app, so that the question stays open if what asked it is drawn anew.
export default function ConfirmHost() {
  const [asked, setAsked] = useState(null);
  useEffect(() => {
    show = (next) =>
      setAsked((before) => {
        before?.answer(false);
        return next;
      });
    return () => {
      show = null;
    };
  }, []);
  if (!asked) return null;
  return (
    <Question {...asked} onAnswer={(yes) => {
      setAsked(null);
      asked.answer(yes);
    }} />
  );
}
