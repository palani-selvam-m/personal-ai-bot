// Asks Teams for new messages, for everyone who wants to hear of them. Started by teams_watch.py,
// with the path of the connector's core/teams.js. One JSON line in is a question, one out its answer.
//
// It gets short-lived access tokens only, keeps them in memory, and never writes anything about a
// message anywhere but into its answer. It only reads.
import { createInterface } from "node:readline";
import { pathToFileURL } from "node:url";

const CHATS = 100; // Teams gives this many in one request, the newest first
const MOST = 30; // chats read in one look, after a long time away
const PER_CHAT = 50;
const AT_ONCE = 3; // chats of one user. Many at once make Microsoft limit the account
const OVERLAP = 2 * 60_000; // the times of a chat and of its messages differ a little
const REST = 5 * 60_000; // without asking, after Microsoft has limited an account
const LONGEST = 45_000; // milliseconds for one answer

const users = new Map(); // user -> { client, token, restUntil }
const say = (reply) => process.stdout.write(`${JSON.stringify(reply)}\n`);

let createTeamsClient;
try {
  ({ createTeamsClient } = await import(pathToFileURL(process.argv[2]).href));
  const client = createTeamsClient(async () => ({ token: "" }));
  if (typeof client.listChats !== "function" || typeof client.getMessages !== "function") throw new Error();
  say({ ready: true });
} catch {
  say({ ready: false });
  process.exit(0);
}

function clientOf({ user, token }) {
  let mine = users.get(user);
  if (!mine) {
    mine = { restUntil: 0 };
    mine.client = createTeamsClient(async () => ({ token: mine.token }));
    users.set(user, mine);
  }
  mine.token = token;
  return mine;
}

async function chatsOf(client) {
  const chats = (await client.listChats({ limit: CHATS, resolveNames: false }))
    .filter((c) => c.type !== "system" && c.lastMessage)
    .map((c) => ({ ...c, at: Date.parse(c.lastMessage.time) || 0 }));
  // A time in the future would hide everything until then.
  return { chats, latest: Math.min(Date.now(), Math.max(0, ...chats.map((c) => c.at))) };
}

const isId = (name) => !name || /^(8:|19:|28:|live:)/.test(name);

function told(chat, m) {
  if (m.isMine || m.kind === "call") return null;
  const direct = chat.type === "one-on-one";
  if (!direct && !m.mentions?.some((x) => x.isMe)) return null;
  const files = (m.files ?? []).map((f) => f.name).filter(Boolean).join(", ");
  return {
    id: String(m.id),
    chat: chat.id,
    kind: direct ? "direct" : "mention",
    group: direct || chat.title === chat.id ? "" : chat.title,
    sender: isId(m.from) ? "" : m.from,
    text: (m.text || (files && `[${files}]`) || "").slice(0, 1000),
    time: m.time,
  };
}

async function look(client, { since, floor }) {
  const { chats, latest } = await chatsOf(client);
  const direct = (c) => (c.type === "one-on-one" ? 0 : 1);
  const changed = chats.filter((c) => c.at > since).sort((a, b) => direct(a) - direct(b) || b.at - a.at);
  const waiting = changed.slice(0, MOST);
  const found = [];
  await Promise.all(
    Array.from({ length: AT_ONCE }, async () => {
      for (let chat = waiting.shift(); chat; chat = waiting.shift()) {
        const from = Math.max(since - OVERLAP, floor);
        const messages = await client.getMessages(chat.id, { since: from, limit: PER_CHAT }).catch((e) => {
          if ([403, 404].includes(e.status)) return []; // they have left that chat
          throw e;
        });
        for (const m of messages) found.push(told(chat, m));
      }
    }),
  );
  return { latest: Math.max(latest, since), missed: changed.length > MOST, messages: found.filter(Boolean) };
}

async function answer(asked) {
  if (asked.do === "forget") return void users.delete(asked.user);
  const mine = clientOf(asked);
  if (Date.now() < mine.restUntil) throw Object.assign(new Error(), { throttled: true });
  try {
    if (asked.do === "look") return await look(mine.client, asked);
    if (asked.do === "newest") return { latest: (await chatsOf(mine.client)).latest };
    return { latest: (await chatsOf(mine.client)).latest, account: (await mine.client.whoAmI()).mri };
  } catch (error) {
    if (error.throttled) mine.restUntil = Date.now() + REST;
    throw error;
  }
}

function tooLong() {
  let timer;
  const wait = new Promise((_, fail) => {
    timer = setTimeout(() => fail(new Error()), LONGEST);
  });
  return { wait, stop: () => clearTimeout(timer) };
}

createInterface({ input: process.stdin })
  .on("line", async (line) => {
    const asked = JSON.parse(line);
    const limit = tooLong();
    try {
      say({ id: asked.id, found: (await Promise.race([answer(asked), limit.wait])) ?? {} });
    } catch (error) {
      // Never its text, which can hold parts of a message or an address.
      const problem = error.throttled ? "limited" : error.status === 401 ? "token" : "failed";
      say({ id: asked.id, problem });
    } finally {
      limit.stop();
    }
  })
  .on("close", () => process.exit(0));
