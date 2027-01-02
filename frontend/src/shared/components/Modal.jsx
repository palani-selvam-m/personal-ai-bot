import { useEffect, useRef } from "react";
import { CloseIcon } from "./Icons.jsx";

// The browser's own dialog: it keeps the focus inside and closes on Escape.
export default function Modal({ title, onClose, small = false, wide = false, children }) {
  const box = useRef(null);
  useEffect(() => {
    const dialog = box.current;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog ref={box} className={`modal${small ? " small" : ""}${wide ? " wide" : ""}`} aria-label={title}
      onCancel={(e) => { e.preventDefault(); onClose(); }}>
      <header>
        <h2>{title}</h2>
        <button type="button" className="tool-btn" onClick={onClose} aria-label="Close">
          <CloseIcon />
        </button>
      </header>
      <div>{children}</div>
    </dialog>
  );
}
