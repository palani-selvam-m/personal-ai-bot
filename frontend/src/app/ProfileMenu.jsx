import { useEffect, useRef, useState } from "react";
import { ERP_START } from "../features/connections/ErpCard.jsx";
import { UpDownIcon } from "../shared/components/Icons.jsx";
import Initials from "../shared/components/Initials.jsx";
import { openTab } from "../shared/utils/openTab.js";

// The user at the bottom of the rail: who they are, and what belongs to them.
export default function ProfileMenu({ me, name, go, onRobot, onSignOut }) {
  const { email, employee_id: employeeId, logins = [], role } = me;
  const [open, setOpen] = useState(false);
  const box = useRef(null);
  const shown = name || email || "You";

  // Closes on Escape and on a click anywhere else.
  useEffect(() => {
    if (!open) return undefined;
    const outside = (e) => !box.current.contains(e.target) && setOpen(false);
    const escape = (e) => {
      if (e.key !== "Escape") return;
      setOpen(false);
      box.current.querySelector("button").focus();
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [open]);

  const choose = (action) => () => {
    setOpen(false);
    action();
  };

  return (
    <div ref={box}>
      <button className="profile" onClick={() => setOpen(!open)} aria-expanded={open}
        aria-label={`Account: ${shown}`}>
        <Initials name={shown} look="brand" photo />
        <span className="who">
          <strong>{shown}</strong>
          <small>{[role, employeeId].filter(Boolean).join(" • ") || "Your work assistant"}</small>
        </span>
        <UpDownIcon />
      </button>
      {open && (
        <div className="profile-menu">
          <div className="about">
            <div>
              <strong>{shown}</strong>
              {employeeId && <code>{employeeId}</code>}
            </div>
            {email && <small>{email}</small>}
            {logins.length > 0 && <small>Signs in with {logins.join(", ")}</small>}
          </div>
          <button onClick={choose(() => go("connections"))}>Manage Connected Sources</button>
          <button onClick={choose(() => go("memory"))}>Memory &amp; Custom Rules</button>
          {employeeId && (
            <button onClick={choose(() => openTab(ERP_START))}>Re-verify ERP Identity</button>
          )}
          {onRobot && <button onClick={choose(onRobot)}>Get the Desktop Robot</button>}
          {/* Without sign-in there is nothing to sign out of. */}
          {email && <button className="danger" onClick={choose(onSignOut)}>Sign out</button>}
        </div>
      )}
    </div>
  );
}
