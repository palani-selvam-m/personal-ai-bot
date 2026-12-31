// What is asked for "Draft a reply". The sender chose their name and the subject, and this becomes
// the user's own question: so the subject stays out, and of the name only what a name needs.
const plain = (name) => name.replace(/[^\p{L}\p{M}\p{N} .'@-]/gu, "").trim().slice(0, 60);

export function draftRequest({ channel, sender, at }) {
  const what = channel === "teams" ? "Teams message" : `${channel === "outlook" ? "Outlook" : "Gmail"} mail`;
  const when = new Date(at).toLocaleString("en-GB", {
    day: "numeric", month: "long", hour: "2-digit", minute: "2-digit",
  });
  return `Read the ${what} from "${plain(sender)}" that came on ${when} and suggest a reply. Only show it to me, send nothing.`;
}
