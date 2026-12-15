/** The line of "Try several values": the finished points in the input's order, laid out in a plot of this size. */
export interface TryPoint {
  x: number;
  y: number;
  /** The input and the answer, in display units. */
  from: number;
  to: number;
}

export function tryChart(inputs: ArrayLike<number>, answers: ArrayLike<number>, width: number, height: number, pad: number): { points: TryPoint[]; path: string } | null {
  const found: [number, number][] = [];
  for (let i = 0; i < inputs.length; i++) if (Number.isFinite(inputs[i]) && Number.isFinite(answers[i])) found.push([inputs[i]!, answers[i]!]);
  if (found.length < 2) return null;
  found.sort((a, b) => a[0] - b[0]);
  const [xs, ys] = [found.map((p) => p[0]), found.map((p) => p[1])];
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const points = found.map(([from, to]) => ({
    from,
    to,
    x: pad + ((from - x0) / (x1 - x0 || 1)) * (width - 2 * pad),
    // Equal answers are a line across the middle, not along the bottom edge.
    y: y1 === y0 ? height / 2 : height - pad - ((to - y0) / (y1 - y0)) * (height - 2 * pad),
  }));
  return { points, path: points.map((p, i) => `${i === 0 ? "M" : "L"}${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(" ") };
}
