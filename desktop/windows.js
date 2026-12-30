import path from "node:path";
import { BrowserWindow, screen, shell } from "electron";
import { beside, centred, corner, inside } from "./place.js";

const HERE = import.meta.dirname;
const FULL = { width: 1240, height: 820 };
const SMALLEST = { small: [340, 460], full: [760, 560] };
const ROBOT = { width: 210, height: 206 }; // the drawing with room for its speech bubble
// What the chat page may say has just happened.
const MOODS = ["done", "failed", "sent", "dance"];

export const SIZES = { small: 0.75, medium: 1, large: 1.3 };
const STILL = 5; // pixels the mouse may move and it is still a click
const EVERY = 10_000; // milliseconds between looking whether the app can be reached

// The two windows: the robot, and one chat window that is small or full. It is one window, so
// that a running answer and half-typed text stay when it changes size.
export class Windows {
  constructor({ address, settings, session, onChange }) {
    Object.assign(this, { address, settings, session, onChange });
    this.origin = new URL(address).origin;
    this.quitting = false;
    this.reported = false; // whether the page in the chat window has started
    this.loadedAt = 0;
    this.state = {
      mode: "closed", // or "small" or "full"
      maximized: false,
      scale: SIZES[settings.get("size")] ?? 1,
      offline: false,
      signedIn: null,
      agent: "Autobot",
      theme: null,
      waiting: 0,
      busy: false,
      note: "",
      mood: "", // what just happened, and when
      moodAt: 0,
      listening: false,
    };
    this.robot = this.#makeRobot();
    this.chat = this.#makeChat();
    this.setPrivate(settings.get("private"));
    this.load();
    this.#look();
    setInterval(() => this.#look(), EVERY);
    for (const event of ["display-removed", "display-metrics-changed", "display-added"])
      screen.on(event, () => this.#placeRobot());
  }

  // ---- making them

  #open(options) {
    const window = new BrowserWindow({
      show: false,
      frame: false,
      maximizable: true,
      ...options,
      webPreferences: {
        preload: path.join(HERE, "preload.cjs"),
        session: this.session,
        contextIsolation: true,
        sandbox: true,
        nodeIntegration: false,
        backgroundThrottling: false, // an answer goes on, and follow-ups are noticed, while hidden
      },
    });
    const page = window.webContents;
    // Only the app itself is shown here. Everything else belongs in the browser.
    page.setWindowOpenHandler(({ url }) => {
      this.openInBrowser(url);
      return { action: "deny" };
    });
    const guard = (event) => {
      const url = new URL(event.url);
      if (url.origin === this.origin && !url.pathname.startsWith("/api/")) return;
      event.preventDefault();
      this.openInBrowser(event.url);
    };
    page.on("will-navigate", guard);
    page.on("will-redirect", (event) => {
      if (new URL(event.url).origin !== this.origin) event.preventDefault();
    });
    page.on("will-attach-webview", (event) => event.preventDefault());
    page.on("did-fail-load", (_, code, __, ___, main) => {
      if (main && code !== -3) this.#unreachable(window); // -3: replaced by another load
    });
    page.on("did-navigate", (_, __, status) => {
      if (status >= 400) this.#unreachable(window);
    });
    page.on("render-process-gone", () => {
      if (!this.quitting) setTimeout(() => this.load(), 1000);
    });
    return window;
  }

  #makeRobot() {
    const window = this.#open({
      ...this.#robotPlace(),
      transparent: true,
      backgroundColor: "#00000000",
      hasShadow: false,
      resizable: false,
      maximizable: false,
      minimizable: false,
      fullscreenable: false,
      focusable: false, // whoever is typing in another app keeps typing there
      skipTaskbar: true,
      title: "Robot",
    });
    window.setAlwaysOnTop(true, "screen-saver");
    window.setIgnoreMouseEvents(true, { forward: true });
    window.on("close", (event) => !this.quitting && event.preventDefault());
    return window;
  }

  #makeChat() {
    const { width, height } = this.settings.get("small");
    const window = this.#open({ width, height, skipTaskbar: true, backgroundColor: "#faf8f6" });
    window.on("close", (event) => {
      if (this.quitting) return;
      event.preventDefault();
      this.close();
    });
    const remember = () => {
      if (!window.isVisible() || window.isMinimized() || window.isMaximized()) return;
      const bounds = window.getBounds();
      if (this.state.mode === "full") this.settings.set("full", bounds);
      if (this.state.mode === "small")
        this.settings.set("small", { width: bounds.width, height: bounds.height });
    };
    window.on("resized", remember);
    window.on("moved", remember);
    window.on("maximize", () => this.change({ maximized: true }));
    window.on("unmaximize", () => this.change({ maximized: false }));
    window.on("minimize", () => this.#showRobot());
    window.on("restore", () => this.#showRobot());
    return window;
  }

  // ---- loading, and finding the app again

  load() {
    this.reported = false;
    this.loadedAt = Date.now();
    // Never an old copy of the page. A failure is dealt with in did-fail-load.
    const fresh = { extraHeaders: "pragma: no-cache\n" };
    this.chat.loadURL(`${this.address}/chat`, fresh).catch(() => {});
    this.robot.loadURL(`${this.address}/robot`, fresh).catch(() => {});
  }

  #unreachable(window) {
    const hash = window === this.robot ? "robot" : "";
    if (window.webContents.getURL().includes("/offline.html")) return;
    window.loadFile(path.join(HERE, "offline.html"), { hash }).catch(() => {});
    if (window === this.robot) this.#showRobot();
    this.change({ offline: true, busy: false });
  }

  async #look() {
    let reachable = false;
    try {
      const signal = AbortSignal.timeout(8000);
      reachable = (await this.session.fetch(`${this.address}/api/health`, { signal })).ok;
    } catch {
      // Not reachable.
    }
    if (this.quitting) return;
    // A page that did start keeps its text. One that never did is of no use without the app, and
    // is loaded again once that is back.
    if (!this.reported) {
      if (!reachable) this.#unreachable(this.chat);
      else if (Date.now() - this.loadedAt > EVERY / 2) this.load();
    }
    this.change({ offline: !reachable });
  }

  openInBrowser(url) {
    const { protocol } = new URL(url);
    if (protocol === "https:" || protocol === "http:") shell.openExternal(url);
  }

  // ---- what is going on

  change(news) {
    const before = this.state;
    this.state = { ...before, ...news };
    if (JSON.stringify(before) === JSON.stringify(this.state)) return;
    for (const window of [this.robot, this.chat]) window.webContents.send("state", this.state);
    this.onChange(this.state);
  }

  // News from the page in the chat window. Never the content of an answer.
  report({ agent, theme, waiting, busy, signedIn, note, mood, listening }) {
    this.reported = true;
    const news = {};
    if (typeof agent === "string") news.agent = agent.slice(0, 60);
    if (typeof theme === "string") news.theme = theme.slice(0, 20);
    if (Number.isInteger(waiting)) news.waiting = waiting;
    if (typeof signedIn === "boolean") news.signedIn = signedIn;
    // Written to disk now, so that a sudden power cut does not ask for a sign-in again.
    if (signedIn && !this.state.signedIn) this.session.cookies.flushStore().catch(() => {});
    if (typeof busy === "boolean") news.busy = busy;
    if (typeof listening === "boolean") news.listening = listening;
    if (MOODS.includes(mood)) Object.assign(news, { mood, moodAt: Date.now() });
    if (busy && !this.state.busy) news.mood = ""; // a new question: the last one is over
    if (!this.#chatSeen()) {
      if (this.state.busy && busy === false && this.state.mood !== "failed") news.note = "Your answer is ready";
      if (typeof note === "string") news.note = note.slice(0, 60);
    }
    this.change(news);
    // Right after installing, the next step should not have to be found.
    if (signedIn === false && !this.settings.get("met")) this.open();
    if (typeof signedIn === "boolean") this.settings.set("met", true);
  }

  #chatSeen() {
    return this.chat.isVisible() && !this.chat.isMinimized();
  }

  // ---- opening and closing

  toggle() {
    if (this.state.mode === "small" && this.#chatSeen()) this.close();
    else this.open();
  }

  open() {
    if (this.state.mode === "full") {
      this.chat.restore();
      this.chat.focus();
      this.change({ note: "" });
    } else this.shrink();
  }

  shrink() {
    const { chat } = this;
    if (chat.isMaximized()) chat.unmaximize();
    this.change({ mode: "small", note: "", maximized: false });
    chat.setMinimumSize(...SMALLEST.small);
    chat.setBounds(this.#smallPlace());
    chat.setSkipTaskbar(true);
    chat.setAlwaysOnTop(true, "floating");
    chat.show();
    chat.focus();
    this.#showRobot();
  }

  expand() {
    const { chat } = this;
    this.change({ mode: "full", note: "" });
    const area = screen.getDisplayMatching(this.robot.getBounds()).workArea;
    const old = this.settings.get("full");
    chat.setAlwaysOnTop(false);
    chat.setSkipTaskbar(false);
    chat.setBounds(
      old ? inside(old, screen.getDisplayMatching(old).workArea) : centred(FULL, area),
    );
    chat.setMinimumSize(...SMALLEST.full);
    chat.show();
    chat.focus();
    this.#showRobot();
  }

  close() {
    this.chat.hide();
    this.change({ mode: "closed" });
    this.#showRobot();
  }

  minimize() {
    this.chat.minimize();
  }

  maximize() {
    if (this.chat.isMaximized()) this.chat.unmaximize();
    else this.chat.maximize();
  }

  // ---- the robot

  #showRobot() {
    const busyElsewhere = this.state.mode === "full" && !this.chat.isMinimized();
    if (this.settings.get("shown") && !busyElsewhere) {
      if (!this.robot.isVisible()) this.robot.showInactive();
      this.robot.moveTop();
    } else this.robot.hide();
  }

  setShown(shown) {
    this.settings.set("shown", shown);
    this.#showRobot();
  }

  setSize(size) {
    this.settings.set("size", size);
    this.change({ scale: SIZES[size] });
    this.#placeRobot();
  }

  setPrivate(on) {
    this.settings.set("private", on);
    for (const window of [this.robot, this.chat]) window.setContentProtection(on);
  }

  #robotPlace() {
    const scale = SIZES[this.settings.get("size")] ?? 1;
    const size = {
      width: Math.round(ROBOT.width * scale),
      height: Math.round(ROBOT.height * scale),
    };
    const at = this.settings.get("robot");
    if (!at) return corner(size, screen.getPrimaryDisplay().workArea);
    const wanted = { ...size, ...at };
    return inside(wanted, screen.getDisplayMatching(wanted).workArea);
  }

  #smallPlace() {
    const robot = this.robot.getBounds();
    return beside(robot, this.settings.get("small"), screen.getDisplayMatching(robot).workArea);
  }

  #placeRobot() {
    this.robot.setBounds(this.#robotPlace());
  }

  hover(on) {
    this.robot.setIgnoreMouseEvents(!on, { forward: true });
  }

  // The page only says when the button goes down and up. In between the program follows the
  // mouse itself, because a page hears little about a mouse that its own window moves along with.
  press() {
    this.#letGo();
    const from = screen.getCursorScreenPoint();
    const { x, y } = this.robot.getBounds();
    this.grip = { from, x, y, moved: false, timer: setInterval(() => this.#follow(), 15) };
  }

  #follow() {
    const { grip } = this;
    const at = screen.getCursorScreenPoint();
    const dx = at.x - grip.from.x;
    const dy = at.y - grip.from.y;
    if (!grip.moved && Math.hypot(dx, dy) <= STILL) return;
    grip.moved = true;
    // The size is given too: moving alone lets a window grow on screens with different scaling.
    const { width, height } = this.robot.getBounds();
    this.robot.setBounds({ x: grip.x + dx, y: grip.y + dy, width, height });
  }

  #letGo() {
    const { grip } = this;
    if (grip) clearInterval(grip.timer);
    this.grip = null;
    return grip;
  }

  // Without a move it was a click.
  release() {
    if (!this.grip) return;
    this.#follow();
    if (!this.#letGo().moved) {
      this.toggle();
      return;
    }
    const { x, y } = this.robot.getBounds();
    this.settings.set("robot", { x, y });
    this.#placeRobot();
    if (this.state.mode === "small") this.chat.setBounds(this.#smallPlace());
  }
}
