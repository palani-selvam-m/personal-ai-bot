import { overall } from "../actions/words.js";
import { ChatIcon, MailIcon, TaskIcon } from "../../shared/components/Icons.jsx";

// For each tool: the question, both buttons, and what is said once it was done, was not or is unclear.
const sent = (what) => [`Your ${what} was sent`, `Your ${what} was not sent`, `Was your ${what} sent?`];
const TOOLS = {
  gmail_send: ["Send this email?", "Send email", "Don’t send", ...sent("email")],
  gmail_reply: ["Reply to this email?", "Send reply", "Don’t send", ...sent("reply")],
  gmail_draft: ["Save this draft in Gmail?", "Save draft", "Don’t save",
    "Your draft is in Gmail", "Your draft was not saved", "Was your draft saved?"],
  gmail_trash: ["Move this email to the trash?", "Move to trash", "Cancel",
    "The email is in the trash", "The email was not moved to the trash", "Is the email in the trash?"],
  teams_send_message: ["Send this message in Teams?", "Send message", "Don’t send", ...sent("message")],
  teams_reply_to_message: ["Send this reply in Teams?", "Send reply", "Don’t send", ...sent("reply")],
  teams_delete_message: ["Delete your message in Teams?", "Delete message", "Cancel",
    "Your message was deleted", "Your message was not deleted", "Was your message deleted?"],
  teams_edit_message: ["Change your message in Teams?", "Save changes", "Cancel",
    "Your message was changed", "Your message was not changed", "Was your message changed?"],
};
const WHERE = { teams: " in Teams", erp: " in the ERP", gmail: " in Gmail" };
const ICONS = { gmail: MailIcon, teams: ChatIcon };

function wordsOf({ tool, title, connector }) {
  if (TOOLS[tool]) return TOOLS[tool];
  const where = /teams|computer/i.test(title) ? "" : WHERE[connector] ?? "";
  return [`${title}${where}?`, title, "Cancel", `Done: ${title}`, `Not done: ${title}`, `Was this done: ${title}?`];
}

export const iconOf = (list) =>
  (list.every((c) => c.connector === list[0].connector) && ICONS[list[0]?.connector]) || TaskIcon;
export const nameOf = (change) => wordsOf(change)[0].slice(0, -1); // without the question mark
const changes = (n) => (n === 1 ? "1 change" : `${n} changes`);
export const askTitle = (list) => (list.length === 1 ? wordsOf(list[0])[0] : `Approve ${changes(list.length)}?`);
export const buttonsOf = (selected, single) =>
  (single ? wordsOf(single).slice(1, 3) : [selected.length ? `Approve ${changes(selected.length)}` : "Select an item", "Cancel"]);

export function overTitle(list) {
  const status = overall(list);
  const some = list.filter((c) => c.status === status);
  if (status === "running") return `Applying ${changes(some.length)}`;
  if (some.length === 1) return wordsOf(some[0])[{ done: 3, unknown: 5 }[status] ?? 4];
  return { done: `${changes(some.length)} completed`, unknown: `Were these ${changes(some.length)} completed?` }[status]
    ?? `${changes(some.length)} not completed`;
}

export const textLabel = (change) =>
  `${change.connector === "gmail" ? "Email" : "Message"} (you can edit it)`;
