// The three kinds of what Autobot remembers, in the words of the page.
export const KINDS = {
  rule: {
    one: "Rule", many: "Rules", about: "Always applies, such as what a word means",
    intro: "Autobot follows these in every chat.",
    used: "In every chat",
    ask: "What should Autobot always do?", example: "Pending Review doesn’t count as overdue",
  },
  fact: {
    one: "Fact", many: "Facts", about: "Used when it fits the question",
    intro: "Autobot uses a fact when it fits your question.",
    used: "When it fits your question",
    ask: "What should Autobot know?", example: "The client review is every Tuesday at 11 am",
  },
  playbook: {
    one: "Playbook", many: "Playbooks", about: "Steps to follow for a kind of request",
    intro: "Steps Autobot follows for a certain request. Changes still wait for your approval.",
    used: "When it fits your request",
    ask: "Steps, one on each line", example: "1. List what was completed this week\n2. List what is late",
  },
};

export const OFF_INTRO = "Autobot keeps these but doesn’t use them. Turn one on to use it again.";

export function dayOf(memory) {
  if (!memory.created_at) return "";
  const at = new Date(memory.created_at);
  const year = Date.now() - at < 300 * 86_400_000 ? undefined : "numeric"; // in January, December is clear without it
  return at.toLocaleDateString(undefined, { month: "short", day: "numeric", year });
}

export function addedOf(memory) {
  const how = { chat: "In a chat", page: "By you" }[memory.origin];
  return [how, dayOf(memory)].filter(Boolean).join(", ");
}

// The steps of a playbook if every line is numbered, else nothing: then it is shown as it was written.
export function stepsOf(text) {
  const lines = text.split("\n").filter((line) => line.trim());
  const steps = lines.map((line) => /^\s*(\d+)[.)]\s+(.+)$/.exec(line));
  return lines.length > 1 && steps.every(Boolean) ? steps.map(([, number, words]) => ({ number, words })) : null;
}
