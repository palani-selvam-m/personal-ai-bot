// The only things a page may ask of this program.
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("desktop", {
  state: () => ipcRenderer.sendSync("state"),
  onState: (listener) => void ipcRenderer.on("state", (_, state) => listener(state)),
  do: (action, value) => ipcRenderer.send("do", action, value),
  report: (news) => ipcRenderer.send("report", news),
  signIn: (challenge) => ipcRenderer.invoke("sign-in", challenge),
});
