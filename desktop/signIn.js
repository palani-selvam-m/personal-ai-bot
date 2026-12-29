import { createServer } from "node:http";

const WAIT = 15 * 60 * 1000; // milliseconds: signing in to Google and the ERP takes a while
const CODE = /^[A-Za-z0-9_-]{20,100}$/;

const page = (text) => `<!doctype html><html lang="en"><meta charset="utf-8"><title>Work Agent</title>
<body style="font:17px system-ui,sans-serif;display:grid;place-items:center;height:90vh;text-align:center;color:#181311;background:#faf8f6">
<p>${text}</p></body></html>`;

let stop = null; // ends the attempt before this one

// Opens the browser, where the user signs in and presses Allow. The browser then brings the code
// to a small address that exists only on this computer, and only while waiting.
export function askInBrowser(address, challenge, openInBrowser) {
  stop?.();
  return new Promise((resolve, reject) => {
    const finish = (settle, value) => {
      clearTimeout(timer);
      server.close();
      stop = null;
      settle(value);
    };
    const server = createServer((request, response) => {
      const query = new URL(request.url, "http://127.0.0.1").searchParams;
      const code = query.get("code") ?? "";
      const refused = query.has("refused");
      const known = CODE.test(code) || refused;
      response.writeHead(known ? 200 : 404, {
        "Content-Type": "text/html; charset=utf-8",
        "Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer",
        Connection: "close",
      });
      response.end(page(refused
        ? "Not signed in. You can close this tab."
        : known ? "Done. Your assistant is ready, and you can close this tab." : "Nothing here."));
      if (refused) finish(reject, new Error("You did not allow it."));
      else if (known) finish(resolve, code);
    });
    const timer = setTimeout(() => finish(reject, new Error("That took too long.")), WAIT);
    stop = () => finish(reject, new Error("Started again."));
    server.on("error", (error) => finish(reject, error));
    server.listen(0, "127.0.0.1", () => {
      const { port } = server.address();
      openInBrowser(`${address}/desktop?${new URLSearchParams({ challenge, port })}`);
    });
  });
}
