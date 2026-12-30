import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { app, globalShortcut, ipcMain, Menu, nativeImage, session, shell, Tray } from "electron";
import { openSettings } from "./settings.js";
import { askInBrowser } from "./signIn.js";
import { Windows } from "./windows.js";

const HERE = import.meta.dirname;
const SHORTCUT = "Control+Shift+Space";
const SIZE_NAMES = { small: "Small", medium: "Medium", large: "Large" };
const CHALLENGE = /^[A-Za-z0-9_-]{43}$/;

// Where the app is. An installer brings its address along in address.json.
function readAddress() {
  const file = path.join(HERE, "address.json");
  const built = existsSync(file) ? JSON.parse(readFileSync(file, "utf8")).address : "";
  return new URL(process.env.TL_AGENT_URL || built || "http://localhost:5173").origin;
}

let windows;
let tray;

function menu() {
  const { settings, state } = windows;
  return Menu.buildFromTemplate([
    { label: "Open chat", click: () => windows.open(), accelerator: SHORTCUT, registerAccelerator: false },
    { label: "Open full app", click: () => windows.expand() },
    { type: "separator" },
    {
      label: "Show robot",
      type: "checkbox",
      checked: settings.get("shown"),
      click: ({ checked }) => windows.setShown(checked),
    },
    {
      label: "Size",
      submenu: Object.entries(SIZE_NAMES).map(([size, label]) => ({
        label,
        type: "radio",
        checked: settings.get("size") === size,
        click: () => windows.setSize(size),
      })),
    },
    {
      label: "Hide from screen sharing",
      type: "checkbox",
      checked: settings.get("private"),
      click: ({ checked }) => windows.setPrivate(checked),
    },
    {
      label: "Start with Windows",
      type: "checkbox",
      checked: app.getLoginItemSettings(startup()).openAtLogin,
      click: ({ checked }) => app.setLoginItemSettings({ ...startup(), openAtLogin: checked }),
    },
    { type: "separator" },
    { label: "Reload", click: () => windows.load() },
    { label: "Sign out", visible: state.signedIn === true, click: signOut },
    { label: "Quit", click: () => app.quit() },
  ]);
}

// Run from the source code, Windows has to start Electron with this folder.
const startup = () => (app.isPackaged ? {} : { path: process.execPath, args: [HERE] });

async function signOut() {
  await windows.session.clearStorageData({ storages: ["cookies"] });
  windows.change({ signedIn: false, waiting: 0, busy: false, note: "", agent: "Autobot" });
  windows.load();
}

function hideRobot() {
  windows.setShown(false);
  tray.displayBalloon({
    title: "I'm still here",
    content: `Click my icon next to the clock, or press ${SHORTCUT.replace("Control", "Ctrl")}.`,
    iconType: "info",
  });
}

function popUpMenu() {
  // A menu only closes on a click elsewhere if its window has the focus, which the robot
  // otherwise never takes.
  const { robot } = windows;
  robot.setFocusable(true);
  robot.focus();
  menu().popup({ window: robot, callback: () => robot.setFocusable(false) });
}

const ACTIONS = {
  toggle: () => windows.toggle(),
  expand: () => windows.expand(),
  shrink: () => windows.shrink(),
  close: () => windows.close(),
  minimize: () => windows.minimize(),
  maximize: () => windows.maximize(),
  menu: popUpMenu,
  hover: (on) => windows.hover(on === true),
  press: () => windows.press(),
  release: () => windows.release(),
  hide: hideRobot,
  quit: () => app.quit(),
};

// Only our own pages may ask, whatever else might end up in a window.
function ours(event) {
  const url = event.senderFrame?.url;
  if (!url) return false;
  const { origin, protocol } = new URL(url);
  return protocol === "file:" || origin === windows.origin;
}

function listen(address) {
  ipcMain.on("state", (event) => {
    event.returnValue = ours(event) ? windows.state : null;
  });
  ipcMain.on("do", (event, action, value) => {
    if (ours(event) && Object.hasOwn(ACTIONS, action)) ACTIONS[action](value);
  });
  ipcMain.on("report", (event, news) => {
    if (ours(event) && event.sender === windows.chat.webContents && news) windows.report(news);
  });
  ipcMain.handle("sign-in", async (event, challenge) => {
    if (!ours(event) || !CHALLENGE.test(challenge)) throw new Error("Not allowed.");
    const code = await askInBrowser(address, challenge, (url) => windows.openInBrowser(url));
    windows.open(); // the browser is in front now
    return code;
  });
}

function start() {
  const address = readAddress();
  const own = session.fromPartition("persist:assistant");
  // The pages may copy text. They get no camera, microphone, place or notifications.
  const may = (permission) => ["clipboard-sanitized-write", "notifications"].includes(permission);
  own.setPermissionRequestHandler((_, permission, answer) => answer(may(permission)));
  own.setPermissionCheckHandler((_, permission) => may(permission));

  // The free addresses of ngrok put a page of their own before ours, unless asked not to.
  if (/\.ngrok(-free)?\.(app|dev)$/.test(new URL(address).hostname))
    own.webRequest.onBeforeSendHeaders({ urls: [`${address}/*`] }, ({ requestHeaders }, send) =>
      send({ requestHeaders: { ...requestHeaders, "ngrok-skip-browser-warning": "1" } }),
    );

  const icon = nativeImage.createFromPath(path.join(HERE, "icon.png"));
  tray = new Tray(icon.resize({ width: 16, height: 16, quality: "best" }));
  windows = new Windows({
    address,
    session: own,
    settings: openSettings(path.join(app.getPath("userData"), "settings.json")),
    onChange: ({ agent, waiting }) => tray.setToolTip(waiting ? `${agent} (${waiting} waiting)` : agent),
  });
  windows.chat.setIcon(icon);
  if (!app.isPackaged) ownIcon(windows.chat);
  tray.setToolTip("Autobot");
  tray.on("click", () => {
    if (windows.settings.get("shown")) windows.toggle();
    else windows.setShown(true);
  });
  tray.on("right-click", () => tray.popUpContextMenu(menu()));
  listen(address);
  windows.robot.once("ready-to-show", () => windows.setShown(windows.settings.get("shown")));
  globalShortcut.register(SHORTCUT, () => windows.toggle()); // taken by another app: no shortcut
}

// Run from its folder, Windows would show the icon of the program that runs it, Electron's. The
// installed app has its own already.
function ownIcon(window) {
  if (process.platform !== "win32") return;
  const icon = path.join(HERE, "icon.ico");
  window.setAppDetails({ appId: "work.agent.desktop", appIconPath: icon, appIconIndex: 0 });
  // The shortcut Windows made in the Start menu counts for more. It is only changed, never made.
  const shortcut = path.join(app.getPath("appData"), "Microsoft/Windows/Start Menu/Programs/Electron.lnk");
  shell.writeShortcutLink(shortcut, "update", { target: process.execPath, icon, iconIndex: 0 });
}

// The folder of the first name, or everyone would have to sign in again.
app.setPath("userData", path.join(app.getPath("appData"), "Work Agent"));

if (app.requestSingleInstanceLock()) {
  Menu.setApplicationMenu(null);
  app.setAppUserModelId("work.agent.desktop");
  app.on("second-instance", () => {
    windows?.setShown(true);
    windows?.open();
  });
  app.on("before-quit", () => {
    if (windows) windows.quitting = true;
  });
  app.on("window-all-closed", () => app.quit());
  app.whenReady().then(start);
} else {
  app.quit();
}
