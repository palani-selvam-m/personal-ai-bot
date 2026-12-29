import assert from "node:assert/strict";
import test from "node:test";
import { beside, centred, corner, inside } from "./place.js";

const SCREEN = { x: 0, y: 0, width: 1920, height: 1040 };
const LEFT = { x: -1280, y: 100, width: 1280, height: 984 }; // a second screen
const ROBOT = { width: 210, height: 200 };
const CHAT = { width: 400, height: 620 };

const fits = (r, a) =>
  r.x >= a.x && r.y >= a.y && r.x + r.width <= a.x + a.width && r.y + r.height <= a.y + a.height;

test("a robot on a screen that is gone comes back into view", () => {
  assert.ok(fits(inside({ x: -900, y: 300, ...ROBOT }, SCREEN), SCREEN));
  assert.ok(fits(inside({ x: 5000, y: 5000, ...ROBOT }, SCREEN), SCREEN));
});

test("what already fits stays where it is", () => {
  const rect = { x: 40, y: 50, ...ROBOT };
  assert.deepEqual(inside(rect, SCREEN), rect);
});

test("the chat opens beside the robot, never over it or outside the screen", () => {
  for (const area of [SCREEN, LEFT])
    for (const x of [0, 0.3, 0.5, 0.7, 1])
      for (const y of [0, 0.5, 1]) {
        const place = { x: area.x + x * area.width, y: area.y + y * area.height };
        const robot = inside({ ...place, ...ROBOT }, area);
        const chat = beside(robot, CHAT, area);
        assert.ok(fits(chat, area));
        assert.ok(chat.x + chat.width <= robot.x || chat.x >= robot.x + robot.width);
      }
});

test("a window larger than the screen is made to fit", () => {
  const small = { x: 0, y: 0, width: 1024, height: 560 };
  assert.ok(fits(centred({ width: 1240, height: 820 }, small), small));
  assert.ok(fits(corner(ROBOT, small), small));
});
