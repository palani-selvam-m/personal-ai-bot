import { useCallback, useEffect, useRef, useState } from "react";
import { desktop } from "./desktop.js";

// The browser's own speech recognition: no AI of ours is involved, and the server never gets the
// sound. The browser may use an online service of its maker. The robot's program has none.
const Recognition = desktop ? null : (window.SpeechRecognition ?? window.webkitSpeechRecognition);

const PROBLEMS = {
  "not-allowed": "The microphone is blocked. Allow it for this page in your browser's settings.",
  "service-not-allowed": "This browser doesn't allow speech to text here. Please type instead.",
  "audio-capture": "No microphone was found.",
  "no-speech": "I didn't hear anything. Please try again.",
  network: "Your browser couldn't reach its speech service. Try again, or use Chrome or Edge.",
  "language-not-supported": "Your browser can't turn this language into text.",
};

// Browsers in India often say en-US, which understands the accent less well.
function language() {
  const own = navigator.language || "en-US";
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  return own.startsWith("en") && /^Asia\/(Kolkata|Calcutta)$/.test(zone) ? "en-IN" : own;
}

// `onText` gets everything heard since start(), again and again while the user speaks.
export function useSpeech(onText) {
  const [state, setState] = useState("off"); // "off" | "asking" for the microphone | "listening"
  const [problem, setProblem] = useState("");
  const running = useRef(null);
  const tell = useRef(onText);
  tell.current = onText;

  // Ends at once, and ignores whatever is still being worked out.
  const cancel = useCallback(() => {
    const recognition = running.current;
    running.current = null;
    recognition?.abort();
    setState("off");
  }, []);
  useEffect(() => cancel, [cancel]);

  function start() {
    cancel();
    setProblem("");
    const recognition = new Recognition();
    const current = () => running.current === recognition;
    recognition.lang = language();
    recognition.interimResults = true;
    // Chrome on Android repeats words when it listens on after a pause.
    recognition.continuous = !/Android/i.test(navigator.userAgent);
    recognition.onstart = () => current() && setState("listening");
    recognition.onresult = ({ results }) => {
      if (!current()) return;
      const heard = [...results].map((result) => result[0].transcript.trim());
      tell.current(heard.filter(Boolean).join(" "));
    };
    recognition.onerror = ({ error }) => {
      if (current() && error !== "aborted")
        setProblem(PROBLEMS[error] ?? "Speech to text didn't work. Please type instead.");
    };
    recognition.onend = () => {
      if (!current()) return;
      running.current = null;
      setState("off");
    };
    running.current = recognition;
    setState("asking");
    try {
      recognition.start();
    } catch {
      cancel();
      setProblem("Speech to text didn't work. Please type instead.");
    }
  }

  return {
    supported: Boolean(Recognition),
    state,
    problem,
    start,
    stop: () => running.current?.stop(), // the last words still arrive
    cancel,
  };
}
