async function open(path, options) {
  const response = await fetch(`/api${path}`, options);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail || `Request failed: ${response.status}`);
  }
  return response;
}

async function request(path, options) {
  const response = await open(path, options);
  return response.status === 204 ? null : response.json();
}

export const apiGet = (path) => request(path);
export const apiDelete = (path) => request(path, { method: "DELETE" });
const json = (method, data) => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(data),
});
const send = (method) => (path, data) => request(path, json(method, data));

export const apiPost = send("POST");
export const apiPut = send("PUT");

// Reads a reply sent as one JSON object per line, passing each to onEvent, and
// returns the "done" one. Aborting the signal also stops the work on the server.
export async function apiStream(path, data, onEvent, signal) {
  const response = await open(path, { ...json("POST", data), signal });
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let rest = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) throw new Error("The connection was lost before the answer was complete.");
    const lines = (rest + value).split("\n");
    rest = lines.pop();
    for (const line of lines) {
      const event = JSON.parse(line);
      if (event.type === "error") throw new Error(event.detail);
      if (event.type === "done") return event;
      if (event.type !== "ping") onEvent(event); // a ping only keeps the connection open
    }
  }
}
