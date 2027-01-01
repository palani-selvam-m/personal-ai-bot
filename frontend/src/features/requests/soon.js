const DAY = 24 * 60 * 60 * 1000;

// The last quarter of the time the owner has, and never more than a day: then they are reminded once.
export function reminderAt({ created_at, expires_at }) {
  const end = new Date(expires_at);
  return end - Math.min(DAY, (end - new Date(created_at)) / 4);
}

export const closesSoon = (item) => Date.now() >= reminderAt(item);
