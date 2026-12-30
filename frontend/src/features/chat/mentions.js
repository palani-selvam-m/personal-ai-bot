// Mentioning people with @ in the chat box.

const LISTED = 8;

// What is being typed after an @, just before the cursor, or null.
export function typedMention(text, caret) {
  const found = /(?:^|\s)@([^@\n]{0,60})$/.exec(text.slice(0, caret));
  return found && { query: found[1], start: caret - found[1].length - 1 };
}

// Those whose name has a word that begins like this. The ones that can be reached come first.
export function fitting(people, query) {
  const wanted = query.toLowerCase();
  return people
    .filter((p) => ` ${p.name.toLowerCase()}`.includes(` ${wanted}`))
    .sort((a, b) => b.ready - a.ready)
    .slice(0, LISTED);
}

// The IDs behind the names in a text: as picked from the list, or if only one person is called so.
export function mentionsIn(text, people, picked) {
  const names = [...new Set([...picked.keys(), ...people.map((p) => p.name)])];
  const ids = [];
  let rest = text;
  for (const name of names.sort((a, b) => b.length - a.length)) {
    const parts = rest.split(`@${name}`);
    if (!parts.slice(1).some((after) => !/^[\p{L}\p{N}]/u.test(after))) continue;
    rest = parts.join(" "); // so that a shorter name is not found inside this one
    const same = people.filter((p) => p.name === name);
    const id = picked.get(name) ?? (same.length === 1 ? same[0].id : null);
    if (id) ids.push(id);
  }
  return ids;
}

// The text in pieces, those that mention one of these people marked.
export function pieces(text, names) {
  const longestFirst = [...names].filter(Boolean).sort((a, b) => b.length - a.length);
  if (!longestFirst.length || !text.includes("@")) return [{ text, mention: false }];
  const listed = longestFirst.map((n) => n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|");
  return text
    .split(new RegExp(`(@(?:${listed})(?![\\p{L}\\p{N}]))`, "u"))
    .map((piece, i) => ({ text: piece, mention: i % 2 === 1 }))
    .filter((piece) => piece.text);
}
