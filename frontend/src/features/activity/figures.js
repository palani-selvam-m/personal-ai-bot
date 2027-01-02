import { appName, clock, count, money, time } from "./words.js";

// What the dashboard says about its numbers, in words.

export const RANGES = {
  "1h": { name: "1 hour", last: "The last hour", before: "the hour before", each: "Every 5 minutes", days: 1 },
  "24h": { name: "24 hours", last: "The last 24 hours", before: "the 24 hours before", each: "Each hour", days: 1 },
  "7d": { name: "7 days", last: "The last 7 days", before: "the 7 days before", each: "Each day", days: 7 },
  "30d": { name: "30 days", last: "The last 30 days", before: "the 30 days before", each: "Each day", days: 30 },
};
const byDay = (range) => range === "7d" || range === "30d";

// Days and hours go by the zone the server counts in, wherever the page is open.
const day = (at, zone, options) => new Date(at).toLocaleDateString([], { timeZone: zone, ...options });
export const hour = (at, zone) => clock(at, zone);
export const tick = (part, range, zone) =>
  range === "7d" ? day(part.at, zone, { weekday: "short", day: "numeric" })
    : range === "30d" ? day(part.at, zone, { day: "numeric", month: "short" })
      : hour(part.at, zone);
export const span = (part, range, zone) =>
  byDay(range) ? day(part.at, zone, { weekday: "long", day: "numeric", month: "long" })
    : `${day(part.at, zone, { weekday: "short", day: "numeric", month: "short" })}, ${hour(part.at, zone)} to ${hour(part.until, zone)}`;

export const failedShare = (t) => {
  const over = t.requests - t.running;
  return over > 0 ? (100 * t.failures) / over : 0;
};
export const percent = (n) => `${n > 0 && n < 10 ? n.toFixed(1) : Math.round(n)}%`;

// How a number moved against the time before: { up, text, mood }. Null if there is nothing to compare with.
export function moved(what, now, before) {
  if (!before.requests) return null;
  if (what === "questions") {
    if (!before.questions) return null;
    const n = Math.round((100 * (now.questions - before.questions)) / before.questions);
    return n ? { up: n > 0, text: `${count(Math.abs(n))}%` } : null;
  }
  if (what === "failed") {
    const n = failedShare(now) - failedShare(before);
    return Math.abs(n) < 0.1 ? null : { up: n > 0, text: `${Math.abs(n).toFixed(1)} points`, mood: n > 0 ? "worse" : "better" };
  }
  if (what === "time") {
    if (now.typical == null || before.typical == null) return null;
    const n = now.typical - before.typical;
    return Math.abs(n) < 0.1 ? null : { up: n > 0, text: `${time(Math.abs(n))} ${n > 0 ? "slower" : "faster"}`, mood: n > 0 ? "worse" : "better" };
  }
  const n = now.cost - before.cost;
  return Math.abs(n) < 0.01 ? null : { up: n > 0, text: `$${Math.abs(n).toFixed(2)}` };
}

// One line for each thing that needs a look.
export function finding(f, range, zone) {
  if (f.what === "failures")
    return `${count(f.failures)} requests failed ${byDay(range) ? `on ${day(f.at, zone, { day: "numeric", month: "long" })}` : `between ${hour(f.at, zone)} and ${hour(f.until, zone)}`}`;
  const name = f.name === "ai" ? "The AI" : appName(f.name);
  return f.state === "failing"
    ? `${name} failed ${count(f.failures)} times in the last hour`
    : `${name} is slower than usual (${time(f.typical)}, usually ${time(f.usual)})`;
}

// Kinds of work are many; the chart has room for a few.
export const GROUPS = [
  ["question", "Questions in chat", "var(--chart-1)"],
  ["colleagues", "Questions to colleagues", "var(--chart-2)"],
  ["follow_ups", "Follow-ups", "var(--chart-3)"],
  ["other", "Everything else", "var(--chart-rest)"],
];
const GROUP_OF = { question: "question", draft: "colleagues", answer: "colleagues", chain: "colleagues", follow_up: "follow_ups", weekly: "follow_ups" };
export function costs(part) {
  const sums = { question: 0, colleagues: 0, follow_ups: 0, other: 0 };
  for (const [kind, cost] of Object.entries(part.costs)) sums[GROUP_OF[kind] || "other"] += cost;
  return sums;
}

const ORDER = { failing: 0, slow: 1, good: 2, quiet: 3 };
export const worstFirst = (tools) => [...tools].sort((a, b) => ORDER[a.state] - ORDER[b.state]);
export const STATE = { good: ["Good", "done"], slow: ["Slow", "attention"], failing: ["Failing", "failed"], quiet: ["Not used", ""] };
export const cost = (row) => money(row.cost, row.unpriced);
