export const NAMES = {
  task_status: "ERP tasks and projects",
  messages_summary: "Teams chats",
  mail_summary: "Work email",
  view_attendance: "View attendance requests",
  approve_attendance: "Approve attendance",
  request_attendance: "Request attendance",
  attendance_status: "Attendance status",
  question: "A question",
};

const NOT = { text: "Not answered" };
// What became of a question about the user: as a title, and with a tag.
const OUTCOMES = {
  allowed: [(who) => `${who} asked about you`, { text: "Answered by Autobot" }],
  needs_owner: [(who) => `Question from ${who} expired`, { text: "Expired" }],
  answered: [(who) => `You answered ${who}`, { text: "Done", tone: "ok" }],
  rejected: [(who) => `You declined the question from ${who}`, { text: "Declined" }],
  denied: [(who) => `Question from ${who} was blocked`, NOT],
  direct: [(who) => `${who} asked someone in your team directly`, { text: "For your information" }],
  not_connected: [(who) => `Autobot couldn’t answer ${who}`, NOT],
  failed: [(who) => `Autobot couldn’t answer ${who}`, NOT],
};
export function outcomeOf({ outcome, requester }) {
  const [title, tag] = OUTCOMES[outcome] ?? [(who) => `${who} asked about you`, { text: outcome.replaceAll("_", " ") }];
  return { title: title(requester), tag };
}

// The same, told in full.
const DECISIONS = {
  allowed: "Autobot answered automatically, because you always share this.",
  needs_owner: "Nothing was shared.",
  rejected: "You declined. Nothing was shared.",
  denied: "Nothing was shared.",
  direct: (who) => `${who} asked your team member directly. Only they can see the conversation.`,
  not_connected: "Nothing was shared: no connected app to search.",
  failed: "No answer was given.",
};
export function decisionOf({ outcome, requester }) {
  const said = DECISIONS[outcome];
  return typeof said === "function" ? said(requester) : said;
}
