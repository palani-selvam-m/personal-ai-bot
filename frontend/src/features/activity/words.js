// The names the server records, in the words of the page. A name that is not here is shown as it is.
export const KINDS = {
  question: "Question in chat",
  weekly: "Weekly run",
  follow_up: "Follow-up",
  draft: "Draft for a colleague",
  answer: "Reply to a colleague",
  approval: "Approval",
  chain: "Question passed along the team",
  notes: "Notes about a chat",
};

const NAMES = {
  "follow_up:watch": "Follow-up: watched record",
  "follow_up:poll": "Follow-up: regular check",
  "follow_up:ask": "Follow-up: replies in Teams",
  "follow_up:colleague": "Follow-up: colleague's answer",
  "follow_up:chain": "Follow-up: question passed along the team",
  "follow_up:notice": "Follow-up: message to several people",
  "answer:send": "Reply to a colleague: sent",
  "answer:decline": "Reply to a colleague: declined",
  "approval:confirm": "Approval: confirmed",
  "approval:dismiss": "Approval: dismissed",
  "approval:settle": "Approval: the user saw that it was done",
  "approval:reopen": "Approval: to be tried again",
  "approval:ask again": "Follow-up to be asked again",
  "approval:start follow-up": "Follow-up started",
  "approval:stop follow-up": "Follow-up stopped",
  "approval:change follow-up": "Follow-up given another end",
};

const STEPS = {
  "stage:understand": "Understand what is meant",
  "stage:route": "Choose sources",
  "stage:recall": "Recall what was taught",
  "stage:supervise": "Plan",
  "stage:remember": "Remember what was taught",
  "stage:colleagues": "Ask colleagues' assistants",
  "stage:write": "Write the answer",
  "stage:save": "Save",
  "agent:task": "Task specialist",
  "agent:communication": "Communication specialist",
  "agent:autobot": "Autobot specialist",
  "ai:chat": "AI call",
  "ai:embeddings": "AI call: search memory",
  "ai:decide": "AI call: decide",
  "message:teams": "Send a Teams message",
  "colleague:answer at once": "Colleague's assistant answers",
  "colleague:question put": "Question put to a colleague",
  "question:chat": "Ask the assistant",
};

const EVENTS = { sign_in: "Signed in", sign_out: "Signed out", connect: "Connected", disconnect: "Disconnected" };
const FAILED = { sign_in: "Sign-in failed", connect: "Connecting failed" };
const SOURCES = { erp: "ERP", teams: "Teams", gmail: "Gmail", outlook: "Outlook", google: "Google", microsoft: "Microsoft", autobot: "Autobot" };

export const STATUS = {
  done: "Done",
  running: "Running",
  failed: "Failed",
  stopped: "Stopped",
  interrupted: "Interrupted",
};
export const BADGE = { failed: "failed", interrupted: "attention", stopped: "attention", running: "running", done: "done" };

// Kinds of errors that people meet, in plain words. Others keep their technical name.
const ERRORS = {
  NotCompleted: "cancelled or refused on the other side",
  AnotherBrowser: "another browser, or too late",
  TimeoutError: "took too long",
  GoogleRateLimitError: "Gemini's limit reached",
  RateLimitError: "OpenAI's limit reached",
  ToolError: "the source refused it",
  ConnectError: "could not be reached",
  ConnectionError: "could not be reached",
  unknown: "result not known",
};
export const why = (error) => ERRORS[error] || error;

export const appName = (name) => SOURCES[name] || name;
const source = (name) => name.replace(/^\w+/, (word) => SOURCES[word] || word);
export const plain = (name) => name.replace(/^(teams|gmail|outlook|autobot)_/, (all, from) => `${SOURCES[from]}: `).replaceAll("_", " ");
export const traceName = (t) => NAMES[`${t.kind}:${t.name}`] || KINDS[t.kind] || eventName(t);
export const eventName = (t) =>
  `${(t.status === "failed" && FAILED[t.kind]) || EVENTS[t.kind] || t.kind}${t.name === "app" ? "" : `: ${source(t.name)}`}`;

export function stepName(s) {
  if (s.kind === "connection") return `Connect to ${source(s.name)}`;
  if (s.kind === "tool") return SOURCES[s.name] ? `Connect to ${SOURCES[s.name]}` : `Look up: ${plain(s.name)}`;
  if (s.kind === "change") return `Change in the ERP: ${s.name}`;
  return STEPS[`${s.kind}:${s.name}`] || plain(s.name);
}

export const count = (n) => Math.round(n || 0).toLocaleString("en");
export function time(seconds) {
  if (seconds == null) return "–";
  if (seconds === 0) return "";
  if (seconds < 0.1) return `${Math.max(1, Math.round(seconds * 1000))} ms`;
  if (seconds < 60) return `${seconds.toFixed(1)} s`;
  return `${Math.floor(seconds / 60)} min ${Math.round(seconds % 60)} s`;
}
// Unknown is not the same as free, so it is never shown as $0.
export function money(cost, unpriced = 0) {
  if (cost == null || (!cost && unpriced)) return "no price";
  const text = `$${cost === 0 ? "0" : cost < 1 ? cost.toFixed(cost < 0.0001 ? 6 : 4) : cost.toLocaleString("en", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  return unpriced ? `${text} +` : text;
}
export const moment = (at) =>
  at ? new Date(at).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "–";
export const clock = (at, zone) => new Date(at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", timeZone: zone });
