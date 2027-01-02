import { ErpLogo, GmailLogo, OutlookLogo, TeamsLogo } from "../../shared/components/Icons.jsx";

export const LEVELS = { look: "View only", ask: "Always ask", some: "Ask for important actions" };

export const SHARING = {
  allow: ["Share automatically", "They get an answer right away"],
  ask: ["Ask me first", "They get an answer once you approve it"],
  off: ["Don’t share", "They’re told that you don’t share this"],
};

// Everything in which the apps differ, in the order they are shown. The page itself is the same for all.
// `levels`: what each of LEVELS means there; without it Autobot can only read. `shares`: the kind of
// question that others may ask about it. `told`: what the notifications are about.
export const APPS = {
  teams: {
    name: "Microsoft Teams",
    about: "Your chats and groups",
    what: "chats",
    Logo: TeamsLogo,
    can: ["Find and sum up your chats", "Send messages for you", "Tell you about new messages"],
    levels: {
      look: "Reads your chats, never sends or changes anything",
      ask: "Shows you every message before it’s sent",
      some: "Sends messages right away, asks before it deletes one or removes someone",
    },
    shares: "messages_summary",
    told: "one-to-one messages and @mentions of you",
    // Microsoft has no official way for this, so nobody turns it on without knowing.
    risk: "Microsoft has no official way for this, so the app checks Teams for you again and again. Microsoft could limit or block your Teams account because of it.",
  },
  erp: {
    name: "ERP",
    about: "Your projects and tasks",
    what: "tasks",
    Logo: ErpLogo,
    can: ["Look up your projects and tasks", "Update tasks for you"],
    levels: {
      look: "Reads your tasks, never changes anything",
      ask: "Shows you every change before it’s made",
      some: "Updates tasks right away, asks before it approves, submits or cancels",
    },
    shares: "task_status",
  },
  gmail: {
    name: "Gmail",
    about: "Your email",
    what: "email",
    Logo: GmailLogo,
    can: ["Find and sum up your email", "Write, sort and send email for you", "Tell you about new email"],
    levels: {
      look: "Reads your email, never sends or changes anything",
      ask: "Shows you everything before it’s done",
      some: "Drafts and sorts right away, asks before it sends or deletes",
    },
    shares: "mail_summary",
    told: "new email in your main inbox, without newsletters and promotions",
  },
  outlook: {
    name: "Outlook",
    about: "Your office email",
    what: "email",
    Logo: OutlookLogo,
    can: ["Find and sum up your office email"],
    shares: "mail_summary",
    told: "new email in your main inbox",
  },
};

export const nameOf = (app, me) => (app === "erp" && me.company ? `${me.company} ERP` : APPS[app].name);

export const STATES = {
  connected: "Connected",
  disconnected: "Not connected",
  not_configured: "Setup required",
  broken: "Sign-in expired",
  error: "Not reachable",
};
export const isUsable = (item) => ["connected", "error"].includes(item?.status);
export const needsLook = (item) => ["broken", "error"].includes(item.status);

// Whose account it is, as far as that is known.
export function accountOf({ status, name, detail }, me) {
  if (name === "erp" && me.employee_id) return `Signed in as employee ${me.employee_id}`;
  if (name !== "erp" && detail && status !== "error") return `Signed in as ${detail}`;
  return APPS[name].about;
}

// What is wrong with it, in words that say what to do.
export function problemOf({ status, name, detail }, me) {
  if (status === "broken") return "Your sign-in has expired, so Autobot can’t use it right now. Reconnect to continue.";
  if (status === "error") return detail || "It couldn’t be reached. Please try again later.";
  if (status !== "not_configured") return "";
  if (me.enabled) return `${nameOf(name, me)} isn’t set up yet. Contact your administrator.`;
  // Without a sign-in to the app, the one user is the administrator.
  return name === "teams" ? "The Teams MCP isn’t installed. See README, then restart." : "";
}
