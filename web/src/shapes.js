const SHAPES = new Set(['line', 'rectangle', 'ellipse']);

export const isShape = tool => SHAPES.has(tool);

export function shapePoints(tool, [x, y], [endX, endY], constrain = false) {
  let dx = endX - x, dy = endY - y;
  if (constrain) {
    const horizontal = Math.abs(dx), vertical = Math.abs(dy);
    if (tool === 'line' && vertical <= horizontal * (Math.SQRT2 - 1)) dy = 0;
    else if (tool === 'line' && horizontal <= vertical * (Math.SQRT2 - 1)) dx = 0;
    else {
      const side = Math.min(horizontal, vertical);
      dx = Math.sign(dx) * side;
      dy = Math.sign(dy) * side;
    }
  }
  const first = [x, y, 0.5], last = [x + dx, y + dy, 0.5];
  if (tool === 'line' || !dx || !dy) return [first, last];
  if (tool === 'rectangle') {
    // Repeat vertices so the brush's midpoint smoothing preserves square corners.
    return [first, [x + dx, y, 0.5], last, [x, y + dy, 0.5], first]
      .flatMap(point => [point, [...point]]);
  }
  const rx = dx / 2, ry = dy / 2;
  const n = Math.min(256, Math.max(24, 4 * Math.ceil(Math.sqrt(Math.max(Math.abs(rx), Math.abs(ry))))));
  const points = Array.from({ length: n }, (_, i) => {
    const angle = i / n * Math.PI * 2;
    return [x + rx * (1 + Math.cos(angle)), y + ry * (1 + Math.sin(angle)), 0.5];
  });
  return [...points, [...points[0]]];
}
