/**
 * Two flat cuts side by side, moved together: meshes, or a run's field on its cells.
 *
 * One drawing for both places that show them: the app bundles this file (`web/src/compare/`), and a saved page
 * carries its text (`stokes/post/side_by_side.py`). Plain WebGL 2 and the DOM's pointer events, no library.
 *
 * A side is `{points: Float32Array [u, v, ...], triangles: Uint32Array, edges: Uint32Array, values: Float32Array or
 * null (one per point), regions: Uint8Array or null (one per triangle), fills: a colour per region, or none}`, in
 * metres on the plane, v up.
 */

const FILL_VERTEX = `#version 300 es
in vec2 at; in float value; uniform vec4 view; out highp float v;
void main() { v = value; gl_Position = vec4((at - view.xy) * view.zw, 0.0, 1.0); }`;
const FILL_PIXEL = `#version 300 es
precision highp float;
in highp float v; uniform sampler2D table; uniform vec2 range; uniform bool field; uniform vec3 fills[16]; uniform vec3 none; out vec4 colour;
void main() {
  if (!field) { colour = vec4(fills[int(v + 0.5) & 15], 1.0); return; }
  if (v > 1e37) { colour = vec4(none, 1.0); return; }
  float t = range.y > range.x ? (v - range.x) / (range.y - range.x) : 0.5;
  colour = vec4(texture(table, vec2(clamp(t, 0.0, 1.0) * 255.0 / 256.0 + 0.5 / 256.0, 0.5)).rgb, 1.0);
}`;
const LINE_VERTEX = `#version 300 es
in vec2 at; uniform vec4 view;
void main() { gl_Position = vec4((at - view.xy) * view.zw, 0.0, 1.0); }`;
const LINE_PIXEL = `#version 300 es
precision mediump float; uniform vec4 ink; out vec4 colour;
void main() { colour = vec4(ink.rgb * ink.a, ink.a); }`;

const NONE = 1e38;
const CELLS = 160; // the probe's lookup grid, each way

function program(gl, vertex, pixel) {
  const p = gl.createProgram();
  for (const [type, text] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, pixel]]) {
    const s = gl.createShader(type);
    gl.shaderSource(s, text);
    gl.compileShader(s);
    gl.attachShader(p, s);
  }
  gl.linkProgram(p);
  if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p) || "the graphics program did not link");
  return p;
}

/** The corners of the box round a side's points, or null when it has none. */
export function boxOf(side) {
  const p = side?.points;
  if (!p || p.length < 2) return null;
  let [a, b, c, d] = [Infinity, Infinity, -Infinity, -Infinity];
  for (let i = 0; i < p.length; i += 2) {
    if (p[i] < a) a = p[i];
    if (p[i] > c) c = p[i];
    if (p[i + 1] < b) b = p[i + 1];
    if (p[i + 1] > d) d = p[i + 1];
  }
  return [a, b, c, d];
}

