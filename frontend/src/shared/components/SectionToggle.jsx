import { useState } from "react";
import { readPreference, savePreference } from "../utils/preferences.js";
import { ChevronIcon } from "./Icons.jsx";

// A sidebar heading that shows and hides its section. The section stays mounted
// (app.css only hides it), so a sign-in in progress keeps running.
export default function SectionToggle({ name, children }) {
  const [open, setOpen] = useState(() => readPreference(`section:${name}`) !== "closed");

  function toggle() {
    savePreference(`section:${name}`, open ? "closed" : "open");
    setOpen(!open);
  }

  return (
    <h2>
      <button className="section-toggle" onClick={toggle} aria-expanded={open}>
        <ChevronIcon />
        {children}
      </button>
    </h2>
  );
}
