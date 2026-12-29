import assert from "node:assert/strict";
import test from "node:test";
import { askInBrowser } from "./signIn.js";

const CODE = "c".repeat(43);

function start() {
  let opened;
  const ready = new Promise((resolve) => (opened = resolve));
  const code = askInBrowser("http://localhost:5173", "challenge", opened);
  code.catch(() => {}); // looked at below
  return { code, link: ready.then((url) => new URL(url)) };
}
const bring = async (link, query) =>
  (await fetch(`http://127.0.0.1:${(await link).searchParams.get("port")}/?${query}`)).status;

test("the code the browser brings is passed on, and then the address is gone", async () => {
  const { code, link } = start();
  assert.equal((await link).pathname, "/desktop");
  assert.equal(await bring(link, "code=no"), 404); // something else on this computer
  assert.equal(await bring(link, `code=${CODE}`), 200);
  assert.equal(await code, CODE);
  await assert.rejects(bring(link, `code=${CODE}`));
});

test("not allowing it, or starting again, ends the first attempt", async () => {
  const first = start();
  await first.link;
  const second = start();
  await assert.rejects(first.code, /Started again/);
  await bring(second.link, "refused=1");
  await assert.rejects(second.code, /did not allow/);
});
