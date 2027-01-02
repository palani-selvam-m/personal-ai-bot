// What ERP approvals are called, in the words of someone who does not think in records.
const NOUNS = { Task: ["task", "tasks"], "Leave Application": ["leave request", "leave requests"] };
const PAST = { Complete: "completed", Approve: "approved", Reject: "rejected", Decide: "decided" };

// For several as a whole: what the user has to know first comes first.
const WORST = ["unknown", "failed", "running", "done", "dismissed", "expired"];
export const overall = (list) => WORST.find((status) => list.some((a) => a.status === status)) ?? "waiting";
export const TAGS = {
  running: { text: "In progress" },
  done: { text: "Done", tone: "ok" },
  failed: { text: "Failed", tone: "bad" },
  unknown: { text: "Needs review", tone: "warn" },
  dismissed: { text: "Declined" },
  expired: { text: "Expired" },
};

const nounsOf = (list) =>
  (list.every((a) => a.doctype === list[0].doctype) && NOUNS[list[0].doctype]) || ["record", "records"];
const countOf = (list) => `${list.length} ${nounsOf(list)[list.length === 1 ? 0 : 1]}`;
const what = (list) => (list.length === 1 ? `the ${nounsOf(list)[0]} “${list[0].title}”` : countOf(list));

function verbOf(list) {
  if (list.some((a) => a.decision !== list[0].decision)) return "Decide";
  if (list[0].decision === "reject") return "Reject";
  return list.every((a) => a.doctype === "Task") ? "Complete" : "Approve";
}

export const askTitle = (list) => `${verbOf(list)} ${what(list)}?`;
export const buttonOf = (list, all) =>
  (list.length ? `${verbOf(list)} ${countOf(list)}` : `Select a ${nounsOf(all)[0]}`);

export function overTitle(list) {
  const status = overall(list);
  const some = list.filter((a) => a.status === status);
  const one = some.length === 1;
  const past = PAST[verbOf(list)];
  return {
    unknown: `${one ? "Was" : "Were"} ${what(some)} ${past}?`,
    failed: `${one ? "The" + what(some).slice(3) : what(some)} could not be ${past}`,
    running: `Updating ${what(some)}`,
    done: `You ${past} ${what(some)}`,
    dismissed: one ? `No change made to “${some[0].title}”` : `No changes made to ${what(some)}`,
    expired: `Approval for ${one ? `“${some[0].title}”` : what(some)} expired`,
  }[status];
}

export const changeOf = (a) => `${a.from_state} → ${a.to_state}`;
