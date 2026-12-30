import { useCallback, useEffect, useRef, useState } from "react";

const DOZES_AFTER = 5 * 60_000; // milliseconds without anything happening
const HABIT_EVERY = [20_000, 45_000]; // the shortest and longest wait between two
const HABITS = ["wink", "stretch"]; // dancing and petting only happen when someone asks or does it
const LASTS = { happy: 2600, dance: 4200, wink: 900, stretch: 1800, startled: 900 };
const RUBS = 6; // changes of direction that count as petting
const RUB_WITHIN = 2000;
const STROKE = 14; // pixels: a shaking pointer is not a stroke

// The robot's own life, when nothing in the app asks for its attention: it looks at the pointer,
// likes being petted, has small habits and dozes off. `act` is a mood for RobotDrawing or "".
// Put `ref` on the robot's button and `onPointerMove={pet}` beside it. `news` changes whenever
// something happened in the app, which wakes it.
export function useCompanion(news = "") {
  const ref = useRef(null);
  const [act, setAct] = useState("");
  const [asleep, setAsleep] = useState(false);
  const sleeping = useRef(false);
  const doze = useRef(null);
  const ending = useRef(null);
  const rub = useRef({ x: 0, way: 0, turns: [] }); // x: where the last stroke reached

  const perform = useCallback((next) => {
    clearTimeout(ending.current);
    setAct(next);
    ending.current = setTimeout(() => setAct(""), LASTS[next]);
  }, []);

  const stir = useCallback(() => {
    clearTimeout(doze.current);
    doze.current = setTimeout(() => {
      sleeping.current = true;
      setAsleep(true);
    }, DOZES_AFTER);
    if (!sleeping.current) return;
    sleeping.current = false;
    setAsleep(false);
    perform("startled");
  }, [perform]);

  useEffect(() => stir(), [news, stir]);

  useEffect(() => {
    // The eyes move through the style alone, so that the pointer does not redraw anything.
    function look(event) {
      const box = ref.current?.getBoundingClientRect();
      if (!box?.width) return;
      const near = (to) => Math.max(-1, Math.min(1, to / 220));
      ref.current.style.setProperty("--look-x", `${near(event.clientX - box.x - box.width / 2) * 3.5}px`);
      ref.current.style.setProperty("--look-y", `${near(event.clientY - box.y - box.height / 3) * 2.5}px`);
      stir();
    }
    window.addEventListener("pointermove", look);
    window.addEventListener("pointerdown", stir);
    window.addEventListener("keydown", stir);
    return () => {
      window.removeEventListener("pointermove", look);
      window.removeEventListener("pointerdown", stir);
      window.removeEventListener("keydown", stir);
    };
  }, [stir]);

  useEffect(() => {
    let timer;
    function later() {
      const [least, most] = HABIT_EVERY;
      timer = setTimeout(() => {
        if (!sleeping.current && !document.hidden) perform(HABITS[Math.floor(Math.random() * HABITS.length)]);
        later();
      }, least + Math.random() * (most - least));
    }
    later();
    return () => {
      clearTimeout(timer);
      clearTimeout(ending.current);
      clearTimeout(doze.current);
    };
  }, [perform]);

  // Stroking it back and forth, with no button down, is petting.
  function pet(event) {
    if (event.buttons) return;
    const now = Date.now();
    const stroke = rub.current;
    const moved = event.clientX - stroke.x;
    // Further the same way only moves the end of the stroke; back far enough is a new one.
    if (moved * stroke.way > 0) stroke.x = event.clientX;
    else if (Math.abs(moved) >= STROKE) {
      stroke.turns = [...stroke.turns.filter((at) => now - at < RUB_WITHIN), now];
      stroke.way = Math.sign(moved);
      stroke.x = event.clientX;
    }
    if (stroke.turns.length >= RUBS) {
      stroke.turns = [];
      perform("happy");
    }
  }

  return { ref, act: asleep ? "sleep" : act, pet, perform };
}