/** Finds the triangle under a point of the plane; the lookup is made on the first question. */
export function finder(side) {
  let grid = null;
  const { points: p, triangles: t } = side;
  const box = boxOf(side);
  const column = (u) => Math.min(CELLS - 1, Math.max(0, Math.floor(((u - box[0]) / (box[2] - box[0] || 1)) * CELLS)));
  const row = (v) => Math.min(CELLS - 1, Math.max(0, Math.floor(((v - box[1]) / (box[3] - box[1] || 1)) * CELLS)));
  const build = () => {
    grid = new Map();
    for (let i = 0; i < t.length; i += 3) {
      const [a, b, c] = [t[i] * 2, t[i + 1] * 2, t[i + 2] * 2];
      const [x0, x1] = [column(Math.min(p[a], p[b], p[c])), column(Math.max(p[a], p[b], p[c]))];
      const [y0, y1] = [row(Math.min(p[a + 1], p[b + 1], p[c + 1])), row(Math.max(p[a + 1], p[b + 1], p[c + 1]))];
      for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) {
        const key = y * CELLS + x;
        const held = grid.get(key);
        if (held) held.push(i);
        else grid.set(key, [i]);
      }
    }
  };
  /** `{triangle, weights}` at (u, v), or null outside the cut. */
  return (u, v) => {
    if (!box || u < box[0] || u > box[2] || v < box[1] || v > box[3]) return null;
    if (!grid) build();
    for (const i of grid.get(row(v) * CELLS + column(u)) ?? []) {
      const [a, b, c] = [t[i] * 2, t[i + 1] * 2, t[i + 2] * 2];
      const area = (p[b] - p[a]) * (p[c + 1] - p[a + 1]) - (p[c] - p[a]) * (p[b + 1] - p[a + 1]);
      if (area === 0) continue;
      const wb = ((u - p[a]) * (p[c + 1] - p[a + 1]) - (p[c] - p[a]) * (v - p[a + 1])) / area;
      const wc = ((p[b] - p[a]) * (v - p[a + 1]) - (u - p[a]) * (p[b + 1] - p[a + 1])) / area;
      if (wb >= -1e-6 && wc >= -1e-6 && wb + wc <= 1 + 1e-6) return { triangle: i / 3, weights: [1 - wb - wc, wb, wc] };
    }
    return null;
  };
}

/** A side's value at (u, v), interpolated in its triangle; null outside, or where there is none. */
export function valueAt(side, find, u, v) {
  const hit = side?.values ? find(u, v) : null;
  if (!hit) return null;
  let sum = 0;
  for (let k = 0; k < 3; k++) sum += side.values[side.triangles[hit.triangle * 3 + k]] * hit.weights[k];
  return Number.isFinite(sum) ? sum : null;
}

/** The length to print under a scale bar that may be `most` long: 1, 2 or 5 times a power of ten. */
export function niceLength(most) {
  if (!(most > 0)) return 0;
  const ten = 10 ** Math.floor(Math.log10(most));
  return [5, 2, 1].map((k) => k * ten).find((v) => v <= most * (1 + 1e-9)) ?? ten;
}

