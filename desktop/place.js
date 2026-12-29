// Where windows go. Only arithmetic, so it can be tested without a screen.

const between = (value, low, high) => Math.max(low, Math.min(value, Math.max(low, high)));

// Moves `rect` as little as possible so that it lies inside `area`, and shrinks it if it must.
export function inside(rect, area) {
  const width = Math.min(rect.width, area.width);
  const height = Math.min(rect.height, area.height);
  return {
    x: Math.round(between(rect.x, area.x, area.x + area.width - width)),
    y: Math.round(between(rect.y, area.y, area.y + area.height - height)),
    width: Math.round(width),
    height: Math.round(height),
  };
}

// A window of `size` next to the robot, on the side with more room, with their feet level.
export function beside(robot, size, area) {
  const left = robot.x - area.x;
  const right = area.x + area.width - robot.x - robot.width;
  const x = left >= right ? robot.x - size.width : robot.x + robot.width;
  return inside({ ...size, x, y: robot.y + robot.height - size.height }, area);
}

export function corner(size, area) {
  const x = area.x + area.width - size.width - 12;
  return inside({ ...size, x, y: area.y + area.height - size.height - 12 }, area);
}

export function centred(size, area) {
  const fit = inside({ ...size, x: area.x, y: area.y }, area);
  const x = area.x + (area.width - fit.width) / 2;
  return inside({ ...fit, x, y: area.y + (area.height - fit.height) / 2 }, area);
}
