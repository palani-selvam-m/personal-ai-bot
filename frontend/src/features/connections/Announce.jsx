import { useState } from "react";
import { apiPut } from "../../shared/api/client.js";
import Button from "../../shared/components/Button.jsx";
import { confirm } from "../../shared/components/Confirm.jsx";
import { BellIcon, BellOffIcon } from "../../shared/components/Icons.jsx";

const TOLD = {
  teams: "one-to-one messages and @mentions of you",
  gmail: "new email in your main inbox, without newsletters and promotions",
  outlook: "new email in your main inbox",
};
// Microsoft has no official way for this, so nobody turns it on without knowing.
const RISK = {
  teams: {
    title: "Turn on Teams notifications?",
    text: "Microsoft has no official way for this, so the app checks Teams for you again and again. Microsoft could limit or block your Teams account because of it.",
    action: "Turn on",
  },
};

// The bell of one connected app: whether the user is told of new messages there.
export default function Announce({ app, name, on, problem, save, refresh }) {
  const [clicked, setClicked] = useState(false);

  async function toggle() {
    if (!on && RISK[app] && !(await confirm(RISK[app]))) return;
    await save(() => apiPut("/arrivals/settings", { channel: app, on: !on }), refresh);
    setClicked(true);
  }

  const now = on ? `Notifications are on: ${TOLD[app]}.` : "Notifications are off.";
  return (
    <>
      <Button className={`icon-button source-bell${on ? " on" : ""}`} aria-pressed={on}
        aria-label={`Notifications from ${name}`} title={`${now} Click to turn ${on ? "off" : "on"}.`} onClick={toggle}>
        {on ? <BellIcon /> : <BellOffIcon />}
      </Button>
      <p className={`source-told${on && problem ? " bad" : ""}`} role="status">{on && problem ? problem : clicked && now}</p>
    </>
  );
}
