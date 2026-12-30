// The y+ guide: the live drawing, the measured chart and the first layer calculator. Numbers in D come from OpenFOAM runs.
(function () {
  "use strict";
  var D = {"profile": [[0.937, 0.937], [2.921, 2.918], [5.139, 5.08], [7.621, 7.167], [10.396, 8.868], [13.499, 10.193], [16.97, 11.252], [20.852, 12.123], [25.193, 12.863], [30.047, 13.511], [35.476, 14.095], [41.548, 14.629], [48.338, 15.124], [55.932, 15.59], [64.424, 16.033], [73.922, 16.456], [84.543, 16.865], [96.422, 17.263], [109.706, 17.652], [124.562, 18.035], [141.176, 18.415], [159.757, 18.793], [180.536, 19.171], [203.775, 19.553], [229.764, 19.94], [258.828, 20.336], [291.332, 20.747], [327.683, 21.178], [368.335, 21.636], [413.799, 22.128], [464.643, 22.661], [521.504, 23.238], [585.094, 23.843], [656.21, 24.431], [735.742, 24.952], [824.686, 25.307], [924.155, 25.423], [1035.397, 25.439], [1159.804, 25.439], [1298.933, 25.439], [1454.527, 25.439], [1628.535, 25.439], [1823.136, 25.438], [2040.767, 25.438], [2284.153, 25.438], [2556.343, 25.437], [2860.744, 25.437], [3201.17, 25.436], [3581.883, 25.435], [4007.651, 25.434], [4483.807, 25.432], [5016.313, 25.431], [5611.838, 25.429], [6277.839, 25.427], [7022.658, 25.424], [7855.623, 25.421], [8787.163, 25.417], [9828.946, 25.413], [10994.018, 25.408], [12296.97, 25.403]], "sweep": [[[0.5, 0.474, 0.00317, 1], [1.0, 0.937, 0.0031, 1], [2.0, 1.854, 0.00304, 1], [5.0, 4.806, 0.00326, 0], [10.0, 9.871, 0.00344, 0], [20.0, 16.802, 0.00249, 1], [40.0, 26.4, 0.00154, 1], [100.0, 45.941, 0.00075, 1]], [[1.0, 0.937, 0.0031, 1], [2.0, 1.854, 0.00304, 1], [5.0, 4.806, 0.00327, 0], [10.0, 9.7, 0.00333, 0], [20.0, 18.92, 0.00316, 1], [30.0, 28.553, 0.0032, 1], [50.0, 47.966, 0.00325, 1], [100.0, 95.552, 0.00323, 1], [200.0, 175.697, 0.00273, 1], [400.0, 384.438, 0.00326, 1]]], "edge": 825};
  var INK = "#10211e", SOFT = "#48605a", HAIR = "#d5dfda", RED = "#e2355b", DEEP = "#b81f45", GREEN = "#008a70";
  var esc = function (s) { return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;"); };
  var text = function (x, y, s, o) { o = o || {}; return '<text x="' + x.toFixed(1) + '" y="' + y.toFixed(1) + '" fill="' + (o.fill || SOFT) + '" font-size="' + (o.size || 15) + '" text-anchor="' + (o.at || "start") + '"' + (o.bold ? ' font-weight="600"' : "") + ">" + esc(s) + "</text>"; };
  var line = function (a, b, c, d, col, w, dash) { return '<line x1="' + a.toFixed(1) + '" y1="' + b.toFixed(1) + '" x2="' + c.toFixed(1) + '" y2="' + d.toFixed(1) + '" stroke="' + col + '" stroke-width="' + (w || 1) + '"' + (dash ? ' stroke-dasharray="' + dash + '"' : "") + "/>"; };
  var svg = function (w, h, s) { return '<svg viewBox="0 0 ' + w + " " + h + '" width="' + w + '" height="' + h + '" aria-hidden="true">' + s + "</svg>"; };
  var short = function (v, n) { return (+v.toPrecision(n || 3)).toLocaleString("en-AU", { maximumSignificantDigits: n || 3 }); };
  var redraw = [];

  // Speed at a height, both in wall units: the solved profile, and u+ = y+ below its first cell.
  var speed = function (y) {
    var p = D.profile, i = 1;
    if (y <= p[0][0]) return y;
    while (i < p.length - 1 && p[i][0] < y) i++;
    var a = p[i - 1], b = p[i], t = b[0] < 14 ? (y - a[0]) / (b[0] - a[0]) : Math.min(1, Math.log(y / a[0]) / Math.log(b[0] / a[0]));
    return a[1] + t * (b[1] - a[1]);
  };

  var live = document.querySelector("[data-yp-live]");
  if (live) {
    var box = live.querySelector("[data-yp-draw]"), range = live.querySelector("[data-yp-range]"), out = live.querySelector("[data-yp-out]"), says = live.querySelector("[data-yp-says]");
    var TOP = 1500, LOW = 0.25, EDGE = D.edge;
    var draw = function () {
      var yp = Math.pow(10, +range.value / 1000), W = Math.max(300, box.clientWidth - 2 * parseFloat(getComputedStyle(box).paddingLeft)), small = W < 640, H = small ? 440 : 500, base = H - 26;
      var left = small ? 82 : 190, right = W - (small ? 14 : 40), s = "";
      var Y = function (y) { return y <= LOW ? base : base - (base - 8) * Math.log(y / LOW) / Math.log(TOP / LOW); }, X = function (u) { return left + (right - left) * u / 27; };
      [[0, 5, "#dcebe3", "Slow layer", "y⁺ below 5"], [5, 30, "#ffdcd2", "In between", "5 to 30"], [30, 300, "#eef5f1", "Log layer", "30 to 300"], [300, TOP, "#fff", "Outer flow", "above 300"]].forEach(function (z) {
        var a = Y(z[1]), b = Y(z[0]);
        s += '<rect x="0" y="' + a.toFixed(1) + '" width="' + W + '" height="' + (b - a).toFixed(1) + '" fill="' + z[2] + '"/>';
        s += small ? text(6, a + 18, z[3], { fill: INK, size: 14, bold: 1 }) + text(6, a + 34, z[4].replace("y⁺ ", ""), { size: 13 }) : text(16, a + 25, z[3], { fill: INK, size: 18, bold: 1 }) + text(16, a + 45, z[4]);
      });
      var pts = []; for (var q = LOW; q < TOP; q *= 1.06) pts.push(X(speed(q)).toFixed(1) + "," + Y(q).toFixed(1));
      s += '<polyline points="' + pts.join(" ") + '" fill="none" stroke="#8fa39c" stroke-width="2.5"/>';
      var h = 2 * yp, low = 0, n = 0, dots = "";
      while (low < TOP && n < 80) {
        var c = low + h / 2, first = n === 0, y1 = Y(Math.min(TOP, low + h)), y0 = Y(low);
        s += '<rect x="' + left + '" y="' + y1.toFixed(1) + '" width="' + (right - left).toFixed(1) + '" height="' + (y0 - y1).toFixed(1) + '" fill="' + (first ? "rgba(226,53,91,.16)" : "none") + '" stroke="' + (first ? DEEP : "rgba(16,33,30,.3)") + '" stroke-width="' + (first ? 2 : 1) + '"/>';
        if (c < TOP) {
          var x = X(speed(c)), y = Y(c), col = first ? RED : GREEN;
          dots += line(left, y, Math.max(left, x - 7), y, col, 2.5) + '<circle cx="' + x.toFixed(1) + '" cy="' + y.toFixed(1) + '" r="' + (first ? 7 : 4.5) + '" fill="' + col + '" stroke="#fff" stroke-width="2"/>';
        }
        low += h; h *= 1.2; n++;
      }
      s += dots + '<rect x="0" y="' + base + '" width="' + W + '" height="26" fill="' + INK + '"/>' + text(small ? 10 : 16, base + 18, "Wall: speed is zero", { fill: "#fff", size: 14 }) + text(W - 10, base + 18, "Speed →", { fill: "#fff", size: 14, at: "end" });
      box.innerHTML = svg(W, H, s);
      var inside = Math.max(1, Math.ceil(Math.log(1 + EDGE * 0.2 / (2 * yp)) / Math.log(1.2)));
      out.textContent = yp < 10 ? yp.toFixed(1).replace(/\.0$/, "") : Math.round(yp);
      range.setAttribute("aria-valuetext", "y plus " + out.textContent);
      var cells = inside + (inside === 1 ? " cell covers" : " cells cover") + " the whole boundary layer.";
      var t = yp <= 1.5 ? ["Resolved", "The dots trace the curve down to the wall. " + cells]
        : yp <= 5 ? ["Nearly there", "Still in the slow layer, but with little to spare. " + cells]
        : yp < 30 ? ["The place to avoid", "Too high to follow the curve down, too low for the wall function’s formula. " + cells]
        : yp <= 100 ? ["Wall function", "The first dot is past the bend. A formula has to supply everything below it. " + cells]
        : ["Running out of cells", "The formula may still hold, but " + cells.replace(" the whole", " your whole")];
      says.firstElementChild.textContent = t[0]; says.lastElementChild.textContent = t[1];
    };
    range.addEventListener("input", draw);
    live.querySelectorAll("[data-yp-go]").forEach(function (b) { b.addEventListener("click", function () { range.value = Math.round(1000 * Math.log(+b.dataset.ypGo) / Math.LN10); draw(); }); });
    redraw.push(draw);
  }

  var chart = document.querySelector("[data-yp-chart]");
  if (chart) {
    var ref = D.sweep[0].filter(function (p) { return p[0] === 1; })[0][2], names = ["No wall function", "Wall function"];
    var rows = "";
    D.sweep.forEach(function (set, k) { set.forEach(function (p) { rows += "<tr><th>" + names[k] + '</th><td class="n">' + p[0] + '</td><td class="n">' + short(p[1]) + '</td><td class="n">' + p[2].toFixed(5) + '</td><td class="n">' + (p[2] >= ref ? "+" : "−") + Math.abs(100 * (p[2] / ref - 1)).toFixed(0) + " %</td><td>" + (p[3] ? "Yes" : "No") + "</td></tr>"; }); });
    document.querySelector("[data-yp-table] tbody").innerHTML = rows;
    var plot = function () {
      var W = Math.max(300, chart.clientWidth), small = W < 640, H = small ? 340 : 440, L = 48, R = W - 16, T = 34, B = H - 52, s = "", hits = [];
      var X = function (v) { return L + (R - L) * Math.log(v / 0.4) / Math.log(500 / 0.4); }, Y = function (v) { return B - (B - T) * v / 0.004; };
      s += '<rect x="' + X(5) + '" y="' + T + '" width="' + (X(30) - X(5)) + '" height="' + (B - T) + '" fill="#ffdcd2" opacity=".6"/>' + text((X(5) + X(30)) / 2, T + 18, small ? "avoid" : "the place to avoid", { at: "middle", size: 14 });
      [0, 0.001, 0.002, 0.003, 0.004].forEach(function (v) { s += line(L, Y(v), R, Y(v), HAIR) + text(L - 8, Y(v) + 5, v ? v.toFixed(3).slice(1) : "0", { at: "end", size: 13 }); });
      (small ? [1, 5, 30, 100, 400] : [0.5, 1, 2, 5, 10, 20, 50, 100, 200, 400]).forEach(function (v) { s += line(X(v), B, X(v), B + 6, SOFT) + text(X(v), B + 22, v, { at: "middle", size: 13 }); });
      s += text((L + R) / 2, H - 8, "y⁺ the first cell was aimed at", { at: "middle", size: 14 }) + text(4, 18, "Wall friction, Cf", { size: 14 });
      s += line(L, Y(ref), R, Y(ref), INK, 1, "3 5");
      D.sweep.forEach(function (set, k) {
        var col = k ? GREEN : RED, ok = set.filter(function (p) { return p[3]; });
        s += '<polyline points="' + ok.map(function (p) { return X(p[0]).toFixed(1) + "," + Y(p[2]).toFixed(1); }).join(" ") + '" fill="none" stroke="' + col + '" stroke-width="2.5" stroke-linejoin="round"/>';
        set.forEach(function (p) {
          var x = X(p[0]), y = Y(p[2]), f = p[3] ? col : "#fff", st = p[3] ? "#fff" : col;
          s += k ? '<rect x="' + (x - 6).toFixed(1) + '" y="' + (y - 6).toFixed(1) + '" width="12" height="12" rx="2" fill="' + f + '" stroke="' + st + '" stroke-width="2"/>' : '<circle cx="' + x.toFixed(1) + '" cy="' + y.toFixed(1) + '" r="6.5" fill="' + f + '" stroke="' + st + '" stroke-width="2"/>';
          hits.push([x, y, k, p]);
        });
      });
      s += text(X(100) - (small ? 8 : 14), Y(0.00075) + 4, names[0], { at: "end", fill: INK, bold: 1, size: small ? 14 : 16 }) + text(R, Y(0.0036), names[1], { at: "end", fill: INK, bold: 1, size: small ? 14 : 16 });
      chart.innerHTML = svg(W, H, s) + '<div class="yp-tip" hidden></div>';
      var tip = chart.lastChild;
      chart.onpointermove = function (e) {
        var r = chart.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top, best = null, d = 34;
        hits.forEach(function (q) { var g = Math.hypot(q[0] - mx, q[1] - my); if (g < d) { d = g; best = q; } });
        tip.hidden = !best; if (!best) return;
        tip.textContent = names[best[2]] + ", aimed at " + best[3][0] + ": got y⁺ " + short(best[3][1]) + ", Cf " + best[3][2].toFixed(5) + (best[3][3] ? "" : ". Did not settle.");
        tip.style.top = (best[1] + 14) + "px"; tip.style.left = Math.max(0, Math.min(W - 232, best[0] - 90)) + "px";
      };
      chart.onpointerleave = function () { tip.hidden = true; };
    };
    redraw.push(plot);
  }

  // First cell height for a wanted y+. Cf from a smooth pipe or a turbulent flat plate; OpenFOAM's y+ is to the cell's centre, so h = 2y.
  function layer(shape, U, L, nu, target, ratio) {
    var re = U * L / nu, cf = shape === "pipe" ? Math.pow(0.79 * Math.log(re) - 1.64, -2) / 4 : 0.0592 * Math.pow(re, -0.2);
    var ut = U * Math.sqrt(cf / 2), h = 2 * target * nu / ut, cover = shape === "pipe" ? L / 10 : 0.37 * L * Math.pow(re, -0.2);
    var n = ratio > 1.0001 ? Math.log(1 + cover * (ratio - 1) / h) / Math.log(ratio) : cover / h;
    return { re: re, ut: ut, h: h, unit: nu / ut, cover: cover, n: Math.max(1, Math.ceil(n - 1e-9)) };
  }
  var form = document.querySelector("[data-yplus]");
  if (form) {
    var get = function (s) { return form.querySelector(s); };
    var len = function (m) { var mm = m * 1000; return mm >= 0.001 ? short(mm) + " mm" : short(mm * 1000) + " µm"; };
    var work = function () {
      var e = form.elements, shape = e.shape.value, own = e.fluid.value === "own", H = get("[data-yp-h]"), M = get("[data-yp-more]"), S = get("[data-yp-stack]"), C = get("[data-yp-cmd]");
      get("[data-own]").hidden = !own; get("[data-size]").textContent = shape === "pipe" ? "Diameter, mm" : "Length along the flow, mm";
      var U = +e.speed.value, L = +e.size.value / 1000, nu = own ? +e.nu.value : +e.fluid.value, yp = +e.target.value, g = +e.ratio.value;
      var bad = !(U > 0 && L > 0 && nu > 0 && yp > 0) ? "Every box needs a number above zero." : !(g >= 1 && g <= 2) ? "Growth should be between 1 and 2. About 1.2 is usual." : "";
      var r = bad ? null : layer(shape, U, L, nu, yp, g);
      if (!bad && shape === "pipe" && r.re < 4000) bad = "Re " + short(r.re) + ": this pipe is probably laminar, or on the edge of it, so y⁺ is not the guide here. Use even cells across the bore.";
      if (bad) { H.textContent = "–"; M.textContent = bad; S.innerHTML = ""; C.textContent = ""; C.parentNode.hidden = true; return; }
      var n = r.n, total = g > 1.0001 ? r.h * (Math.pow(g, n) - 1) / (g - 1) : r.h * n;
      H.textContent = len(r.h);
      var note = shape === "plate" && r.re < 5e5 ? " Below about 500,000 much of a smooth plate can be laminar, so treat this as a rough start." : (r.re > (shape === "pipe" ? 5e6 : 1e7)) ? " That is above the range the formula was made for." : "";
      if (yp > 5 && yp < 30) note += " Between 5 and 30 suits neither way of treating the wall.";
      M.textContent = "First cell height, wall to top. " + n + (n === 1 ? " layer covers " : " layers cover ") + (shape === "pipe" ? "the wall region (a tenth of the diameter), " : "the boundary layer, ") + len(r.cover) + ". Re " + short(r.re) + "." + note;
      C.parentNode.hidden = n > 60;
      C.innerHTML = ("stokesmesh fill . --surface surface.stl --with poly-hexcore --walls wall --layers " + n + " --first " + (+r.h.toPrecision(3)).toExponential().replace("e+0", "") + " --ratio " + g).split(/ (?=--)/).map(function (w) { return "<span>" + esc(w) + "</span>"; }).join(" ");
      var W = Math.max(260, S.clientWidth), px = (W - 40) / total, x = 20, h = r.h, s = '<rect x="0" y="26" width="20" height="74" fill="' + INK + '"/>';
      for (var i = 0; i < Math.min(n, 400); i++) { s += '<rect x="' + x.toFixed(2) + '" y="26" width="' + (h * px).toFixed(2) + '" height="74" fill="' + (i ? "#dcebe3" : RED) + '" stroke="' + (h * px > 3 ? INK : "none") + '" stroke-width=".8"/>'; x += h * px; h *= g; }
      var hair = 7e-5 * px;
      s += text(0, 17, "Wall", { size: 13 }) + text(W - 8, 17, "Your layers, to scale: " + len(total), { size: 13, at: "end" });
      s += hair > W - 40 ? text(20, 124, "All of it is thinner than a hair (0.07 mm).", { size: 13 }) : '<rect x="20" y="110" width="' + Math.max(1, hair).toFixed(1) + '" height="8" rx="' + Math.min(4, hair / 2).toFixed(1) + '" fill="' + SOFT + '"/>' + text(Math.min(20 + hair + 8, W - 150), 119, hair > W - 190 ? "" : "a human hair, 0.07 mm", { size: 13 });
      S.innerHTML = svg(W, 134, s);
    };
    form.addEventListener("input", work);
    form.addEventListener("submit", function (e) { e.preventDefault(); });
    redraw.push(work);
  }
  window.stokesYplus = layer; // for the check against yplus.json
  var all = function () { redraw.forEach(function (f) { f(); }); }, wait; all();
  var was = window.innerWidth; window.addEventListener("resize", function () { if (window.innerWidth === was) return; was = window.innerWidth; clearTimeout(wait); wait = setTimeout(all, 80); });
})();
