export const NAMES = {
  task_status: "ERP tasks and projects",
  messages_summary: "Teams chats",
  mail_summary: "Work mail",
  view_attendance: "View attendance requests",
  approve_attendance: "Approve attendance",
  request_attendance: "Request attendance",
  attendance_status: "Attendance status",
  question: "A question",
};
export const CHOICES = { ask: "Ask me each time", allow: "Always share", off: "Never share" };
export const OUTCOMES = {
  allowed: "answered automatically",
  needs_owner: "needs your answer",
  answered: "you sent an answer",
  rejected: "you declined",
  denied: "refused",
  direct: "asked someone in your team directly",
  not_connected: "nothing connected to look in",
  failed: "could not be answered",
};
// The same outcomes, told in full to the person who was asked about.
export const DECISIONS = {
  allowed: "Answered automatically, because you always share this",
  needs_owner: "Waits for your answer. Nothing was shared.",
  answered: "You checked the answer and sent it",
  rejected: "You declined. Nothing was shared.",
  denied: "Refused. Nothing was shared.",
  direct: "They skipped you. The question and the answer stay between them.",
  not_connected: "Nothing was shared: no connected source to look in",
  failed: "No answer was given",
};
