// From the steps of a question to a tree of people: who asked whom, and what each of them said.

const MISSED = { declined: "Declined to answer", expired: "No answer in time", withdrawn: "The question was taken back",
  held: "Nothing was shared yet. They can still put the question to you.", failed: "No answer" };

// The server ends an answer with where it is from or who sent it. The page shows who already.
const bare = (text) => text.replace(/\n\((?:From [^\n]*'s [^\n]*|Sent by [^\n]*)\.\)\s*$/, "").trim();
const parts = (text) => text.split("\n").map((part) => part.replace(/^- /, "")).filter(Boolean);

// `own`: what they or their assistant said. `report`: what their assistant made of several answers.
export function wayOf(steps) {
  const people = new Map();
  const person = (id, name, mine) => {
    if (!people.has(id)) people.set(id, { id, name, mine, below: [], open: [], missed: "" });
    return people.get(id);
  };
  const first = steps[0];
  const received = first.kind === "received"; // the page of someone asked, so the asker stands above
  const root = received ? person(first.to_ref, first.to, first.to_me) : person(first.ref, first.name, first.mine);
  const under = (above, one) => {
    if (one === root || one.above) return;
    one.above = above;
    above.below.push(one);
  };

  for (const s of steps) {
    const one = person(s.ref, s.name, s.mine);
    under(root, one); // only if nobody else is above them
    if (s.kind === "passed") under(one, person(s.to_ref, s.to, s.to_me));
    if (["passed", "put"].includes(s.kind)) one.open = parts(s.text);
    if (s.kind === "put") one.put = true;
    if (s.kind === "looked") one.note = s.note;
    if (s.kind === "sent") one.own = { by: "person", text: bare(s.text), at: s.at };
    if (s.kind === "returned" || (s.kind === "looked" && s.text))
      one.own = { by: "assistant", text: bare(s.text), at: s.at };
    if (s.kind === "summed") one.report = { by: "assistant", text: s.text, at: s.at };
    if (s.kind === "forwarded") one.forwarded = true;
    if (["declined", "expired"].includes(s.kind)) one.refused = true;
    if (MISSED[s.kind]) one.missed = (s.kind === "failed" && s.note) || MISSED[s.kind];
  }
  return { root, received };
}

export const everyoneBelow = (one) => one.below.flatMap((next) => [next, ...everyoneBelow(next)]);

// The whole reply of someone: their report, or the only answer there was, with whose it is.
export function replyOf(one) {
  if (one.report || !one.below.length) return one.report ?? one.own;
  if (!one.forwarded) return undefined;
  const said = [one, ...everyoneBelow(one)].filter((next) => next.own);
  if (said.length !== 1) return undefined;
  return said[0] === one ? one.own : { ...said[0].own, from: said[0].mine ? "you" : said[0].name };
}

// Not a lead who only passed it on: nobody waited for an answer of theirs.
const wasAsked = (one) => !one.below.length || one.own || one.put || one.refused;
export const silent = (one) => Boolean(wasAsked(one)) && !one.own;

export function countOf(one) {
  const asked = [one, ...everyoneBelow(one)].filter(wasAsked);
  return { asked: asked.length, replied: asked.filter((next) => next.own).length };
}

export function waitingFor(one) {
  if (one.below.length)
    return one.forwarded ? "No report was kept. Open it to read the replies." : "Waiting for the others";
  if (one.put) return one.mine ? "Waiting for your answer" : `Waiting for ${one.name} to answer`;
  return one.mine ? "Your assistant is looking" : "Assistant is looking";
}
