/* Two flat cuts through meshes of the same part, side by side. Both sides show the same place.
   The data is a list of line segments in 16-bit whole numbers over a square, walls first. */
(() => {
  const box = document.querySelector('[data-meshview]');
  if (!box) return;
  const canvases = [...box.querySelectorAll('canvas')], picks = [...box.querySelectorAll('select')], notes = [...box.querySelectorAll('[data-note]')];
  const places = [...box.querySelectorAll('[data-at]')];
  const colour = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  let data = null, x = 0, y = 0, wide = 1;
  const drawn = {};

  const lines = (m) => {
    if (!drawn[m.id]) {
      const raw = atob(m.lines), bytes = new Uint8Array(raw.length);
      for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
      drawn[m.id] = new Uint16Array(bytes.buffer);
    }
    return drawn[m.id];
  };
  const mesh = (i) => data.meshes.find((m) => m.id === picks[i].value);

  function draw(i) {
    const c = canvases[i], w = c.clientWidth, h = c.clientHeight, r = Math.min(devicePixelRatio || 1, 3);
    if (!w || !data) return;
    c.width = Math.round(w * r); c.height = Math.round(h * r);
    const g = c.getContext('2d'), m = mesh(i), p = lines(m), k = w / wide, s = data.side / 65535, [ox, oy] = data.from;
    g.scale(r, r); g.fillStyle = colour('--sheet'); g.fillRect(0, 0, w, h); g.lineCap = 'round';
    const stroke = (a, b, col, thick) => {
      g.beginPath();
      for (let j = a * 4; j < b * 4; j += 4) {
        const x1 = w / 2 + (ox + p[j] * s - x) * k, y1 = h / 2 - (oy + p[j + 1] * s - y) * k;
        const x2 = w / 2 + (ox + p[j + 2] * s - x) * k, y2 = h / 2 - (oy + p[j + 3] * s - y) * k;
        if (Math.max(x1, x2) < 0 || Math.min(x1, x2) > w || Math.max(y1, y2) < 0 || Math.min(y1, y2) > h) continue;
        g.moveTo(x1, y1); g.lineTo(x2, y2);
      }
      g.strokeStyle = col; g.lineWidth = thick; g.stroke();
    };
    stroke(m.wall, p.length / 4, colour('--viridian'), wide > 6 ? 0.45 : 0.85);
    stroke(0, m.wall, colour('--madder'), 2.6);
    const step = [2, 1, 0.5, 0.2, 0.1, 0.05].find((v) => v * k < w * 0.4) || 0.05;
    g.fillStyle = colour('--sheet'); g.fillRect(10, h - 40, Math.max(step * k, 56) + 16, 32);
    g.fillStyle = colour('--ink'); g.fillRect(18, h - 15, step * k, 2);
    g.font = '500 14px ' + colour('--text'); g.fillText(step + ' ' + data.unit, 18, h - 21);
    notes[i].textContent = m.say;
  }
  const all = () => { draw(0); draw(1); };
  matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => all());
  const press = (b) => places.forEach((q) => q.setAttribute('aria-pressed', q === b));
  const go = (b) => { [x, y, wide] = b.dataset.at.split(',').map(Number); press(b); all(); };
  const zoom = (f) => { wide = Math.min(data.side, Math.max(0.1, wide * f)); press(null); all(); };

  async function start() {
    try {
      data = await (await fetch(box.dataset.meshview)).json();
    } catch { box.querySelector('[data-failed]').hidden = false; notes.forEach((n) => { n.textContent = ''; }); return; }
    picks.forEach((p) => {
      p.innerHTML = '';
      data.meshes.forEach((m) => p.add(new Option(m.name, m.id)));
      p.value = p.dataset.first; p.disabled = false;
      p.onchange = all;
    });
    box.querySelectorAll('button').forEach((b) => { b.disabled = false; });
    places.forEach((b) => { b.onclick = () => go(b); });
    box.querySelectorAll('[data-zoom]').forEach((b) => { b.onclick = () => zoom(+b.dataset.zoom); });
    canvases.forEach((c) => {
      const down = new Map();
      c.onpointerdown = (e) => { down.set(e.pointerId, [e.clientX, e.clientY]); c.setPointerCapture(e.pointerId); };
      c.onpointerup = c.onpointercancel = (e) => down.delete(e.pointerId);
      c.onpointermove = (e) => {
        const was = down.get(e.pointerId);
        if (!was) return;
        const now = [e.clientX, e.clientY];
        down.set(e.pointerId, now);
        if (down.size === 2) {
          const other = [...down].find(([id]) => id !== e.pointerId)[1], far = (a) => Math.hypot(a[0] - other[0], a[1] - other[1]) || 1;
          return zoom(far(was) / far(now));
        }
        const k = c.clientWidth / wide;
        x -= (now[0] - was[0]) / k; y += (now[1] - was[1]) / k; press(null); all();
      };
      c.onkeydown = (e) => {
        const d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }[e.key];
        if (d) { x += d[0] * wide / 10; y += d[1] * wide / 10; press(null); all(); e.preventDefault(); }
        if (e.key === '+' || e.key === '=') zoom(0.7);
        if (e.key === '-') zoom(1 / 0.7);
      };
    });
    new ResizeObserver(all).observe(canvases[0]);
    go(places[0]);
  }
  new IntersectionObserver((seen, eye) => { if (seen.some((s) => s.isIntersecting)) { eye.disconnect(); start(); } }, { rootMargin: '600px' }).observe(box);
})();
