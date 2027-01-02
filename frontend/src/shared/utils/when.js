const DAY = 24 * 60 * 60 * 1000;
const midnight = (time) => new Date(time.getFullYear(), time.getMonth(), time.getDate());
const daysFromNow = (time) => Math.round((midnight(new Date(time)) - midnight(new Date())) / DAY);

export const isToday = (time) => daysFromNow(time) === 0;

// As one would say it: "today, 18:00", "tomorrow, 09:00" or "Fri, 8 Jan, 18:00".
export function when(time) {
  const at = new Date(time);
  const day = { "-1": "yesterday", 0: "today", 1: "tomorrow" }[daysFromNow(at)]
    ?? at.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
  return `${day}, ${at.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}`;
}

export const upper = (text) => text.charAt(0).toUpperCase() + text.slice(1);

// "Ravi", "Ravi and Esha", or "12 people" once the names would not be read anyway.
export function listed(names, most = 3) {
  if (names.length > most) return `${names.length} people`;
  return names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
}