function picture(canvas) {
  const gl = canvas.getContext("webgl2", { antialias: true, alpha: true, preserveDrawingBuffer: true });
  if (!gl) throw new Error("this browser has no WebGL 2");
  const fill = program(gl, FILL_VERTEX, FILL_PIXEL);
  const line = program(gl, LINE_VERTEX, LINE_PIXEL);
  const [corners, scalars, ends] = [gl.createBuffer(), gl.createBuffer(), gl.createBuffer()];
  const table = gl.createTexture();
  const where = (p, names) => Object.fromEntries(names.map((n) => [n, gl.getUniformLocation(p, n)]));
  const uf = where(fill, ["view", "range", "field", "fills", "none", "table"]);
  const ul = where(line, ["view", "ink"]);
  let [count, segments, usual] = [0, 0, 1];
  const load = (buffer, data) => {
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
  };
  const feed = (p, name, buffer, size) => {
    const at = gl.getAttribLocation(p, name);
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.enableVertexAttribArray(at);
    gl.vertexAttribPointer(at, size, gl.FLOAT, false, 0, 0);
  };
  return {
    set(side) {
      count = side ? side.triangles.length : 0;
      segments = side ? side.edges.length : 0;
      if (!side) return;
      const at = new Float32Array(count * 2);
      const value = new Float32Array(count);
      for (let i = 0; i < count; i++) {
        const n = side.triangles[i];
        at[i * 2] = side.points[n * 2];
        at[i * 2 + 1] = side.points[n * 2 + 1];
        const v = side.values ? side.values[n] : side.regions ? side.regions[(i / 3) | 0] : 0;
        value[i] = Number.isFinite(v) ? v : NONE;
      }
      load(corners, at);
      load(scalars, value);
      const e = new Float32Array(segments * 2);
      let length = 0;
      for (let i = 0; i < segments; i++) {
        e[i * 2] = side.points[side.edges[i] * 2];
        e[i * 2 + 1] = side.points[side.edges[i] * 2 + 1];
        if (i % 2) length += Math.hypot(e[i * 2] - e[i * 2 - 2], e[i * 2 + 1] - e[i * 2 - 1]);
      }
      load(ends, e);
      usual = segments ? length / (segments / 2) : 1;
    },
    draw(view, look, isField) {
      const [w, h, ratio] = [canvas.clientWidth, canvas.clientHeight, Math.min(globalThis.devicePixelRatio || 1, 2)];
      if (!w || !h) return;
      const [W, H] = [Math.round(w * ratio), Math.round(h * ratio)];
      if (canvas.width !== W || canvas.height !== H) [canvas.width, canvas.height] = [W, H];
      gl.viewport(0, 0, W, H);
      gl.clearColor(0, 0, 0, 0);
      gl.clear(gl.COLOR_BUFFER_BIT);
      if (!count) return;
      const place = [view.u, view.v, 2 / view.wide, ((2 / view.wide) * w) / h];
      gl.useProgram(fill);
      feed(fill, "at", corners, 2);
      feed(fill, "value", scalars, 1);
      gl.uniform4f(uf.view, ...place);
      gl.uniform2f(uf.range, look.low, look.high);
      gl.uniform1i(uf.field, isField ? 1 : 0);
      gl.uniform3fv(uf.fills, Float32Array.from({ length: 48 }, (_, i) => look.fills[Math.floor(i / 3) % look.fills.length][i % 3] / 255));
      gl.uniform3f(uf.none, ...look.none.map((c) => c / 255));
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, table);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 256, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, look.table);
      for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, k, v);
      gl.uniform1i(uf.table, 0);
      gl.drawArrays(gl.TRIANGLES, 0, count);
      if (!look.lines || !segments) return;
      // Lines closer together than a few pixels would paint the picture over: they fade as the view widens.
      const apart = (usual / view.wide) * w;
      gl.useProgram(line);
      feed(line, "at", ends, 2);
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      gl.uniform4f(ul.view, ...place);
      gl.uniform4f(ul.ink, ...look.ink.map((c) => c / 255), Math.min(isField ? 0.55 : 0.8, Math.max(0.06, apart / 12)));
      gl.drawArrays(gl.LINES, 0, segments);
      gl.disable(gl.BLEND);
    },
    destroy() {
      gl.getExtension("WEBGL_lose_context")?.loseContext();
    },
  };
}

/**
 * The two pictures and their one view. `canvases` are two canvases; `changed(view)` is called when the view moves,
 * `probed(point or null)` with `{u, v, values: [a, b]}` as the pointer moves over either.
 */
