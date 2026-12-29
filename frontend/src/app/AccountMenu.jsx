import { useEffect, useRef, useState } from "react";
import Avatar from "../shared/components/Avatar.jsx";
import { GearIcon, LogOutIcon, TeamIcon } from "../shared/components/Icons.jsx";

// The signed-in user, at the top right: who they are, setup and sign out.
export default function AccountMenu({ me, name, onSetup, onSignOut }) {
  const { email, employee_id: employeeId, logins = [], may_edit_chart: mayEditChart } = me;
  const [open, setOpen] = useState(false);
  const box = useRef(null);

  // Closes on Escape and on a click anywhere else.
  useEffect(() => {
    if (!open) return undefined;
    const outside = (e) => !box.current.contains(e.target) && setOpen(false);
    const escape = (e) => e.key === "Escape" && setOpen(false);
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [open]);

  return (
    <div className="account-menu" ref={box}>
      <button className="account-button" onClick={() => setOpen(!open)} aria-expanded={open}
        aria-label="Account" title={email || name}>
        <Avatar name={name}>{(name || email).charAt(0).toUpperCase()}</Avatar>
      </button>
      {open && (
        <div className="account-panel">
          <p>
            {name && <strong>{name}</strong>}
            {email && <span>{email}</span>}
            {employeeId && <span>Employee {employeeId}</span>}
            {logins.length > 0 && <span>Signs in with {logins.join(", ")}</span>}
          </p>
          {/* Without sign-in there is nothing to set up or sign out of. */}
          {email && (
            <>
              <button onClick={onSetup}>
                <GearIcon /> Setup
              </button>
              {mayEditChart && (
                <a className="button" href="/admin">
                  <TeamIcon /> Team chart
                </a>
              )}
              <button onClick={onSignOut}>
                <LogOutIcon /> Sign out
              </button>
            </>
          )}
        </div>
      )}
    </div>
  );
}
