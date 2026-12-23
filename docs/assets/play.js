// Slipstream, the game: what the player draws, what is asked of it, and how it sounds. The air, the forces
// and the picture come from play-sim.js; every score here is worked out from what that measured.
(function () {
  "use strict";
  var stage = document.querySelector("[data-stage]");
  if (!stage) return;
  var $ = function (s) { return stage.querySelector(s); }, all = function (s) { return Array.prototype.slice.call(stage.querySelectorAll(s)); };
  var canvas = $("canvas[data-air]"), over = $("canvas[data-over]"), pen = over.getContext("2d");
  var coarse = window.matchMedia("(pointer: coarse)").matches, still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var query = new URLSearchParams(location.search);
  var air = window.Slipstream && window.Slipstream(canvas, { threads: +query.get("threads") || (coarse ? 57344 : 131072), half: query.has("half") });
  if (!air) { stage.classList.add("cannot"); return; }
  var NX = air.NX, NY = air.NY, HX = air.HX, HY = air.HY, SIZE = 32;

  // ---------------------------------------------------------------- shapes
  function blank() { return new Uint8ClampedArray(NX * NY); }
  function brush(to, x0, y0, x1, y1, r, value) { // a line with round ends, soft over one cell at its edge
    var dx = x1 - x0, dy = y1 - y0, l = dx * dx + dy * dy || 1;
    var a = Math.max(0, Math.floor(Math.min(x0, x1) - r - 1)), b = Math.min(NX - 1, Math.ceil(Math.max(x0, x1) + r + 1));
    var c = Math.max(0, Math.floor(Math.min(y0, y1) - r - 1)), d = Math.min(NY - 1, Math.ceil(Math.max(y0, y1) + r + 1));
    for (var j = c; j <= d; j++) for (var i = a; i <= b; i++) {
      var px = i + 0.5 - x0, py = j + 0.5 - y0, t = Math.max(0, Math.min(1, (px * dx + py * dy) / l));
      var v = Math.max(0, Math.min(1, r + 0.5 - Math.hypot(px - t * dx, py - t * dy))) * 255, k = j * NX + i;
      if (value) { if (v > to[k]) to[k] = v; } else if (255 - v < to[k]) to[k] = 255 - v;
    }
  }
  function line(to, pts, r) { for (var i = 1; i < pts.length; i++) brush(to, pts[i - 1][0], pts[i - 1][1], pts[i][0], pts[i][1], r, 1); return to; }
  function disc(to, x, y, r) { brush(to, x, y, x, y, r, 1); return to; }
  function curve(n, f) { var p = []; for (var i = 0; i <= n; i++) p.push(f(i / n)); return p; }
  var STAMPS = {
    post: function (m) { return disc(m, HX, HY, 16); },
    wing: function (m) {
      for (var i = 0; i <= 60; i++) { var t = i / 60, a = -0.14, x = (t - 0.4) * 110, y = 11 * Math.sin(Math.PI * Math.pow(t, 0.8)); disc(m, HX + x * Math.cos(a) - y * Math.sin(a), HY + x * Math.sin(a) + y * Math.cos(a), 1.4 + 6.5 * Math.pow(1 - t, 0.7) * Math.min(1, t * 8 + 0.35)); }
      return m;
    },
    plate: function (m) { return line(m, [[HX, HY - 34], [HX, HY + 34]], 3); },
    twins: function (m) { disc(m, HX, HY + 26, 12); return disc(m, HX, HY - 26, 12); },
    mill: function (m) {
      disc(m, HX, HY, 7);
      for (var k = 0; k < 3; k++) line(m, curve(10, function (q) { var a = 2.094 * k + 0.9 * q; return [HX + 48 * q * Math.cos(a), HY + 48 * q * Math.sin(a)]; }), 3);
      return m;
    },
    fish: function (m) {
      for (var i = 0; i <= 50; i++) { var t = i / 50; disc(m, HX - 40 + 88 * t, HY, 1 + 17 * Math.pow(Math.sin(Math.PI * Math.pow(t, 0.62)), 0.9)); }
      line(m, [[HX + 44, HY], [HX + 64, HY + 17]], 2.5); return line(m, [[HX + 44, HY], [HX + 64, HY - 17]], 2.5);
    }
  };

  // ---------------------------------------------------------------- the levels
  // `goal` says which measured number counts; `marks` are its one, two and three star values.
  // `bare` numbers were measured with this same solver on the untouched shape.
  var LEVELS = [
    { id: "less", name: "Less by more", ask: "Add to this post, and make the current push it less.", world: "ocean", wind: 0.2, given: function (m) { return disc(m, HX, HY, 16); }, ink: 1500,
      goal: "drag", marks: [88, 76, 67], unit: "% of the bare post’s drag", low: true,
      why: "Most of a blunt post’s drag is the low pressure sucking at its back. A long tail lets the water close up gently, and the suction goes. It is why fish are shaped like fish." },
    { id: "hush", name: "Hush", ask: "This wire hums because its wake swings from side to side. Quieten it.", world: "forest", wind: 1, given: function (m) { return disc(m, HX, HY, 16); }, ink: 700,
      goal: "swing", marks: [45, 20, 6], unit: "% of its swing left", low: true,
      why: "The two sides of the wake take turns, and to take turns they have to feel each other. A plate behind the wire keeps them apart. Fins and spirals on chimneys do the same job." },
    { id: "tune", name: "Play an A", ask: "Draw a wire that hums at 110 Hz, the A string of a guitar.", world: "desert", wind: 1, ink: 2400,
      goal: "note", target: 110, marks: [100, 50, 20], unit: "cents from A", low: true,
      why: "The pitch is about a fifth of the wind speed divided by the width: thin wires sing high, thick ones low. The Greeks built harps for the wind to play this way." },
    { id: "lift", name: "Lift off", ask: "Draw a wing. The more lift for each bit of drag, the better.", world: "forest", wind: 2, ink: 1500,
      goal: "glide", marks: [2, 3.2, 4.2], unit: "times more lift than drag",
      why: "Tip the front up a little and the air is turned down; the wing is pushed up in return. Too steep, and the flow lets go: that is a stall. This wing is a few millimetres long, the size of an insect’s." },
    { id: "mill", name: "Windmill", ask: "It is pinned at the centre and free to turn. Draw something the wind will spin.", world: "arctic", wind: 2, given: function (m) { return disc(m, HX, HY, 7); }, ink: 2200, free: true,
      goal: "turns", marks: [30, 75, 120], unit: "turns a second",
      why: "A shape that looks the same from both sides is pushed equally both ways, and only rocks. Hooks and scoops catch the wind on one side and shed it on the other." },
    { id: "mail", name: "Mail on Mars", ask: "Guide the seeds through the light. The air is so thin that, at this size, it flows like honey.", world: "mars", wind: 3, ink: 2600,
      source: { x: 44, y: 128, r: 7 }, gate: { x: 380, y: 168, r: 17 },
      goal: "mail", marks: [40, 70, 88], unit: "% of seeds delivered",
      why: "Mars has about a sixtieth of our air, so a millimetre-sized thing feels it as syrup. Nothing swirls. The seeds slide along the flow lines, and you bent them." },
    { id: "camp", name: "Camp on Titan", ask: "The air is four times thicker than ours, and restless. Shelter the fire.", world: "titan", wind: 0.5, ink: 800,
      camp: { x: 300, y: 124, w: 40, h: 40 },
      goal: "calm", marks: [85, 70, 60], unit: "% of the wind left", low: true,
      why: "A solid wall throws the wind over itself, and it comes tumbling back. Fences with gaps let a little through and keep the eddies away, which is why farmers plant trees and not walls." }
  ];
  // The journey. The hand is the wind; petals go only where the solved air takes them; a bud that enough of
  // them brush will open. Nothing is counted out loud and nothing can go wrong.
  var JOURNEY = [
    { id: "j-forest", world: "forest", wind: 1.1, line: "The forest is asleep.", from: 144, buds: [[128, 214], [196, 74], [262, 208], [326, 88], [388, 196]] },
    { id: "j-desert", world: "desert", wind: 1.2, line: "Even sand remembers rain.", from: 84, buds: [[120, 176], [186, 226], [250, 150], [308, 214], [352, 138], [396, 222]], stones: [[176, 62, 17]] },
    { id: "j-ocean", world: "ocean", wind: 0.3, line: "Down here, the wind is water.", from: 206, buds: [[122, 98], [182, 148], [238, 62], [300, 132], [348, 66], [396, 128]], stones: [[232, 200, 13], [262, 170, 8]] },
    { id: "j-arctic", world: "arctic", wind: 1.1, line: "Something waits under the snow.", from: 144, buds: [[118, 78], [172, 220], [232, 66], [290, 224], [340, 76], [392, 214]], stones: [[206, 144, 15]] },
    { id: "j-mars", world: "mars", wind: 3, line: "Nothing has ever bloomed here.", from: 72, buds: [[126, 150], [196, 206], [262, 140], [328, 212], [390, 152]] },
    { id: "j-titan", world: "titan", wind: 0.35, line: "So far from the sun, and still.", from: 150, buds: [[112, 76], [164, 224], [214, 84], [262, 222], [310, 74], [352, 216], [398, 96]], stones: [[186, 150, 12], [286, 150, 12]] }
  ];
  // The way home: nothing to do but be there. One flower from each place.
  JOURNEY.push({ id: "j-dawn", world: "dawn", wind: 1, line: "Home again. It is morning.", from: 144, home: true, buds: [[118, 210], [168, 80], [226, 214], [284, 74], [338, 206], [392, 92]] });
  JOURNEY.forEach(function (j) {
    j.kind = "journey"; j.name = ""; j.ask = ""; j.ink = Infinity; j.goal = null;
    j.source = { x: 16, y: j.from, r: 13 };
    j.given = function (m) { (j.stones || []).forEach(function (d) { disc(m, d[0], d[1], d[2]); }); };
  });
  var FREE = { id: "free", name: "Drift", ask: "", world: "forest", wind: 1.5, ink: Infinity, goal: null };
  // The places: what the fluid is, a comfortable wind, and how the wake sounds there.
  // `scale` is in semitones above `root` (Hz). `bell` is the partials of one note: ratio, loudness, seconds.
  var PLACES = {
    forest: { air: "Forest air, 20 °C", wind: 1.5, most: 4, root: 146.83, scale: [0, 2, 4, 7, 9, 12, 14, 16, 19], bell: [[1, 1, 2.2], [2.01, 0.22, 0.9], [3.9, 0.07, 0.3]], hush: 1500, drone: 900, noise: [900, 0.6, 0.035], room: 3.2 },
    desert: { air: "Desert air, 45 °C", wind: 1.5, most: 4, root: 130.81, scale: [0, 2, 3, 7, 9, 12, 14, 15, 19], bell: [[1, 1, 1.9], [2, 0.42, 1.1], [3, 0.2, 0.6], [4.02, 0.08, 0.3]], hush: 1900, drone: 1100, noise: [2300, 0.5, 0.02], room: 4 },
    ocean: { air: "Sea water, 20 °C", wind: 0.4, most: 1.2, root: 98, scale: [0, 4, 7, 11, 12, 14, 16, 19, 23], bell: [[1, 1, 4.2], [2, 0.12, 2.4]], hush: 620, drone: 420, noise: [240, 0.5, 0.09], room: 6.5 },
    arctic: { air: "Arctic air, −30 °C", wind: 1.5, most: 4, root: 329.63, scale: [0, 3, 5, 7, 10, 12, 15, 17, 19], bell: [[1, 0.8, 3.4], [2.76, 0.2, 1.7], [5.4, 0.07, 0.8]], hush: 3600, drone: 1400, noise: [1700, 1.2, 0.022], room: 5.5 },
    mars: { air: "Martian air, −63 °C", wind: 3, most: 4, root: 87.31, scale: [0, 5, 7, 10, 12, 17, 19, 22, 24], bell: [[1, 1, 3], [2, 0.2, 1.4]], hush: 430, drone: 300, noise: [200, 0.7, 0.07], room: 2.4 }, // the thin air there swallows high notes
    dawn: { air: "Forest air, 15 °C", wind: 1, most: 4, root: 146.83, scale: [0, 2, 4, 7, 9, 12, 14, 16, 19], bell: [[1, 1, 3.2], [2.01, 0.22, 1.4], [3.9, 0.06, 0.4]], hush: 1900, drone: 1000, noise: [1000, 0.6, 0.03], room: 4.6 },
    titan: { air: "Titan’s air, −179 °C", wind: 0.4, most: 1.2, root: 73.42, scale: [0, 7, 12, 14, 19, 21, 24, 26, 31], bell: [[1, 1, 5], [1.5, 0.22, 3], [2.99, 0.08, 1.4]], hush: 900, drone: 520, noise: [330, 0.6, 0.06], room: 7 }
  };

  // Weather and matter. Each place has its own, and its own thing to do by pressing and holding.
  // `rise` is the speed (cells a step) a drop, grain or bubble settles at in still air, up or down; `tau` is how
  // many steps it takes to follow the air; `beta` see play-sim.js; `lift` is the push of the gas on the air.
  // kind: 0 streak, 1 flake, 2 bubble. `wet`: what lands on a bud helps it open. The strengths are chosen for play.
  var SKIES = {
    forest: { does: "rain", hold: "Press and hold to bring rain.", found: "After rain, light.", from: "top", kind: 0, size: 15, tint: [0.72, 0.92, 1, 0.7], rise: -0.16, tau: 420, thick: 0.011, lift: -5e-4, fog: [0.3, 0.5, 0.55, 0.32], wide: 20, wet: 0.7 },
    desert: { does: "heat", hold: "Press and hold to warm the sand. Hot air rises.", found: "On a clear night, the whole river of stars.", from: "wind", kind: 1, size: 3.4, tint: [1, 0.76, 0.5, 0.62], rise: -0.012, tau: 260, thick: 0.02, lift: 9e-4, fog: [1, 0.46, 0.16, 0.5], bend: 0.07, wide: 17, dry: true },
    ocean: { does: "bubbles", hold: "Press and hold to breathe out bubbles.", found: "Someone heard you.", from: "bottom", kind: 2, size: 11, tint: [0.7, 0.96, 1, 0.85], rise: 0.055, tau: 90, beta: 2.4, thick: 0.0007, lift: 6e-4, fog: [0.2, 0.6, 0.7, 0.16], wide: 15, pours: 0.003, wet: 0.7, swell: 1 },
    arctic: { does: "ice", hold: "Press and hold to grow ice. It will not last.", found: "Make a wish.", from: "top", kind: 1, size: 5, tint: [0.92, 0.97, 1, 0.85], rise: -0.022, tau: 50, thick: 0.007, dry: true },
    mars: { does: "devil", hold: "Press and hold to raise a dust devil.", found: "Two small moons. And there, that blue one, is home.", from: "wind", kind: 1, size: 3.2, tint: [1, 0.62, 0.42, 0.6], rise: -0.004, tau: 60, thick: 0.012, wide: 26 },
    titan: { does: "cold", hold: "Press and hold to let the cold air fall.", found: "The haze parts, and there it is.", from: "top", kind: 0, size: 24, tint: [1, 0.86, 0.55, 0.62], rise: -0.04, tau: 700, thick: 0.002, lift: -7e-4, fog: [0.95, 0.72, 0.34, 0.36], wide: 20, wet: 1 }
  };

  // ---------------------------------------------------------------- state
  var level = FREE, given = blank(), ink = blank(), ice = blank(), floes = [], past = [], tool = "draw", size = 3, playing = false, started = false, seen = true;
  var sent = false, saved = {};
  try { saved = JSON.parse(localStorage.getItem("slipstream") || "{}") || {}; } catch (e) { /* private window */ }
  function keep() { try { localStorage.setItem("slipstream", JSON.stringify(saved)); } catch (e) { /* private window */ } }
  var flowers = [], woke = 0, breeze = 0, touched = false, log = [], changed = 0, result = null, won = 0, seeds = [], where = new Float32Array(1024).fill(-1), calm = [], used = 0, tall = 0, left = 0, right = 0;

  // The title is a thing in the tunnel: its letters are laid on the lattice where the page shows them.
  function letters() {
    var h1 = $("[data-title-word]"), box = canvas.getBoundingClientRect(), k = 2, c = document.createElement("canvas"), g, st = getComputedStyle(h1), m = blank();
    c.width = Math.max(2, Math.round(box.width * k)); c.height = Math.max(2, Math.round(box.height * k)); g = c.getContext("2d", { willReadFrequently: true });
    var range = document.createRange(); range.selectNodeContents(h1); var q = range.getBoundingClientRect();
    g.scale(k, k); g.font = st.fontWeight + " " + st.fontSize + " " + st.fontFamily; if ("letterSpacing" in g) g.letterSpacing = st.letterSpacing;
    var t = g.measureText(h1.textContent), up = t.fontBoundingBoxAscent, down = t.fontBoundingBoxDescent;
    g.fillText(h1.textContent, q.left - box.left, q.top - box.top + q.height * up / (up + down));
    var px = g.getImageData(0, 0, c.width, c.height).data;
    for (var j = 0; j < NY; j++) for (var i = 0; i < NX; i++) {
      var sum = 0;
      for (var a = 0; a < 9; a++) { var p = air.toScreen(i + 0.17 + 0.33 * (a % 3), j + 0.17 + 0.33 * Math.floor(a / 3)), x = Math.floor(p[0] * c.width), y = Math.floor(p[1] * c.height); if (x >= 0 && y >= 0 && x < c.width && y < c.height) sum += px[(y * c.width + x) * 4 + 3]; }
      m[j * NX + i] = sum / 9;
    }
    return m;
  }
  var titled = false, melt = 0;
  function push() {
    var rg = new Uint8Array(NX * NY * 2), far = 1, moment = 0, top = -1, low = NY, a = NX, b = -1;
    used = 0;
    for (var j = 0, k = 0; j < NY; j++) for (var i = 0; i < NX; i++, k++) {
      var g = given[k], c = ice[k], v = Math.max(g, ink[k], c);
      if (!v) continue;
      rg[k * 2] = v; rg[k * 2 + 1] = Math.max(c, level.kind === "journey" && !titled ? 0 : g);
      if (ink[k] > g) used += (ink[k] - g) / 255;
      if (v > 127) {
        var d = (i + 0.5 - HX) * (i + 0.5 - HX) + (j + 0.5 - HY) * (j + 0.5 - HY);
        moment += d; if (d > far) far = d;
        if (j > top) top = j; if (j < low) low = j; if (i < a) a = i; if (i > b) b = i;
      }
    }
    tall = top < 0 ? 0 : top - low + 1; left = a; right = b;
    air.shape(rg);
    air.inertia = 6 * moment + 1; air.far = Math.sqrt(far); // six times as heavy as the air it moves
    fresh();
  }
  function fresh() { log = []; changed = air.taken; result = null; seeds = []; calm = []; ups = []; before = 0; }
  function remember() { past.push(ink.slice()); if (past.length > 30) past.shift(); }

  function open(next, quiet) {
    melt = 0; titled = false; air.white = 0; stage.classList.remove("titled");
    level = next; won = 0; past = [];
    given = blank(); ink = blank(); ice = blank(); floes = []; still_();
    if (level.given) level.given(given);
    air.source = level.source || null; air.free = !!level.free;
    var trip = level.kind === "journey";
    climate(trip && !level.home); born = 0; used_ = 0; hinted = false; air.wonder = 0; marvel_ = false;
    air.petals = trip; air.rows = 2; air.awake = trip ? 0 : 1; air.lit = []; woke = 0; touched = false;
    flowers = trip ? level.buds.map(function (b, i) { return { x: b[0], y: b[1], fed: 0, open: 0, lean: 0, n: i, glow: 0, ring: 0, kind: level.home ? JOURNEY[i].world : level.world }; }) : [];
    air.open = trip ? [] : null;
    if (level.home) flowers.forEach(function (f, i) { setTimeout(function () { if (level.home && flowers[i] === f && started) { f.fed = 1; f.sung = true; bloomed(); pluck(f, 0.26); tune(); } }, 5200 + 2600 * i); });
    if (air.source) air.gather();
    air.look = looks.indexOf(look);
    air.set(level.world, level.wind); air.restart();
    push();
    stage.dataset.world = level.world; stage.dataset.level = level.id;
    $("[data-name]").textContent = level.name; $("[data-ask]").textContent = level.ask;
    all("[data-go]").forEach(function (b) { b.setAttribute("aria-current", String(b.dataset.go === level.id)); });
    all("[data-only]").forEach(function (e) { e.hidden = e.dataset.only.split(" ").indexOf(level.kind || (level === FREE ? "free" : "game")) < 0; });
    all("[data-trip]").forEach(function (b) { b.setAttribute("aria-current", String(b.dataset.trip === level.world)); });
    $("[data-onward]").hidden = true; say_(trip ? level.line : "");
    showWind(); settle();
    all("[data-world-to]").forEach(function (b) { b.setAttribute("aria-pressed", String(b.dataset.worldTo === level.world)); });
    $("[data-spin]").setAttribute("aria-pressed", String(air.free)); $("[data-weather]").setAttribute("aria-pressed", "false");
    closeWin(); stars(); pick(trip ? "wind" : "draw"); quieten();
    if (!quiet) { started = true; stage.classList.add("on"); if (!playing) toggle(true); }
  }
  // The weather of a place comes and goes by itself: calm, building, passing.
  var born = 0, used_ = 0, hinted = false, marvel_ = false, storm = 0, open_sky = false;
  function climate(on) { air.sky = on ? SKIES[level === FREE ? air.world : level.world] : null; air.amount = 0; storm = 0; air.swell = [0, 0, 0]; still_(); open_sky = on; }
  function still_() { air.pour.k = 0; air.whirl[3] = 0; if (hand) hand.on = false; }
  function smooth(x) { x = Math.max(0, Math.min(1, x)); return x * x * (3 - 2 * x); }
  function weather(ms, t) {
    var k = air.sky;
    if (!k) return;
    if (started) born += ms;
    var q = ((born / 1000 + 66 - 12) % 66) / 66, turnOf = started ? smooth(q / 0.12) * smooth((0.5 - q) / 0.16) : 0.25;
    storm = turnOf;
    air.amount = k.does === "ice" ? 0.22 + 0.78 * storm : k.does === "devil" ? 0.15 + 0.85 * storm : k.does === "bubbles" ? 0.4 + 0.6 * storm : storm;
    // Long waves cross the sea all the time, and the desert and the snow when it blows.
    var sway = k.does === "bubbles" ? 1.1e-5 * (0.45 + 0.55 * storm) : k.does === "heat" || k.does === "ice" ? 1.6e-5 * storm : 0;
    air.swell = [sway, 0.022, (air.taken % 628318) * 0.0009];
    power(ms, t);
    // What the player makes is remembered, and answered once.
    if (started && level.kind === "journey" && !hinted && !air.pour.k && (born > 26000 || flowers.some(function (f) { return f.fed >= 1; })) && flowers.some(function (f) { return f.fed < 1; })) { hinted = true; say_(k.hold); }
    if (marvel_) air.wonder += (1 - air.wonder) * (1 - Math.pow(0.988, beat));
  }
  function power(ms, t) {
    var k = air.sky, on = false, p = null;
    if (hand && hand.from && started && (level.kind === "journey" || tool === "stir")) {
      if (!hand.on && performance.now() - hand.since > 340) { if (Math.hypot(hand.p[0] - hand.from[0], hand.p[1] - hand.from[1]) < 9) hand.on = true; else { hand.from = hand.p; hand.since = performance.now(); } }
      if (hand.on) { on = true; p = hand.p; }
    } else if (held[" "]) { on = true; ghost.a = Math.max(ghost.a, 0.5); p = [ghost.x, ghost.y]; }
    var to = on ? 1 : 0, now = air.pour.k + (to - air.pour.k) * (1 - Math.exp(-ms / (on ? 260 : 170)));
    if (now < 0.01) now = 0;
    if (p) { air.pour.x = p[0]; air.pour.y = p[1]; }
    air.pour.k = now;
    if (k.does === "devil") {
      if (now > 0 || storm < 0.05) air.whirl = [air.pour.x, air.pour.y, 26, 0.75 * air.U * now * 1.6];
      else { var a = born / 1000 * 0.21; air.whirl = [260 + 130 * Math.sin(a), 140 + 62 * Math.sin(1.7 * a + 1), 22, 0.8 * air.U * storm]; } // one that wanders by itself
    }
    if (k.does === "ice") freeze(on ? p : null, ms);
    if (!on) return;
    used_ += ms; breeze = Math.min(1, breeze + 0.02 * beat); touched = true; hinted = true;
    if (k.does === "bubbles" && Math.random() < 0.007 * ms * 0.5) blip();
    if (!marvel_ && used_ > 7000 && level.kind === "journey") {
      marvel_ = true; saved.seen = saved.seen || {}; saved.seen[level.world] = 1; keep(); stars(); event("found_" + level.world);
      var here = level; setTimeout(function () { if (level === here) { say_(k.found); chime(2); } }, 900);
    }
  }
  // Ice: floes that grow under the hand and melt from the outside in. The solver sees them as any other wall.
  var chill = 0;
  function freeze(p, ms) {
    var now = air.taken, near = p && !flowers.some(function (f) { return Math.hypot(f.x - p[0], f.y - p[1]) < 32; }) && p[0] > 42 && p[0] < 470 && p[1] > 28 && p[1] < NY - 28;
    if (near) {
      var f = floes[floes.length - 1];
      if (!f || Math.hypot(f.x - p[0], f.y - p[1]) > 30 || f.old) { if (f) f.old = true; f = { x: p[0], y: p[1], r: 2, a: floes.length * 0.7 }; floes.push(f); if (floes.length > 14) floes.shift(); }
      f.r = Math.min(24, f.r + ms * 0.011); f.t = now;
    } else if (floes.length) floes[floes.length - 1].old = true;
    if (!floes.length || (chill += ms) < 90) return;
    floes.forEach(function (f) { if (now - f.t > 7000) f.r -= chill * 0.0016; });
    chill = 0; floes = floes.filter(function (f) { return f.r > 1.6; });
    ice = blank();
    floes.forEach(function (f) { for (var i = 0; i < 3; i++) { var c = f.r * Math.cos(f.a + i * 1.0472), s = f.r * Math.sin(f.a + i * 1.0472); brush(ice, f.x - c, f.y - s, f.x + c, f.y + s, Math.max(1.2, f.r * 0.13), 1); }
      for (i = 0; i < 6; i++) [0.6].forEach(function (q) { var a = f.a + i * 1.0472, x = f.x + q * f.r * Math.cos(a), y = f.y + q * f.r * Math.sin(a), l = f.r * 0.36; [1, -1].forEach(function (z) { brush(ice, x, y, x + l * Math.cos(a + z * 1.0472), y + l * Math.sin(a + z * 1.0472), Math.max(1, f.r * 0.09), 1); }); });
      disc(ice, f.x, f.y, f.r * 0.3); });
    push();
  }
  // Rain, bubbles and slow methane count too, when they land on a bud.
  air.onDrops = function (d) {
    var k = air.sky;
    if (!k || !k.wet || !flowers.length || !started || level.home) return;
    flowers.forEach(function (f) {
      if (f.fed >= 1) return;
      var hit = 0;
      for (var i = 0; i < d.length; i += 4) if (d[i + 2] >= 0) { var a = d[i] + d[i + 1] - f.x, b = d[i + 2] + d[i + 3] - f.y; if (a * a + b * b < 260) hit++; }
      if (hit) { f.glow = Math.min(1, f.glow + 0.02 * hit); feed(f, Math.min(hit, 14) * k.wet * beat); }
    });
  };
  function stars() {
    all("[data-trip]").forEach(function (b) { b.dataset.awake = String((saved.trip || {})[b.dataset.trip] || 0); b.dataset.seen = String((saved.seen || {})[b.dataset.trip] || 0); });
    LEVELS.forEach(function (l) {
      var n = (saved[l.id] || {}).stars || 0, b = $('[data-go="' + l.id + '"]');
      b.dataset.stars = String(n);
      b.setAttribute("aria-label", l.name + (n ? ", " + n + (n === 1 ? " star" : " stars") : ""));
    });
  }

  // ---------------------------------------------------------------- measuring
  var thirds = 0, peak = 0, ups = [], before = 0, was = 0, slow = 0, lastAt = 0;
  air.onForce = function (fx, fy, moment, at) {
    if (at < changed + 300) { lastAt = at; return; }
    if (air.free) { air.torque(moment, Math.min(48, at - lastAt)); var third = Math.floor(air.angle / 2.0944); if (third !== thirds) { thirds = third; if (Math.abs(air.omega) * 60 > 0.02) eddy(0); } }
    var q = 0.5 * air.U * air.U, s = { t: at, d: fx / q, l: fy / q, w: air.omega };
    log.push(s);
    while (log.length > 2 && s.t - log[0].t > 9000) log.shift();
    // The beat of the wake: when the sideways push crosses its own slow average, going up.
    slow += (s.l - slow) * Math.min(1, (at - lastAt) / 2500);
    var v = s.l - slow;
    peak = Math.max(peak * 0.995, Math.abs(v) / SIZE);
    if (before * v < 0 && Math.abs(v - before) > 0.02) eddy(v > 0 ? 1 : -1);
    if (before < 0 && v >= 0) { ups.push(was + (at - was) * (-before / (v - before))); if (ups.length > 7) ups.shift(); }
    before = v; was = at; lastAt = at;
  };
  air.onSeeds = function (d, at) {
    var g = level.gate;
    if (flowers.length) { if (started) tend(d, at); return; }
    if (!g) return;
    for (var i = 0; i < 1024; i++) {
      var x = d[i * 4] + d[i * 4 + 1], y = d[i * 4 + 2] + d[i * 4 + 3], p = where[i];
      if (p >= 0 && p < g.x && x >= g.x && x - p < 60) { var home = Math.abs(y - g.y) < g.r; seeds.push(home ? 1 : 0); if (seeds.length > 420) seeds.shift(); if (home) eddy(0); }
      where[i] = x;
    }
  };
  function bloomed() { air.open = []; flowers.forEach(function (f) { if (f.fed >= 1) air.open.push(f.x, f.y); }); }
  function feed(f, much) {
    f.fed = Math.min(1, f.fed + much / 2600);
    if (f.fed >= 1) { pluck(f, 0.3); f.sung = true; tune(); bloomed(); if (flowers.every(function (q) { return q.fed >= 1; })) awaken(); }
  }
  var tended = 0;
  function tend(d, at) { // which petals are touching which buds, and how the air there leans
    var n = d.length / 8, part = Math.max(0, Math.min(3, (at - tended) / 16)); tended = at; // the same on a slow machine
    flowers.forEach(function (f) {
      var hit = 0, lean = 0;
      for (var i = 0; i < n; i++) {
        var x = d[i * 4] + d[i * 4 + 1], y = d[i * 4 + 2] + d[i * 4 + 3], a = x - f.x, b = y - f.y;
        if (a * a + b * b < 225) { hit++; if (where[i] >= 0) lean += Math.max(-9, Math.min(9, x - where[i])); }
      }
      if (hit) { f.lean += (lean / hit * 0.05 - f.lean) * 0.1; f.glow = Math.min(1, f.glow + 0.03 * hit); }
      if (f.fed < 1 && hit && !level.home) {
        if (Math.random() < 0.012 * hit) pluck(f, 0.03 + 0.03 * f.fed);
        feed(f, Math.min(hit, 14) * part);
      }
    });
    for (var i = 0; i < n; i++) where[i] = d[i * 4] + d[i * 4 + 1];
  }
  function awaken() {
    saved.trip = saved.trip || {}; if (!level.home) saved.trip[level.world] = 1; keep(); stars();
    event("awake_" + level.world);
    var here = level;
    setTimeout(function () { if (level === here) chime(3); }, 1400);
    setTimeout(function () {
      if (level !== here) return;
      $("[data-onward]").textContent = level.world === "titan" ? "Home" : "Onward"; $("[data-onward]").hidden = false;
    }, 4200);
  }
  function say_(t, stay_) { // a line of the story: it comes, and it goes
    var e = $("[data-line]"); e.textContent = t; e.classList.toggle("up", !!t); clearTimeout(say_.t);
    if (t && !stay_) say_.t = setTimeout(function () { e.classList.remove("up"); if (level === JOURNEY[0] && !touched) setTimeout(function () { if (!touched && level === JOURNEY[0]) say_(coarse ? "You are the wind. Draw your finger through the petals." : "You are the wind. Move through the petals.", true); }, 900); }, 4200);
  }
  function span(n) { // means over the last n steps, once there are that many since the last change
    if (!log.length) return null;
    var end = log[log.length - 1].t, d = 0, l = 0, w = 0, s = 0, k = 0, i;
    if (end - changed < n + 1500 || end - log[0].t < n * 0.92) return null;
    for (i = log.length - 1; i >= 0 && end - log[i].t <= n; i--) { d += log[i].d; l += log[i].l; w += log[i].w; k++; }
    d /= k; l /= k; w /= k;
    for (i = log.length - 1; i >= 0 && end - log[i].t <= n; i--) s += (log[i].l - l) * (log[i].l - l);
    return { d: d, l: l, w: w, swing: Math.sqrt(s / k) };
  }
  function hum() { // hertz, in the world's own time; 0 until five beats agree
    if (ups.length < 5 || air.free) return 0;
    var n = ups.length, p = [], i;
    for (i = n - 4; i < n; i++) p.push(ups[i] - ups[i - 1]);
    var hi = Math.max.apply(null, p), lo = Math.min.apply(null, p), mean = (ups[n - 1] - ups[n - 5]) / 4;
    if (was - ups[n - 1] > mean * 2.2 || hi - lo > 0.16 * mean) return 0;
    return 1 / (mean * air.dt);
  }
  var BARE = { drag: 1.569, swing: 0.371 }; // the 2 mm post on its own, as coefficients on its width
  function score() {
    var s = span(level.goal === "swing" ? 5400 : 4200), f;
    switch (level.goal) {
      case "drag": return s && s.d / SIZE / BARE.drag * 100;
      case "swing": return s && s.swing / SIZE / BARE.swing * 100;
      case "note": f = hum(); return s && f && s.swing / SIZE > 0.02 ? Math.abs(1200 * Math.log(f / level.target) / Math.LN2) : null;
      case "glide": return s && s.d > 0 ? Math.max(0, s.l / s.d) : null;
      case "turns": return s && Math.abs(s.w) / (2 * Math.PI * air.dt);
      case "mail": return seeds.length >= 200 ? seeds.reduce(function (a, b) { return a + b; }, 0) / seeds.length * 100 : null;
      case "calm": return calm.length >= 100 ? calm.reduce(function (a, b) { return a + b; }, 0) / calm.length * 100 : null;
    }
    return null;
  }
  function rank(v) { var n = 0; level.marks.forEach(function (m) { if (level.low ? v <= m : v >= m) n++; }); return n; }
  function nice(v) { return v === null ? "–" : v >= 100 ? String(Math.round(v)) : v >= 10 ? String(Math.round(v)) : v.toFixed(1); }

  // ---------------------------------------------------------------- sound
  // Two things, both from the flow. Under everything, the hum: the beat of the sideways push at its true
  // pitch, softened, with its own octave and fifth. Over it, a note for every eddy that lets go: which
  // side it leaves from sets left or right, how hard it pulls sets the pitch, from the place's own scale.
  var ear = null, loud = false, lastNote = 0, walk = 0;
  function listen(on) {
    loud = on; all("[data-sound]").forEach(function (b) { b.setAttribute("aria-pressed", String(on)); });
    if (on && !ear) build();
    if (ear) { ear.c.resume(); level_(on && playing); }
  }
  function level_(on) { if (ear) ear.out.gain.setTargetAtTime(on ? 0.62 : 0, ear.c.currentTime, 0.5); }
  function build() {
    var A = window.AudioContext || window.webkitAudioContext;
    if (!A) return;
    var c = new A(), out = c.createGain(), limit = c.createDynamicsCompressor(), dry = c.createGain(), wet = c.createGain(), soft = c.createBiquadFilter();
    out.gain.value = 0; dry.gain.value = 0.5; wet.gain.value = 0.85; soft.type = "lowpass"; soft.Q.value = 0.2;
    soft.connect(dry); dry.connect(out); wet.connect(out); out.connect(limit); limit.connect(c.destination);
    var hum = c.createGain(), dull = c.createBiquadFilter();
    hum.gain.value = 0; dull.type = "lowpass"; dull.Q.value = 0.3; hum.connect(dull); dull.connect(soft);
    var voices = [[0.5, 0.34], [1, 0.5], [1.5, 0.12], [2, 0.16]].map(function (v) {
      var o = c.createOscillator(), g = c.createGain();
      o.frequency.value = 110 * v[0]; o.detune.value = (v[0] - 1) * 5; g.gain.value = v[1]; o.connect(g); g.connect(hum); o.start();
      return { o: o, k: v[0] };
    });
    var b = c.createBuffer(1, c.sampleRate * 4, c.sampleRate), d = b.getChannelData(0), y = 0;
    for (var i = 0; i < d.length; i++) { y = 0.96 * y + 0.04 * (Math.random() * 2 - 1); d[i] = y * 4 * Math.min(1, i / 4000, (d.length - i) / 4000); }
    var n = c.createBufferSource(), band = c.createBiquadFilter(), breath = c.createGain();
    n.buffer = b; n.loop = true; band.type = "bandpass"; breath.gain.value = 0; n.connect(band); band.connect(breath); breath.connect(soft); n.start();
    ear = { c: c, out: out, wet: wet, soft: soft, hum: hum, dull: dull, voices: voices, band: band, breath: breath, tap: limit, room: null, choir: [] };
    for (var q = 0; q < 7; q++) { var o1 = c.createOscillator(), g1 = c.createGain(), l1 = c.createOscillator(), a1 = c.createGain(), t1 = c.createGain(); g1.gain.value = 0; t1.gain.value = 0.75; l1.frequency.value = 0.05 + 0.017 * q; a1.gain.value = 0.25; l1.connect(a1); a1.connect(t1.gain); o1.connect(t1); t1.connect(g1); g1.connect(dull); o1.start(); l1.start(); ear.choir.push({ o: o1, g: g1 }); }
    var w = c.createBuffer(1, c.sampleRate * 3, c.sampleRate), e = w.getChannelData(0); // drops and grains: many tiny ticks, not a hiss
    for (i = 0; i < e.length; i++) e[i] = Math.random() < 0.012 ? (Math.random() * 2 - 1) * 0.9 : (i ? e[i - 1] * 0.72 : 0) + (Math.random() * 2 - 1) * 0.025;
    var m = c.createBufferSource(), tone = c.createBiquadFilter(), fall = c.createGain();
    m.buffer = w; m.loop = true; tone.type = "bandpass"; tone.Q.value = 0.5; fall.gain.value = 0; m.connect(tone); tone.connect(fall); fall.connect(soft); m.start();
    ear.tone = tone; ear.fall = fall;
    settle();
  }
  // A bubble rings as it leaves: 3.26 metres a second over its radius, so one a couple of millimetres across sings here.
  function blip() {
    if (!ear || !loud) return;
    var c = ear.c, t = c.currentTime + Math.random() * 0.1, f = 3.26 / (0.0022 + 0.0034 * Math.random()), o = c.createOscillator(), g = c.createGain();
    o.frequency.setValueAtTime(f, t); o.frequency.exponentialRampToValueAtTime(f * 1.35, t + 0.09);
    g.gain.setValueAtTime(0, t); g.gain.linearRampToValueAtTime(0.05, t + 0.008); g.gain.exponentialRampToValueAtTime(0.0001, t + 0.12);
    o.connect(g); g.connect(ear.soft); o.start(t); o.stop(t + 0.14);
  }
  var FALLS = { rain: [2300, 0.16], heat: [1500, 0.05], bubbles: [500, 0], ice: [3000, 0.02], devil: [420, 0.13], cold: [700, 0.16] };
  function settle() { // the room and the colour of a place
    if (!ear) return;
    var p = PLACES[air.world], c = ear.c, n = Math.floor(c.sampleRate * p.room), b = c.createBuffer(2, n, c.sampleRate), t = c.currentTime;
    for (var k = 0; k < 2; k++) { var d = b.getChannelData(k), y = 0; for (var i = 0; i < n; i++) { var q = i / n; y += (Math.random() * 2 - 1 - y) * (0.75 - 0.6 * q); d[i] = y * Math.pow(1 - q, 2.6) * Math.min(1, i / 900); } }
    var room = c.createConvolver(); room.buffer = b;
    if (ear.room) ear.soft.disconnect(ear.room);
    ear.soft.connect(room); room.connect(ear.wet); ear.room = room;
    ear.soft.frequency.setTargetAtTime(p.hush * 2.2, t, 0.4); ear.dull.frequency.setTargetAtTime(p.drone, t, 0.4);
    ear.band.frequency.setTargetAtTime(p.noise[0], t, 0.6); ear.band.Q.setTargetAtTime(p.noise[1], t, 0.6);
  }
  var ORDER = [0, 2, 4, 1, 5, 3, 6];
  function quieten() { if (ear) ear.choir.forEach(function (v) { v.g.gain.setTargetAtTime(0, ear.c.currentTime, 0.8); }); }
  function pitch(f) { var p = PLACES[air.world]; return p.root * Math.pow(2, p.scale[ORDER[f.n % 7]] / 12); }
  function pluck(f, much) { if (ear && loud) note(pitch(f) * (f.n % 2 ? 2 : 1), much, (f.x - 260) / 320, ear.c.currentTime + 0.01); }
  function tune() { // every open flower holds its own soft note, so a waking place becomes a chord
    if (!ear) return;
    flowers.forEach(function (f) { var v = ear.choir[f.n], t = ear.c.currentTime; if (f.sung) { v.o.frequency.setTargetAtTime(pitch(f), t, 0.02); v.g.gain.setTargetAtTime(0.055, t, 2.2); } });
  }
  function eddy(side) {
    if (!ear || !loud || !started) return;
    var now = ear.c.currentTime;
    if (now - lastNote < 0.21) return;
    lastNote = now;
    var p = PLACES[air.world], steady = [0, 2, 1, 3, 0, 4, 2, 5][walk++ % 8];
    var i = Math.min(p.scale.length - 1, Math.max(0, Math.round(Math.min(1, peak / 1.1) * 3 + steady * 0.75 + (side < 0 ? 0 : 1))));
    note(p.root * Math.pow(2, p.scale[i] / 12), 0.1 + 0.1 * Math.min(1, peak), side * 0.45, now + 0.01);
  }
  function note(f, much, side, t) {
    var p = PLACES[air.world], c = ear.c, pan = c.createStereoPanner ? c.createStereoPanner() : c.createGain();
    if (pan.pan) pan.pan.value = side;
    pan.connect(ear.soft);
    p.bell.forEach(function (q) {
      var o = c.createOscillator(), g = c.createGain();
      o.frequency.value = f * q[0]; g.gain.setValueAtTime(0, t); g.gain.linearRampToValueAtTime(much * q[1], t + 0.03); g.gain.exponentialRampToValueAtTime(0.0001, t + q[2]);
      o.connect(g); g.connect(pan); o.start(t); o.stop(t + q[2] + 0.05);
    });
  }
  function sing() {
    if (!ear || !loud) return;
    var f = hum(), s = span(2200), t = ear.c.currentTime, p = PLACES[air.world];
    ear.hum.gain.setTargetAtTime(f > 24 && f < 1600 && s ? Math.min(0.3, s.swing / SIZE * 0.5) * (level.goal === "note" ? 1.5 : 1) : 0, t, 0.9);
    if (f) ear.voices.forEach(function (v) { v.o.frequency.setTargetAtTime(f * v.k, t, 0.25); });
    var sky = air.sky && FALLS[air.sky.does], much = sky ? Math.max(0.6 * storm, air.pour.k) : 0;
    if (sky) ear.tone.frequency.setTargetAtTime(sky[0], t, 0.3);
    ear.fall.gain.setTargetAtTime(sky ? sky[1] * much : 0, t, 0.6);
    var gust = s ? Math.min(1, s.swing / SIZE) : 0.2; // the breath rises and falls with the push on the shape
    ear.band.frequency.setTargetAtTime(p.noise[0] * (1 + 0.9 * breeze), t, 0.25);
    ear.breath.gain.setTargetAtTime(p.noise[2] * (1 + 2.6 * breeze) * (0.5 + 0.5 * air.wind / p.wind) * (0.75 + 0.6 * gust + 0.25 * Math.sin(t * 0.35)), t, breeze > 0.2 ? 0.18 : 0.8);
  }
  function chime(n) {
    if (!ear || !loud) return;
    var p = PLACES[air.world];
    [0, 2, 3, 5].slice(0, n + 1).forEach(function (i, k) { note(2 * p.root * Math.pow(2, p.scale[i] / 12), 0.12, (k - 1) * 0.3, ear.c.currentTime + 0.05 + k * 0.32); });
  }

  // ---------------------------------------------------------------- what the player sees over the air
  var looks = ["silk", "spin", "push"], look = "silk", hover = null, arrow = [0, 0];
  function css(c, a) { return "rgba(" + c.map(function (v) { return Math.round(Math.min(1, v) * 255); }).join(",") + "," + a + ")"; }
  function draw(time) {
    var w = canvas.width, h = canvas.height, L = air.light();
    if (over.width !== w || over.height !== h) { over.width = w; over.height = h; }
    pen.clearRect(0, 0, w, h);
    var px = air.turned ? h / air.view[2] : w / air.view[2], at = function (x, y) { var s = air.toScreen(x, y); return [s[0] * w, s[1] * h]; };
    pen.lineCap = "round"; pen.lineJoin = "round";
    if (level.gate) { // two lights and the light between them
      var g = level.gate, a = at(g.x, g.y - g.r), b = at(g.x, g.y + g.r), good = result !== null && level.goal === "mail" ? result / 100 : 0;
      var glow = pen.createLinearGradient(a[0], a[1], b[0], b[1]);
      glow.addColorStop(0, css(L.ps, 0.95)); glow.addColorStop(0.5, css(L.ps, 0.18 + 0.6 * good)); glow.addColorStop(1, css(L.ps, 0.95));
      pen.strokeStyle = glow; pen.lineWidth = px * 2; pen.shadowColor = css(L.ps, 1); pen.shadowBlur = px * (8 + 10 * good);
      pen.beginPath(); pen.moveTo(a[0], a[1]); pen.lineTo(b[0], b[1]); pen.stroke();
      [a, b].forEach(function (p) { pen.beginPath(); pen.arc(p[0], p[1], px * 3.4, 0, 7); pen.fillStyle = "#fff"; pen.fill(); });
      pen.shadowBlur = 0;
    }
    if (level.camp) { // a camp with a flame that leans and gutters with the wind it really gets
      var c = level.camp, lean = calm.length ? calm[calm.length - 1] : 1, m = at(c.x + c.w / 2, c.y + c.h / 2), r = c.w / 2 * px;
      pen.setLineDash([px * 2, px * 4]); pen.strokeStyle = css(L.ps, 0.7); pen.lineWidth = Math.max(1, px * 0.7);
      pen.beginPath(); pen.arc(m[0], m[1], r, 0, 7); pen.stroke(); pen.setLineDash([]);
      var up = px * 15 * (1 - 0.45 * Math.min(1, lean)), off = px * 13 * Math.min(1.4, lean) + px * 2 * lean * Math.sin(time * 19), t = air.turned ? [m[0] - up * 0.2, m[1] - off - up * 0.6] : [m[0] + off, m[1] - up];
      var fire = pen.createRadialGradient(m[0], m[1], 0, m[0], m[1], px * 17);
      fire.addColorStop(0, "rgba(255,214,130,.55)"); fire.addColorStop(1, "rgba(255,150,40,0)");
      pen.fillStyle = fire; pen.beginPath(); pen.arc(m[0], m[1], px * 17, 0, 7); pen.fill();
      pen.fillStyle = "#ffe2a0"; pen.beginPath(); pen.moveTo(m[0] - px * 3.4, m[1] + px * 3);
      pen.quadraticCurveTo(m[0] - px * 4, m[1] - px * 4, t[0], t[1]); pen.quadraticCurveTo(m[0] + px * 5, m[1] - px * 2, m[0] + px * 3.4, m[1] + px * 3); pen.fill();
    }
    if (flowers.length) garden(w, h, px, at, L, time);
    if (air.free) { var k = at(HX, HY); pen.beginPath(); pen.arc(k[0], k[1], px * 2.3, 0, 7); pen.fillStyle = css(L.ps, 1); pen.fill(); }
    // The push of the air on the whole shape, drawn to scale.
    var s = log.length > 8 && !air.free && level.kind !== "journey" && level.goal !== "mail" && level.goal !== "calm" && tall ? log[log.length - 1] : null;
    var ease = 1 - Math.pow(0.88, beat); arrow[0] += ((s ? s.d : 0) - arrow[0]) * ease; arrow[1] += ((s ? s.l : 0) - arrow[1]) * ease;
    var size_ = Math.hypot(arrow[0], arrow[1]);
    if (size_ > 3 && started) {
      var x0 = Math.min(right + 10, NX - 160), reach = Math.min(1, 95 / size_), p0 = at(x0, HY), p1 = at(x0 + arrow[0] * reach, HY + arrow[1] * reach);
      var th = Math.atan2(p1[1] - p0[1], p1[0] - p0[0]), head = px * 6;
      pen.strokeStyle = pen.fillStyle = "rgba(255,255,255,.92)"; pen.lineWidth = Math.max(1.5, px * 1.1);
      pen.beginPath(); pen.moveTo(p0[0], p0[1]); pen.lineTo(p1[0] - head * 0.7 * Math.cos(th), p1[1] - head * 0.7 * Math.sin(th)); pen.stroke();
      pen.beginPath(); pen.moveTo(p1[0], p1[1]); pen.lineTo(p1[0] - head * Math.cos(th - 0.42), p1[1] - head * Math.sin(th - 0.42)); pen.lineTo(p1[0] - head * Math.cos(th + 0.42), p1[1] - head * Math.sin(th + 0.42)); pen.fill();
    }
    if (ghost.a > 0.02) { var gh = at(ghost.x, ghost.y), gr = pen.createRadialGradient(gh[0], gh[1], 0, gh[0], gh[1], px * 16); gr.addColorStop(0, css(L.ps, 0.34 * ghost.a)); gr.addColorStop(1, css(L.ps, 0)); pen.fillStyle = gr; pen.beginPath(); pen.arc(gh[0], gh[1], px * 16, 0, 7); pen.fill(); }
    if (hover && started && tool !== "stir" && tool !== "wind" && !coarse) {
      var q = at(hover[0], hover[1]);
      pen.beginPath(); pen.arc(q[0], q[1], Math.max(3, (tool === "rub" ? 9 : size) * px), 0, 7);
      pen.strokeStyle = tool === "rub" ? "rgba(255,255,255,.55)" : "rgba(255,255,255,.95)"; pen.lineWidth = Math.max(1, px * 0.6); pen.stroke();
    }
  }

  // Flowers, drawn petal by petal. Each place grows its own kind.
  var KINDS = {
    forest: { n: 8, long: 1, wide: 0.44, tip: 0.5, rows: 2 }, desert: { n: 13, long: 1.12, wide: 0.24, tip: 0.15, rows: 2 }, ocean: { n: 19, long: 1.05, wide: 0.13, tip: 0.8, rows: 3 },
    arctic: { n: 6, long: 1.15, wide: 0.3, tip: 0, rows: 3 }, mars: { n: 5, long: 1.05, wide: 0.62, tip: 0.7, rows: 2 }, dawn: { n: 8, long: 1, wide: 0.44, tip: 0.5, rows: 2 }, titan: { n: 9, long: 1.1, wide: 0.36, tip: 0.3, rows: 3 }
  };
  function petal(l, w, tip) {
    pen.beginPath(); pen.moveTo(0, 0);
    pen.bezierCurveTo(l * 0.28, w, l * (0.72 + 0.2 * tip), w * (0.75 + 0.3 * tip), l, 0);
    pen.bezierCurveTo(l * (0.72 + 0.2 * tip), -w * (0.75 + 0.3 * tip), l * 0.28, -w, 0, 0);
  }
  function garden(w, h, px, at, L, time) {
    var k, all_ = 0;
    flowers.forEach(function (f) {
      f.open += ((f.fed >= 1 ? 1 : 0.34 * f.fed * f.fed) - f.open) * (1 - Math.pow(0.978, beat)); f.glow *= Math.pow(0.96, beat); f.lean *= Math.pow(0.985, beat); k = KINDS[f.kind]; L = air.lights[f.kind]; all_ += f.fed >= 1 ? 1 : 0;
      var p = at(f.x, f.y), sway = (Math.sin(time * 0.7 + f.n * 1.9) * 0.05 + f.lean) , o = f.open, R = px * (5.2 + 11.5 * o) * (0.88 + 0.26 * ((f.n * 0.618) % 1)), pulse = 0.5 + 0.5 * Math.sin(time * 1.3 + f.n * 1.1);
      var cx = p[0] + sway * px * 26, cy = p[1], foot = p[0] - px * 9 * Math.sin(f.n * 2.3), low_ = h + 4;
      pen.lineCap = "round"; // the stem reaches the ground whichever way the screen is held
      var stem = pen.createLinearGradient(0, cy, 0, low_); stem.addColorStop(0, css(L.pb, 0.2 + 0.35 * o)); stem.addColorStop(0.55, css(L.pb, 0.06 + 0.12 * o)); stem.addColorStop(1, css(L.pb, 0.02));
      pen.strokeStyle = stem; pen.lineWidth = px * 0.7;
      pen.beginPath(); pen.moveTo(foot, low_); pen.bezierCurveTo(foot, low_ - (low_ - cy) * 0.45, cx - sway * px * 40, cy + (low_ - cy) * 0.35, cx, cy); pen.stroke();
      var halo = pen.createRadialGradient(cx, cy, 0, cx, cy, R * (2.6 + 0.6 * pulse)), a = 0.1 + 0.1 * pulse * (1 - o) + 0.3 * o + 0.35 * f.glow;
      halo.addColorStop(0, css(L.ps, a)); halo.addColorStop(0.4, css(L.pa, a * 0.35)); halo.addColorStop(1, css(L.pa, 0));
      pen.globalCompositeOperation = "lighter"; pen.fillStyle = halo; pen.beginPath(); pen.arc(cx, cy, R * 3.3, 0, 7); pen.fill(); pen.globalCompositeOperation = "source-over";
      pen.save(); pen.translate(cx, cy); pen.rotate(sway * 1.6 - Math.PI / 2 + f.n * 0.5 * o);
      for (var row = 0; row < k.rows; row++) for (var i = 0; i < k.n; i++) {
        var q = row / k.rows, spread = (i + 0.5 + (row % 2) * 0.5) / k.n * 6.2832 - 3.1416; // closed petals fold together over the heart
        var turn_ = spread * (0.12 + 0.88 * o), len = R * k.long * (1 - 0.27 * q) * (0.86 + 0.14 * Math.sin(i * 5.1 + row)), wide = R * k.wide * (0.42 + 0.58 * o) * (1 - 0.15 * q);
        pen.save(); pen.rotate(turn_);
        var paint_ = pen.createLinearGradient(0, 0, len, 0), t = 0.32 + 0.68 * Math.min(1, o * 1.3 + f.fed * 0.25);
        paint_.addColorStop(0, css(L.ps.map(function (v) { return v * t; }), 0.95)); paint_.addColorStop(0.45, css(L.pa.map(function (v, z) { return (v * 0.8 + L.ps[z] * 0.2) * t; }), 0.9)); paint_.addColorStop(1, css(L.pa.map(function (v) { return (0.35 + v * 0.65) * t; }), 0.82));
        pen.fillStyle = paint_; petal(len, wide, k.tip); pen.fill();
        pen.strokeStyle = css([1, 1, 1], 0.1 + 0.16 * o); pen.lineWidth = Math.max(0.5, px * 0.16); pen.stroke();
        pen.restore();
      }
      if (o > 0.3) for (var j = 0; j < 9; j++) { var th = j * 2.4, d = R * 0.2 * Math.sqrt(j / 9) * o; pen.beginPath(); pen.arc(Math.cos(th) * d, Math.sin(th) * d, px * 0.62, 0, 7); pen.fillStyle = css(L.ps, 0.95); pen.fill(); }
      pen.restore();
    });
    var lit = [], done = all_ === flowers.length;
    air.lively = false;
    flowers.forEach(function (f) {
      var aim = f.fed < 1 ? 0 : done ? 2.6 : 0.36, step = (aim - f.ring) * (1 - Math.pow(done ? 0.9935 : 0.982, beat));
      f.ring += step; if (step > 0.0004) air.lively = true;
      if (f.ring > 0.01) { var q = air.toScreen(f.x, f.y); lit.push(q[0], 1 - q[1], f.ring, Math.min(1, Math.max(0, step * 160 / beat))); }
    });
    air.lit = lit;
    woke += (all_ / flowers.length - woke) * (1 - Math.pow(1 - 0.008, beat)); air.awake = done && flowers[0].ring > 2 ? 1 : 0;
    if (level.home && all_ === flowers.length && !level.said) { level.said = true; event("home"); setTimeout(function () { if (level.home) { say_("Every place is awake. Thank you for the wind.", true); chime(3); } }, 5200); }
  }

  // ---------------------------------------------------------------- the panel
  var big = $("[data-value]"), unit = $("[data-unit]"), bar = $("[data-bar]"), inkBar = $("[data-ink]"), facts = $("[data-facts]"), tick = 0;
  function show() {
    var v = level.goal ? score() : null;
    if (level.goal) {
      result = v;
      var n = v === null ? 0 : rank(v);
      big.textContent = nice(v);
      unit.textContent = v === null ? (level.goal === "note" && log.length > 60 ? "no steady hum yet" : tall || level.goal === "mail" || level.goal === "calm" ? "the air is settling" : "draw to begin") : level.unit;
      if (level.goal === "note" && v !== null) { var f = hum(); unit.textContent = f.toFixed(0) + " Hz, " + Math.round(v) + " cents " + (f > level.target ? "sharp: make it thicker" : "flat: make it thinner"); }
      if (level.goal === "drag" && v !== null && used < 1) unit.textContent = "% : this is the bare post";
      bar.dataset.stars = String(n);
      if (v !== null && n > won && (used > 0 || level.goal === "turns")) win(n, v);
    } else {
      var s = span(3000), h = hum(), c = [];
      if (s && tall) {
        c.push(["Drag coefficient", (s.d / tall).toFixed(2)]); c.push(["Lift coefficient", (s.l / tall).toFixed(2)]);
        if (air.free) c.push(["Turns a second", (Math.abs(s.w) / (2 * Math.PI * air.dt)).toFixed(0)]); else c.push(["Hum", h ? h.toFixed(0) + " Hz" : "none"]);
      } else c.push(["", tall ? "The air is settling" : "Draw something"]);
      facts.innerHTML = "";
      c.forEach(function (r) { var d = document.createElement("div"), a = document.createElement("dt"), b = document.createElement("dd"); a.textContent = r[0]; b.textContent = r[1]; d.appendChild(a); d.appendChild(b); facts.appendChild(d); });
    }
    if (level.ink !== Infinity) inkBar.style.setProperty("--left", String(Math.max(0, 1 - used / level.ink)));
    var re = air.wind * (tall || SIZE) * air.cell / air.worlds[air.world].nu, times = 1 / (air.dt * rate);
    $("[data-re]").textContent = PLACES[air.world].air + " · Reynolds number " + (re < 10 ? re.toFixed(1) : Math.round(re).toLocaleString("en-AU")) +
      (rate > 60 ? " · slowed " + (times > 20 ? Math.round(times / 10) * 10 : Math.round(times)) + " times" : "");
  }
  function win(n, v) {
    won = n; chime(n);
    var best = saved[level.id] || {};
    if (n > (best.stars || 0) || (n === best.stars && (level.low ? v < best.v : v > best.v))) { saved[level.id] = { stars: n, v: Math.round(v * 10) / 10 }; keep(); stars(); }
    var w = $("[data-win]");
    w.hidden = false; w.dataset.stars = String(n);
    $("[data-win-title]").textContent = n === 3 ? "Three stars." : n === 2 ? "Two stars." : "One star.";
    $("[data-win-value]").textContent = nice(v) + (level.goal === "note" || level.goal === "turns" || level.goal === "glide" ? " " : "") + level.unit + (n < 3 ? ". Keep going: three stars at " + level.marks[2] + "." : ".");
    $("[data-why]").textContent = level.why;
    $("[data-next]").hidden = false;
    event("star" + n + "_" + level.id);
  }
  function closeWin() { $("[data-win]").hidden = true; }
  function event(name) { if (window.goatcounter && window.goatcounter.count) window.goatcounter.count({ path: "play_" + name, title: "Slipstream: " + name, event: true }); }

  // ---------------------------------------------------------------- hands
  var LIMIT = [30, 470, 16, NY - 16];
  function spot(e) { var r = canvas.getBoundingClientRect(); return air.toLattice((e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height); }
  function allowed(p) {
    var c = level.camp, s = level.source;
    if (c && Math.hypot(p[0] - c.x - c.w / 2, p[1] - c.y - c.h / 2) < c.w / 2 + size + 2) return false;
    if (s && Math.abs(p[0] - s.x) < 26 && Math.abs(p[1] - s.y) < 26) return false;
    if (level.gate && p[0] > level.gate.x - 30) return false;
    return p[0] > LIMIT[0] && p[0] < LIMIT[1] && p[1] > LIMIT[2] && p[1] < LIMIT[3];
  }
  function toBody(p) { // the drawing turns with the mill
    if (!air.free || !air.angle) return p;
    var c = Math.cos(air.angle), s = Math.sin(air.angle), x = p[0] - HX, y = p[1] - HY;
    return [HX + c * x + s * y, HY - s * x + c * y];
  }
  var hand = null, dirty = false, blown = null;
  function blow(p, u, v) { // cells a millisecond of the hand, to cells a step of the air
    var k = 1000 / (60 * pace);
    air.stir(p[0], p[1], u * k, v * k);
    breeze = Math.min(1, breeze + Math.hypot(u, v) * 0.35);
    if (!touched && started && level.kind === "journey" && breeze > 0.5) { touched = true; if ($("[data-line]").textContent.indexOf("You are") === 0) say_(""); }
  }
  over.addEventListener("pointerdown", function (e) {
    if (e.button || !started) return;
    over.setPointerCapture(e.pointerId); e.preventDefault();
    var p = spot(e); hand = { id: e.pointerId, p: p, t: e.timeStamp, from: p, since: performance.now(), on: false }; hover = p;
    if (tool !== "stir" && tool !== "wind") { remember(); mark(p, p); }
    closeWin();
  });
  over.addEventListener("pointermove", function (e) {
    var p = spot(e); hover = p;
    if (tool === "stir" || tool === "wind" || !started) {
      var o = hand || (tool === "wind" || !started ? blown : null), dt = o ? e.timeStamp - o.t : 0;
      if (o && dt > 0 && dt < 120 && (e.pointerType !== "touch" || hand)) blow(p, (p[0] - o.p[0]) / dt, (p[1] - o.p[1]) / dt);
      blown = { p: p, t: e.timeStamp };
    } else if (hand && hand.id === e.pointerId) mark(hand.p, p);
    if (hand) { hand.p = p; hand.t = e.timeStamp; }
  });
  ["pointerup", "pointercancel"].forEach(function (n) { over.addEventListener(n, function () { hand = null; }); });
  over.addEventListener("contextmenu", function (e) { if (started) e.preventDefault(); }); // a long press is a move here
  over.addEventListener("pointerleave", function () { hover = null; });
  function mark(a, b) {
    if (tool === "draw" && (!allowed(b) || used >= level.ink)) return;
    if (tool === "draw" && !allowed(a)) a = b;
    a = toBody(a); b = toBody(b);
    if (tool === "rub") brush(ink, a[0], a[1], b[0], b[1], 9, 0); else brush(ink, a[0], a[1], b[0], b[1], size, 1);
    dirty = true;
  }
  function pick(t) { tool = t; all("[data-tool]").forEach(function (b) { b.setAttribute("aria-pressed", String(b.dataset.tool === t)); }); over.style.cursor = t === "stir" ? "grab" : t === "wind" ? "default" : "none"; }
  function undo() { if (past.length) { ink = past.pop(); push(); } }
  function clear() { remember(); ink = blank(); push(); }
  function toggle(on) { playing = on; $("[data-pause]").setAttribute("aria-pressed", String(!on)); $("[data-pause]").setAttribute("aria-label", on ? "Pause" : "Play"); listen(loud); wake(); }
  function setLook(l) { look = l; air.look = looks.indexOf(l); all("[data-look]").forEach(function (b) { b.setAttribute("aria-pressed", String(b.dataset.look === l)); }); if (!playing) once(); }
  function showWind() { var w = $("[data-wind]"); w.max = String(PLACES[air.world].most); w.value = String(air.wind); $("[data-wind-out]").textContent = (+air.wind).toFixed(1) + " m/s"; }

  all("[data-tool]").forEach(function (b) { b.addEventListener("click", function () { pick(b.dataset.tool); }); });
  all("[data-look]").forEach(function (b) { b.addEventListener("click", function () { setLook(b.dataset.look); }); });
  all("[data-go]").forEach(function (b) { b.addEventListener("click", function () { travel(function () { open(byId(b.dataset.go)); }); event("open_" + b.dataset.go); }); });
  all("[data-stamp]").forEach(function (b) { b.addEventListener("click", function () { remember(); ink = STAMPS[b.dataset.stamp](blank()); if (b.dataset.stamp === "mill" !== air.free) spinning(b.dataset.stamp === "mill"); push(); }); });
  var veil = $("[data-veil]");
  function travel(then) { // a slow blink from one place to the next
    veil.classList.add("down");
    setTimeout(function () { then(); if (!playing) once(); setTimeout(function () { veil.classList.remove("down"); }, 120); }, still ? 0 : 520);
  }
  function go(w) {
    stage.dataset.world = w;
    all("[data-world-to]").forEach(function (x) { x.setAttribute("aria-pressed", String(x.dataset.worldTo === w)); });
    air.set(w, PLACES[w].wind); air.restart(); floes = []; ice = blank(); push(); if (open_sky) climate(true); fresh(); settle(); showWind();
  }
  all("[data-world-to]").forEach(function (b) { b.addEventListener("click", function () { travel(function () { go(b.dataset.worldTo); }); event("place_" + b.dataset.worldTo); }); });
  $("[data-wind]").addEventListener("input", function () { air.set(air.world, +this.value); showWind(); fresh(); });
  function spinning(on) { air.free = on; air.angle = 0; air.omega = 0; $("[data-spin]").setAttribute("aria-pressed", String(on)); fresh(); }
  $("[data-spin]").addEventListener("click", function () { spinning(!air.free); });
  $("[data-weather]").addEventListener("click", function () { climate(!open_sky); born = 16000; if (!open_sky) { floes = []; ice = blank(); push(); } this.setAttribute("aria-pressed", String(open_sky)); if (open_sky) { pick("stir"); say(air.sky.hold); } fresh(); event("weather_" + air.world); });
  $("[data-undo]").addEventListener("click", undo);
  $("[data-clear]").addEventListener("click", clear);
  $("[data-pause]").addEventListener("click", function () { toggle(!playing); });
  all("[data-sound]").forEach(function (b) { b.addEventListener("click", function () { listen(!loud); }); });
  $("[data-next]").addEventListener("click", function () { var i = LEVELS.indexOf(level); closeWin(); travel(function () { open(LEVELS[i + 1] || FREE); }); });
  $("[data-stay]").addEventListener("click", closeWin);
  all("[data-begin]").forEach(function (b) { b.addEventListener("click", function () { listen(true); var to = b.dataset.begin; if (to === "trip" && sent) { started = true; stage.classList.add("on"); if (!playing) toggle(true); quieten(); } else if (to === "trip" && level.kind === "journey") { started = true; stage.classList.add("on"); if (!playing) toggle(true); melt = titled ? 1 : 0; flowers.forEach(function (f) { f.fed = 0; }); bloomed(); setTimeout(function () { if (level.kind === "journey" && !touched) say_(level.line); }, 2600); } else travel(function () { if (to === "free") drift(); else open(to === "trip" ? JOURNEY[0] : LEVELS[0]); }); event("begin_" + b.dataset.begin); }); });
  function drift() { FREE.world = air.world === "dawn" ? "forest" : air.world; FREE.wind = PLACES[air.world].wind; open(FREE); ink = STAMPS.post(blank()); push(); }
  $("[data-onward]").addEventListener("click", function () { var i = JOURNEY.indexOf(level); this.hidden = true; travel(function () { if (JOURNEY[i + 1]) { JOURNEY[i + 1].said = false; open(JOURNEY[i + 1]); } else drift(); }); });
  all("[data-trip]").forEach(function (b) { b.addEventListener("click", function () { travel(function () { open(JOURNEY.filter(function (j) { return j.world === b.dataset.trip; })[0]); }); }); });
  all("[data-mode]").forEach(function (b) { b.addEventListener("click", function () { travel(function () { if (b.dataset.mode === "free") drift(); else if (b.dataset.mode === "game") open(LEVELS[0]); else open(JOURNEY[0]); }); }); });
  function byId(id) { return LEVELS.concat(JOURNEY).filter(function (l) { return l.id === id; })[0] || FREE; }
  // The letters go the way sand does: from the windward side, a grain at a time.
  function dissolve() {
    var left_ = 0, base = blank();
    if (melt > 0) for (var k = 0; k < given.length; k++) if (given[k]) {
      var x = k % NX, y = (k - x) / NX, grain = Math.abs(Math.sin((x >> 1) * 12.9898 + (y >> 1) * 78.233) * 43758.5453) % 1;
      if (x / NX * 0.55 + grain * 0.45 > 1 - melt) { base[k] = given[k]; left_++; }
    }
    if (!left_) { melt = 0; titled = false; air.white = 0; stage.classList.remove("titled"); level.given(base); }
    given = base; push();
  }
  // Breath: blow on the microphone and it is a wide gust. The sound is measured here and goes nowhere.
  var mouth = null, breath = 0;
  function breathe(ms) {
    if (!mouth) return;
    mouth.a.getFloatTimeDomainData(mouth.d);
    for (var i = 0, s = 0; i < mouth.d.length; i++) s += mouth.d[i] * mouth.d[i];
    var v = Math.max(0, Math.min(1, (Math.sqrt(s / mouth.d.length) - 0.07) * 5)); // blowing roars in a microphone; music and talk do not reach this
    breath += (v - breath) * Math.min(1, ms / (v > breath ? 60 : 260));
    if (breath > 0.06) { var t = performance.now() / 1000, y = (hover ? hover[1] : (level.source ? level.source.y : HY)) + 34 * Math.sin(t * 2.1) + 16 * Math.sin(t * 5.3); mouth.x = mouth.x > 380 ? 70 : mouth.x + ms * 0.16; var k = 1000 / (60 * pace); air.stir(mouth.x, y, 0.3 * breath * k, 0.1 * breath * k * Math.cos(t * 2.1), 34); breeze = Math.min(1, breeze + 0.12 * breath); if (!touched) { touched = true; say_(""); } }
  }
  function mic() {
    var b = $("[data-mic]");
    if (mouth) { mouth.s.getTracks().forEach(function (t) { t.stop(); }); mouth = null; b.setAttribute("aria-pressed", "false"); return; }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) { say("This browser cannot listen to a microphone here."); return; }
    navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } }).then(function (st) {
      if (!ear) build();
      var a = ear.c.createAnalyser(); a.fftSize = 1024; ear.c.createMediaStreamSource(st).connect(a);
      mouth = { s: st, a: a, d: new Float32Array(1024), x: 90 }; b.setAttribute("aria-pressed", "true"); event("breath");
      say_("Now breathe out, softly, onto your " + (coarse ? "phone." : "computer."));
    }, function () { say("No microphone, no matter. Your hand is wind enough."); });
  }
  $("[data-mic]").addEventListener("click", mic);
  var ARROWS = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }, held = {}, ghost = { x: 200, y: 144, u: 0, v: 0, a: 0 };
  document.addEventListener("keyup", function (e) { delete held[e.key]; });
  window.addEventListener("blur", function () { held = {}; });
  function keys(ms) { // it gathers speed and glides, as a hand does
    var x = 0, y = 0, any = false;
    Object.keys(held).forEach(function (k) { if (!ARROWS[k]) return; x += ARROWS[k][0]; y += ARROWS[k][1]; any = true; });
    if (air.turned) { var q = x; x = y; y = -q; }
    ghost.u += (x * 0.2 - ghost.u) * 0.09 * beat; ghost.v += (y * 0.2 - ghost.v) * 0.09 * beat; ghost.a += ((any ? 1 : 0) - ghost.a) * 0.05 * beat;
    if (ghost.a < 0.02) return;
    ghost.x = Math.max(24, Math.min(NX - 40, ghost.x + ghost.u * ms)); ghost.y = Math.max(20, Math.min(NY - 20, ghost.y + ghost.v * ms));
    blow([ghost.x, ghost.y], ghost.u, ghost.v);
  }
  function wide() { // full screen, where the browser has it
    var d = document, on = d.fullscreenElement || d.webkitFullscreenElement;
    if (on) (d.exitFullscreen || d.webkitExitFullscreen).call(d); else { var f = stage.requestFullscreen || stage.webkitRequestFullscreen; if (f) Promise.resolve(f.call(stage)).catch(function () { /* refused */ }); }
  }
  all("[data-wide]").forEach(function (b) { if (!stage.requestFullscreen && !stage.webkitRequestFullscreen) b.hidden = true; b.addEventListener("click", wide); });
  document.addEventListener("keydown", function (e) {
    if (!started || !seen || e.altKey || e.target.closest("input,select,textarea,dialog")) return;
    var k = e.key.toLowerCase();
    if ((e.ctrlKey || e.metaKey) && k === "z") { e.preventDefault(); undo(); return; }
    if (e.ctrlKey || e.metaKey) return;
    if (k === " " && air.sky && (level.kind === "journey" || tool === "stir") && (e.target === document.body || e.target === stage)) { e.preventDefault(); held[" "] = true; return; }
    if (ARROWS[e.key] && (level.kind === "journey" || tool === "stir")) { e.preventDefault(); held[e.key] = true; return; }
    if (k === "f") { wide(); return; }
    if (k === "d") pick("draw"); else if (k === "e") pick("rub"); else if (k === "z") undo(); else if (k === "c") clear(); else if (k === "m") listen(!loud);
    else if (k === "v") setLook(looks[(looks.indexOf(look) + 1) % 3]);
    else if (k === " " && e.target === document.body) { e.preventDefault(); toggle(!playing); }
  });

  // ---------------------------------------------------------------- sharing: the drawing travels in the link itself
  function pack() {
    var out = [], run = 0, on = 0, put = function (n) { while (n > 127) { out.push(n & 127 | 128); n >>= 7; } out.push(n); };
    for (var k = 0; k < ink.length; k++) { var v = ink[k] > 127 ? 1 : 0; if (v === on) run++; else { put(run); run = 1; on = v; } }
    if (on) put(run);
    var s = ""; out.forEach(function (b) { s += String.fromCharCode(b); });
    return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }
  function unpack(text) { // a link is somebody else's data: anything odd gives an empty tunnel
    var m = blank();
    if (!/^[\w-]{0,12000}$/.test(text)) return m;
    try {
      var s = atob(text.replace(/-/g, "+").replace(/_/g, "/")), k = 0, on = 0, i = 0;
      while (i < s.length && k < m.length) {
        var n = 0, shift = 0, b;
        do { b = s.charCodeAt(i++); n += (b & 127) << shift; shift += 7; } while (b & 128 && i < s.length && shift < 28);
        if (n < 0) return blank();
        n = Math.min(n, m.length - k);
        if (on) m.fill(255, k, k + n);
        k += n; on = 1 - on;
      }
    } catch (e) { return blank(); }
    var soft = blank(); // smooth to look at, the same cells to the solver
    for (var j = 1; j < NY - 1; j++) for (var x = 1; x < NX - 1; x++) {
      var c = j * NX + x, t = (m[c] * 4 + 2 * (m[c - 1] + m[c + 1] + m[c - NX] + m[c + NX]) + m[c - NX - 1] + m[c - NX + 1] + m[c + NX - 1] + m[c + NX + 1]) / 16;
      soft[c] = m[c] ? Math.max(136, t) : Math.min(118, t);
    }
    return soft;
  }
  function link() { return location.origin + location.pathname + "#" + [level.id, air.world, air.wind, air.free ? 1 : 0, pack()].join("."); }
  function read() {
    var m = /^#(\w+)\.(forest|desert|ocean|arctic|mars|titan)\.([\d]{1,2}(?:\.\d{1,2})?)\.([01])\.([\w-]*)$/.exec(location.hash);
    if (!m) return false;
    var l = byId(m[1]);
    open(l, true);
    if (l === FREE) { air.set(m[2], Math.max(0.1, Math.min(PLACES[m[2]].most, +m[3]))); air.free = m[4] === "1"; stage.dataset.world = m[2]; showWind(); settle(); $("[data-spin]").setAttribute("aria-pressed", String(air.free)); all("[data-world-to]").forEach(function (b) { b.setAttribute("aria-pressed", String(b.dataset.worldTo === m[2])); }); }
    ink = unpack(m[5]); push();
    return true;
  }
  function brag() {
    if (level.kind === "journey") return "Petals on a wind solved live in the browser.";
    if (!level.goal) return "I drew this into a live wind tunnel.";
    return level.name + (result !== null ? ": " + nice(result) + (/^%/.test(level.unit) ? "" : " ") + level.unit : "");
  }
  function card(c, w, h) { // the picture with its caption, for a still and for each frame of a clip
    var g = c.getContext("2d"), k = Math.max(w / canvas.width, h / canvas.height), iw = canvas.width * k, ih = canvas.height * k;
    g.drawImage(canvas, (w - iw) / 2, (h - ih) / 2, iw, ih); g.drawImage(over, (w - iw) / 2, (h - ih) / 2, iw, ih);
    var s = g.createLinearGradient(0, h * 0.62, 0, h); s.addColorStop(0, "rgba(2,8,10,0)"); s.addColorStop(1, "rgba(2,8,10,.82)"); g.fillStyle = s; g.fillRect(0, h * 0.6, w, h * 0.4);
    var u = Math.min(w, h * 1.6) / 1280; g.fillStyle = "#fff"; g.textBaseline = "alphabetic";
    g.font = "600 " + 50 * u + 'px "Funnel Display", sans-serif'; g.fillText("Slipstream", 44 * u, h - 78 * u);
    g.font = "400 " + 25 * u + 'px "Funnel Sans", sans-serif'; g.fillStyle = "rgba(255,255,255,.86)"; g.fillText(brag(), 44 * u, h - 38 * u);
    g.textAlign = "right"; g.font = "500 " + 25 * u + 'px "Funnel Sans", sans-serif'; g.fillText("stokescfd.com/play", w - 44 * u, h - 38 * u); g.textAlign = "left";
  }
  function save(blob, name) { var a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = name; a.click(); setTimeout(function () { URL.revokeObjectURL(a.href); }, 4000); }
  function say(t) { var n = $("[data-note]"); n.textContent = t; n.classList.add("up"); clearTimeout(say.t); say.t = setTimeout(function () { n.classList.remove("up"); }, 2600); }
  var clip = null;
  $("[data-share]").addEventListener("click", function () { var m = $("[data-share-menu]"); m.hidden = !m.hidden; this.setAttribute("aria-expanded", String(!m.hidden)); });
  $("[data-copy-link]").addEventListener("click", function () {
    var url = link(); event("share_link");
    if (coarse && navigator.share) navigator.share({ title: "Slipstream", text: brag(), url: url }).catch(function () { /* closed */ });
    else if (navigator.clipboard) navigator.clipboard.writeText(url).then(function () { say("Link copied. Your drawing is inside it."); }, function () { window.prompt("Copy this link", url); });
    else window.prompt("Copy this link", url);
  });
  $("[data-save-picture]").addEventListener("click", function () {
    var c = document.createElement("canvas"), tall_ = canvas.height > canvas.width; c.width = tall_ ? 1080 : 1600; c.height = tall_ ? 1350 : 900;
    once(); card(c, c.width, c.height); c.toBlob(function (b) { if (b) save(b, "slipstream.png"); }); event("share_picture");
  });
  all("[data-save-clip]").forEach(function (b) { b.addEventListener("click", film); });
  function film() {
    var c = document.createElement("canvas");
    if (clip || !c.captureStream || !window.MediaRecorder) { say(clip ? "Already recording." : "This browser cannot record a clip."); return; }
    var tall_ = canvas.height > canvas.width; c.width = tall_ ? 810 : 1280; c.height = tall_ ? 1080 : 720; card(c, c.width, c.height);
    var type = ["video/mp4;codecs=avc1.42E01E", "video/webm;codecs=vp9", "video/webm"].filter(function (t) { return MediaRecorder.isTypeSupported(t); })[0];
    var stream = c.captureStream(30);
    if (ear && loud) { var d = ear.c.createMediaStreamDestination(); ear.tap.connect(d); d.stream.getAudioTracks().forEach(function (t) { stream.addTrack(t); }); }
    var rec = new MediaRecorder(stream, { mimeType: type, videoBitsPerSecond: 9e6 }), parts = [];
    rec.ondataavailable = function (e) { if (e.data.size) parts.push(e.data); };
    rec.onstop = function () { clip = null; stage.classList.remove("rec"); save(new Blob(parts, { type: type }), "slipstream." + (/mp4/.test(type) ? "mp4" : "webm")); say("Clip saved."); };
    if (!playing) toggle(true);
    clip = c; stage.classList.add("rec"); rec.start(); say("Recording eight seconds."); setTimeout(function () { rec.stop(); }, 8000); event("share_clip");
  }

  // ---------------------------------------------------------------- the loop
  var beat = 1, owed = 0, raf = 0, last = 0, pace = coarse ? 12 : 16, mean = 16, rate = 0;
  function once() { air.size(); air.frame(0, 0); draw(0); }
  function frame(t) {
    raf = 0;
    if (air.lost) { stage.classList.add("cannot"); return; }
    if (!playing || !seen || document.hidden) { last = 0; return; }
    var gap = last ? Math.min(t - last, 100) : 0;
    if (last) {
      mean += (gap - mean) * 0.07;
      // As many steps a frame as the machine keeps up with; then a coarser picture before a slower one.
      if (mean > 23 && pace > 6) { pace -= 1; mean = 18; } else if (mean < 18.2 && pace < 18) pace += 0.03 * mean / 16.7;
      else if (mean > 30 && pace <= 6 && (air.sharp || 2) > 1) { air.sharp = 1; mean = 20; }
      rate += (pace * 60 * Math.min(1, 50 / Math.max(gap, 16)) - rate) * 0.04;
    }
    last = t;
    if (dirty) { dirty = false; push(); }
    if (melt > 0 && air.taken % 3 < 2) { melt -= 0.012 * beat; dissolve(); }
    keys(gap || 16); breathe(gap || 16); weather(gap || 16, t / 1000);
    var look_ = hover || (blown && t - blown.t < 4000 ? blown.p : null); air.eye += ((look_ ? (look_[0] - NX / 2) / NX : 0) - air.eye) * 0.02 * beat;
    beat = Math.max(0.3, Math.min(3, (gap || 16.7) / 16.7)); air.beat = beat;
    owed = Math.min(owed + pace * beat, 40); var n = Math.floor(owed); owed -= n;
    air.frame(n, t / 1000);
    if (level.camp && air.taken - changed > 3500) air.probe(level.camp.x, level.camp.y, level.camp.w, level.camp.h, function (v) { calm.push(v); if (calm.length > 260) calm.shift(); });
    breeze *= Math.pow(0.94, beat);
    draw(t / 1000);
    if (clip) card(clip, clip.width, clip.height);
    if (started && t - tick > 160) { tick = t; if (level.kind !== "journey") show(); sing(); }
    if (!started) { // before anyone touches it, a wind of its own wanders through the petals
      var a = t / 1000 * 0.55, gx = 250 + 135 * Math.sin(a), gy = 144 + 88 * Math.sin(2 * a + 0.6);
      air.stir(gx, gy, 0.09 * Math.cos(a), 0.12 * Math.cos(2 * a + 0.6));
    }
    wake();
  }
  function wake() { if (!raf && playing && seen && !document.hidden) raf = requestAnimationFrame(frame); }
  document.addEventListener("visibilitychange", function () { wake(); level_(!document.hidden && loud && playing); });
  new IntersectionObserver(function (e) { seen = e[0].isIntersecting; wake(); level_(seen && loud && playing); }, { threshold: 0.15 }).observe(stage);
  // Sit back and the controls go away; move and they are there again.
  var idle = 0;
  function stay() { stage.classList.remove("idle"); clearTimeout(idle); idle = setTimeout(function () { if (started && playing && !hand && $("[data-win]").hidden && !stage.querySelector(".hud :focus-visible")) { stage.classList.add("idle"); hover = null; } }, 6500); }
  ["pointermove", "pointerdown", "keydown", "focusin"].forEach(function (n) { stage.addEventListener(n, stay); }); document.addEventListener("keydown", stay); stay();
  window.addEventListener("resize", function () { if (!playing) once(); });
  // For the checks: what the game has measured, without drawing on it.
  window.slipstream = { state: function () { return { level: level.id, score: result, taken: air.taken, awake: air.awake, fed: flowers.map(function (f) { return Math.round(f.fed * 100); }), used: used, omega: air.omega, turns: air.angle / 6.2832, hum: hum(), span: span(3000), pace: pace, precise: air.precise }; }, open: function (id) { open(byId(id)); }, set: function (f) { ink = blank(); f(ink, { line: line, disc: disc, curve: curve, HX: HX, HY: HY }); push(); }, steps: function (n) { pace = n; }, blow: blow, air: air, buds: function () { return flowers.map(function (f) { return [f.x, f.y]; }); }, weather: function (o) { if (o.born !== undefined) born = o.born; if (o.used) used_ = o.used; if (o.hold) { hand = { p: o.hold, from: o.hold, since: 0, on: true, t: 0 }; } else if (o.hold === null) hand = null; if (o.wonder) marvel_ = true; return { storm: storm, pour: air.pour.k, used: used_, ice: floes.length, seen: saved.seen, wonder: air.wonder, line: $("[data-line]").textContent }; }, ripe: function (i) { flowers[i].fed = Math.max(flowers[i].fed, 0.97); }, bloom: function (n, fed) { flowers.slice(0, n).forEach(function (f) { f.fed = fed || 1; f.sung = !fed; f.open = fed ? 0 : 1; }); if (!fed) woke = n / flowers.length; } };

  stars();
  if (read()) { sent = true; $("[data-sent]").textContent = "Someone drew this for you."; $("[data-begin=trip]").textContent = "Look closer"; }
  else {
    open(JOURNEY.filter(function (j) { return !j.home && !(saved.trip || {})[j.world]; })[0] || JOURNEY[0], true);
    var lay = function () { if (started) return; air.size(); titled = true; air.white = 1; given = letters(); push(); stage.classList.add("titled"); };
    // Before Begin the place is as it was: awake. Begin is when it falls asleep.
    flowers.forEach(function (f) { f.fed = 1; f.open = 1; f.ring = 2.6; }); bloomed(); air.gather();
    var word = getComputedStyle($("[data-title-word]"));
    Promise.race([document.fonts.load(word.fontWeight + " 60px " + word.fontFamily, "Slipstream"), new Promise(function (r_) { setTimeout(r_, 2500); })]).then(lay, lay);
    window.addEventListener("resize", function () { if (titled) { clearTimeout(lay.t); lay.t = setTimeout(lay, 250); } });
  }
  stage.classList.add("ready");
  if (!still) { playing = true; wake(); } else { air.size(); for (var i = 0; i < 40; i++) air.frame(20, 1); draw(1); }
})();