export function createPair(canvases, { changed = () => {}, probed = () => {} } = {}) {
  const pictures = canvases.map(picture);
  const sides = [null, null];
  const finders = [null, null];
  let view = { u: 0, v: 0, wide: 1 };
  let look = { table: new Uint8Array(1024), low: 0, high: 1, field: false, lines: true, fills: [[169, 196, 226]], none: [140, 146, 154], ink: [29, 36, 48] };
  let waiting = 0;
  const whole = () => {
    const boxes = sides.map(boxOf).filter(Boolean);
    if (!boxes.length) return null;
    return [0, 1, 2, 3].map((k) => (k < 2 ? Math.min : Math.max)(...boxes.map((b) => b[k])));
  };
  const draw = () => {
    if (waiting) return;
    waiting = requestAnimationFrame(() => {
      waiting = 0;
      pictures.forEach((p, i) => p.draw(view, { ...look, fills: sides[i]?.fills ?? look.fills }, look.field && !!sides[i]?.values));
    });
  };
  const move = (next) => {
    view = next;
    draw();
    changed(view);
  };
  const fit = () => {
    const box = whole();
    const c = canvases[0];
    if (!box || !c.clientWidth) return;
    const wide = Math.max(box[2] - box[0], ((box[3] - box[1]) * c.clientWidth) / Math.max(c.clientHeight, 1)) * 1.06 || 1;
    move({ u: (box[0] + box[2]) / 2, v: (box[1] + box[3]) / 2, wide });
  };
  const limits = () => {
    const box = whole() ?? [0, 0, 1, 1];
    const size = Math.max(box[2] - box[0], box[3] - box[1]) || 1;
    return [size / 20000, size * 8];
  };
  /** Zooms by `f`, holding the point (u, v) still. */
  const zoom = (f, u = view.u, v = view.v) => {
    const [least, most] = limits();
    const wide = Math.min(most, Math.max(least, view.wide * f));
    const k = wide / view.wide;
    move({ u: u + (view.u - u) * k, v: v + (view.v - v) * k, wide });
  };
  const place = (c, e) => {
    const r = c.getBoundingClientRect();
    const k = view.wide / r.width;
    return [view.u + (e.clientX - r.left - r.width / 2) * k, view.v - (e.clientY - r.top - r.height / 2) * k];
  };
  const off = new AbortController();
  const on = (c, name, run, more = {}) => c.addEventListener(name, run, { signal: off.signal, ...more });
  for (const c of canvases) {
    const down = new Map();
    on(c, "pointerdown", (e) => {
      down.set(e.pointerId, [e.clientX, e.clientY]);
      c.setPointerCapture(e.pointerId);
    });
    for (const end of ["pointerup", "pointercancel"]) on(c, end, (e) => down.delete(e.pointerId));
    on(c, "pointermove", (e) => {
      const was = down.get(e.pointerId);
      if (was) {
        const now = [e.clientX, e.clientY];
        down.set(e.pointerId, now);
        if (down.size > 1) {
          const other = [...down].find(([id]) => id !== e.pointerId)[1];
          const far = (a) => Math.hypot(a[0] - other[0], a[1] - other[1]) || 1;
          return zoom(far(was) / far(now));
        }
        const k = view.wide / c.clientWidth;
        move({ ...view, u: view.u - (now[0] - was[0]) * k, v: view.v + (now[1] - was[1]) * k });
      }
      const [u, v] = place(c, e);
      probed({ u, v, values: sides.map((s, i) => (s ? valueAt(s, finders[i], u, v) : null)) });
    });
    on(c, "pointerleave", () => probed(null));
    on(c, "dblclick", fit);
    on(c, "wheel", (e) => {
      e.preventDefault();
      zoom(Math.exp(Math.max(-1, Math.min(1, e.deltaY * (e.deltaMode ? 0.05 : 0.0016)))), ...place(c, e));
    }, { passive: false });
    on(c, "keydown", (e) => {
      const step = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }[e.key];
      if (step) move({ ...view, u: view.u + step[0] * view.wide * 0.08, v: view.v + step[1] * view.wide * 0.08 });
      else if (e.key === "+" || e.key === "=") zoom(0.75);
      else if (e.key === "-") zoom(1 / 0.75);
      else if (e.key === "0") fit();
      else return;
      e.preventDefault();
    });
  }
  const sized = new ResizeObserver(draw);
  canvases.forEach((c) => sized.observe(c));
  return {
    /** Shows `side` (or nothing) on side `i`. The first one to arrive sets the view. */
    set(i, side) {
      const first = whole() === null;
      sides[i] = side;
      finders[i] = side ? finder(side) : null;
      pictures[i].set(side);
      if (first && side) fit();
      draw();
    },
    /** What the pictures are coloured with: any of the keys of `look`. */
    look(change) {
      look = { ...look, ...change };
      draw();
    },
    fit,
    zoom,
    view: () => view,
    destroy() {
      off.abort();
      sized.disconnect();
      if (waiting) cancelAnimationFrame(waiting);
      pictures.forEach((p) => p.destroy());
    },
  };
}
