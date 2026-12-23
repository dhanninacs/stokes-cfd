// The live cylinder in the Reynolds number guide: a two-dimensional lattice Boltzmann solver (D2Q9,
// two relaxation times, half-way bounce-back) in WebGL 2. The lattice is the same on every screen, so
// the readings checked for the guide are the readings a visitor gets; a narrow screen shows a crop.
// No turbulence model: the slider stops where the real flow turns three-dimensional.
// Readings: the eddy's length is where the centreline speed behind the cylinder changes sign; the
// Strouhal number is from the period of the cross-flow three diameters behind it.
(function () {
  "use strict";
  var box = document.querySelector("[data-wake]");
  if (!box) return;
  var canvas = box.querySelector("canvas"), slider = box.querySelector("[data-re]"), toggle = box.querySelector("[data-play]");
  var out = box.querySelector("[data-re-out]"), reads = box.querySelector("[data-reading]"), says = box.querySelector("[data-says]");
  var still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var gl = canvas.getContext("webgl2", { alpha: false, antialias: false, powerPreference: "low-power" });
  if (!gl || !gl.getExtension("EXT_color_buffer_float")) { box.classList.add("no-flow"); return; }

  var NX = 640, NY = 264, D = 24, CX = 150.5, CY = 132.5, U = 0.08, DYE = 2;
  var HEAD = "#version 300 es\nprecision highp float;precision highp sampler2D;\n" +
    "const float CX=" + CX + ",CY=" + CY + ",RAD=" + D / 2 + ".;const ivec2 N=ivec2(" + NX + "," + NY + ");\n";
  var VS = "#version 300 es\nin vec2 p;void main(){gl_Position=vec4(p,0.,1.);}";
  var STEP = HEAD +
    "uniform sampler2D A,B,C;uniform float U,tau,kick;uniform int init;\n" +
    "layout(location=0) out vec4 a;layout(location=1) out vec4 b;layout(location=2) out vec4 c;\n" +
    "const ivec2 E[9]=ivec2[9](ivec2(0,0),ivec2(1,0),ivec2(0,1),ivec2(-1,0),ivec2(0,-1),ivec2(1,1),ivec2(-1,1),ivec2(-1,-1),ivec2(1,-1));\n" +
    "const int O[9]=int[9](0,3,4,1,2,7,8,5,6);\n" +
    "const float W[9]=float[9](4./9.,1./9.,1./9.,1./9.,1./9.,1./36.,1./36.,1./36.,1./36.);\n" +
    "float at(ivec2 q,int i){return i<4?texelFetch(A,q,0)[i]:i<8?texelFetch(B,q,0)[i-4]:texelFetch(C,q,0).x;}\n" +
    "bool wall(ivec2 q){return distance(vec2(q)+.5,vec2(CX,CY))<RAD;}\n" +
    "float eq(int i,float r,vec2 u){float e=dot(vec2(E[i]),u);return W[i]*(r+3.*e+4.5*e*e-1.5*dot(u,u));}\n" +
    "void put(float f[9],float r,vec2 u){a=vec4(f[0],f[1],f[2],f[3]);b=vec4(f[4],f[5],f[6],f[7]);c=vec4(f[8],r,u);}\n" +
    "void main(){ivec2 x=ivec2(gl_FragCoord.xy);float f[9],h[9];\n" +
    " if(wall(x)){a=vec4(0);b=vec4(0);c=vec4(0);return;}\n" +
    " vec2 free=vec2(U,0.);\n" +
    " if(init==1||x.x==0){for(int i=0;i<9;i++)f[i]=eq(i,0.,free);put(f,0.,free);return;}\n" +
    " if(x.x==N.x-1){vec4 s=texelFetch(C,x-ivec2(1,0),0);for(int i=0;i<9;i++)f[i]=eq(i,0.,s.zw);put(f,0.,s.zw);return;}\n" +
    " float r=0.;vec2 u=vec2(0);\n" +
    // Slip on the two long sides: a population leaving through one comes back mirrored.
    " for(int i=0;i<9;i++){ivec2 q=x-E[i];int k=i;if(q.y<0||q.y>=N.y){q.y=x.y;k=i==2?4:i==4?2:i==5?8:i==8?5:i==6?7:6;}\n" +
    "  f[i]=wall(q)?at(x,O[i]):at(q,k);r+=f[i];u+=f[i]*vec2(E[i]);}\n" +
    " vec2 d=gl_FragCoord.xy-vec2(CX+1.6*RAD,CY);u.y+=kick*exp(-dot(d,d)/(RAD*RAD));\n" +
    " for(int i=0;i<9;i++)h[i]=eq(i,r,u);\n" +
    // The last cells are thicker, so eddies leave without a reflection.
    " float t=x.x>N.x-40?max(tau,mix(tau,1.,float(x.x-N.x+40)/40.)):tau;\n" +
    " float tm=.5+.1875/(t-.5);float g[9];\n" +
    " for(int i=0;i<9;i++){int o=O[i];g[i]=f[i]-.5*((f[i]+f[o])-(h[i]+h[o]))/t-.5*((f[i]-f[o])-(h[i]-h[o]))/tm;}\n" +
    " put(g,r,u);}";
  // Dye bled from the cylinder's skin, one colour a side, carried by the flow. It moves the picture only.
  var CARRY = HEAD +
    "uniform sampler2D C,T;uniform float dt;out vec4 o;\n" +
    "vec2 at(ivec2 q){return texelFetch(C,clamp(q,ivec2(0),N-1),0).zw;}\n" +
    "vec2 vel(vec2 p){p-=.5;ivec2 q=ivec2(floor(p));vec2 t=fract(p);return mix(mix(at(q),at(q+ivec2(1,0)),t.x),mix(at(q+ivec2(0,1)),at(q+1),t.x),t.y);}\n" +
    "void main(){vec2 p=gl_FragCoord.xy/" + DYE + ".;vec2 m=p-.5*dt*vel(p);vec2 q=p-dt*vel(m);\n" +
    " vec2 k=vec2(CX,CY),e=q-k;float l=length(e);if(l<RAD)q=k+e/max(l,.01)*RAD;\n" +
    " vec2 s=q.x<0.?vec2(0):texture(T,q/vec2(N)).rg*.99985;vec2 w=p-k;float skin=1.-smoothstep(RAD+.4,RAD+1.5,length(w));\n" +
    " vec2 ink=w.y>0.?vec2(1,0):vec2(0,1);s=mix(s,ink,skin*smoothstep(-.9,.1,w.x/RAD)*min(1.,dt*.5));o=vec4(s,0,1);}";
  var DRAW = HEAD +
    "uniform sampler2D C,T;uniform vec2 S,from,size;uniform int spin;uniform float k;out vec4 o;\n" +
    "vec2 u(ivec2 q){return texelFetch(C,clamp(q,ivec2(0),N-1),0).zw;}\n" +
    "float w(ivec2 q){return (u(q+ivec2(1,0)).y-u(q-ivec2(1,0)).y-u(q+ivec2(0,1)).x+u(q-ivec2(0,1)).x)*.5;}\n" +
    "float sm(vec2 p){p-=.5;ivec2 c=ivec2(floor(p+.5));vec2 t=fract(p+.5),a=.5*(1.-t)*(1.-t),d=.5*t*t,b=1.-a-d;float s=0.;\n" +
    " vec3 X=vec3(a.x,b.x,d.x),Y=vec3(a.y,b.y,d.y);for(int j=0;j<3;j++)for(int i=0;i<3;i++)s+=X[i]*Y[j]*w(c+ivec2(i-1,j-1));return s;}\n" +
    "vec3 ramp(vec3 a,vec3 b,vec3 c,float t){return t<.4?mix(vec3(1),a,t/.4):t<.75?mix(a,b,(t-.4)/.35):mix(b,c,(t-.75)/.25);}\n" +
    "vec3 red(float t){return ramp(vec3(.984,.808,.796),vec3(.886,.208,.357),vec3(.62,.07,.25),t);}\n" +
    "vec3 green(float t){return ramp(vec3(.733,.878,.827),vec3(.055,.486,.416),vec3(.03,.33,.28),t);}\n" +
    "void main(){vec2 p=from+gl_FragCoord.xy/S*size;vec3 c;\n" +
    " if(spin==1){float v=sm(p)*k;float t=.95*(1.-exp(-abs(v)));c=v>0.?green(t):red(t);}\n" +
    " else{vec2 s=clamp(texture(T,p/vec2(N)).rg,0.,1.);c=red(pow(s.r,.75))*green(pow(s.g,.75));}\n" +
    " float px=size.x/S.x;c=mix(vec3(.063,.129,.118),c,smoothstep(-px,px,distance(p,vec2(CX,CY))-RAD));o=vec4(c,1.);}";

  function program(fs) {
    var p = gl.createProgram(), u = {};
    [[gl.VERTEX_SHADER, VS], [gl.FRAGMENT_SHADER, fs]].forEach(function (x) {
      var s = gl.createShader(x[0]);
      gl.shaderSource(s, x[1]); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
      gl.attachShader(p, s);
    });
    gl.bindAttribLocation(p, 0, "p"); gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
    for (var i = 0; i < gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS); i++) {
      var n = gl.getActiveUniform(p, i).name; u[n] = gl.getUniformLocation(p, n);
    }
    return { p: p, u: u };
  }
  function side(w, h, inner, count, filter) {
    var fb = gl.createFramebuffer(), t = [], at = [];
    gl.bindFramebuffer(gl.FRAMEBUFFER, fb);
    for (var i = 0; i < count; i++) {
      t[i] = gl.createTexture(); at[i] = gl.COLOR_ATTACHMENT0 + i;
      gl.bindTexture(gl.TEXTURE_2D, t[i]);
      gl.texStorage2D(gl.TEXTURE_2D, 1, inner, w, h);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, filter); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, filter);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      gl.framebufferTexture2D(gl.FRAMEBUFFER, at[i], gl.TEXTURE_2D, t[i], 0);
    }
    gl.drawBuffers(at);
    if (gl.checkFramebufferStatus(gl.FRAMEBUFFER) !== gl.FRAMEBUFFER_COMPLETE) throw new Error("framebuffer");
    return { fb: fb, t: t };
  }
  function bind(unit, tex) { gl.activeTexture(gl.TEXTURE0 + unit); gl.bindTexture(gl.TEXTURE_2D, tex); }

  var step, carry, paint, flow, dye, f = 0, d = 0;
  try {
    step = program(STEP); carry = program(CARRY); paint = program(DRAW);
    flow = [0, 1].map(function () { return side(NX, NY, gl.RGBA32F, 3, gl.NEAREST); });
    dye = [0, 1].map(function () { return side(NX * DYE, NY * DYE, gl.RGBA16F, 1, gl.LINEAR); });
  } catch (e) { box.classList.add("no-flow"); return; }
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);

  var re = 100, taken = 0, since = 0, spin = false;
  function run(n, init) {
    var u = step.u, k;
    gl.useProgram(step.p); gl.viewport(0, 0, NX, NY);
    gl.uniform1i(u.A, 0); gl.uniform1i(u.B, 1); gl.uniform1i(u.C, 2);
    gl.uniform1f(u.U, U); gl.uniform1f(u.tau, 0.5 + 3 * U * D / re); gl.uniform1i(u.init, init ? 1 : 0);
    // A nudge to one side at the start of each run: a real flow is never perfectly even, a computed one is.
    gl.uniform1f(u.kick, since < 1200 ? U * 0.001 : 0);
    for (k = 0; k < n; k++) {
      gl.bindFramebuffer(gl.FRAMEBUFFER, flow[1 - f].fb);
      for (var i = 0; i < 3; i++) bind(i, flow[f].t[i]);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
      f = 1 - f;
    }
    if (init) return;
    taken += n; since += n;
    gl.useProgram(carry.p); gl.viewport(0, 0, NX * DYE, NY * DYE);
    gl.bindFramebuffer(gl.FRAMEBUFFER, dye[1 - d].fb);
    bind(0, flow[f].t[2]); bind(1, dye[d].t[0]);
    gl.uniform1i(carry.u.C, 0); gl.uniform1i(carry.u.T, 1); gl.uniform1f(carry.u.dt, n);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    d = 1 - d;
    measure();
  }
  function draw() {
    var r = canvas.getBoundingClientRect(), dpr = Math.min(window.devicePixelRatio || 1, 2);
    var w = Math.round(r.width * dpr), h = Math.round(r.height * dpr);
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    var sy = Math.min(200, 600 * h / w), sx = sy * w / h; // the part of the lattice on show
    gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, w, h);
    gl.useProgram(paint.p);
    bind(0, flow[f].t[2]); bind(1, dye[d].t[0]);
    gl.uniform1i(paint.u.C, 0); gl.uniform1i(paint.u.T, 1); gl.uniform1i(paint.u.spin, spin ? 1 : 0);
    gl.uniform2f(paint.u.S, w, h); gl.uniform2f(paint.u.from, CX - Math.min(110, sx * 0.24), CY - sy / 2);
    gl.uniform2f(paint.u.size, sx, sy); gl.uniform1f(paint.u.k, D / U / 2.2);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }

  // Measuring: one row of the lattice, along the centreline, a frame.
  var row = new Float32Array(NX * 4), ups = [], swing = 0, before = 0, eddy = 0, eddyWas = 0, asked = 0, state = "";
  var tail = Math.ceil(CX + D / 2), probe = Math.round(CX + 3 * D);
  function measure() {
    gl.bindFramebuffer(gl.FRAMEBUFFER, flow[f].fb); gl.readBuffer(gl.COLOR_ATTACHMENT2);
    gl.readPixels(0, Math.floor(CY), NX, 1, gl.RGBA, gl.FLOAT, row);
    var v = row[probe * 4 + 3] / U, i = tail;
    if (before < 0 && v >= 0 && swing > 0.02) { ups.push(taken - (v / (v - before)) * (taken - asked)); if (ups.length > 7) ups.shift(); }
    swing = Math.max(Math.abs(v), swing * 0.99);
    before = v; asked = taken;
    while (i < NX - 2 && row[i * 4 + 2] <= 0) i++;
    var a = row[(i - 1) * 4 + 2], b = row[i * 4 + 2];
    eddy = i === tail ? 0 : (i - 1 + (b > a ? -a / (b - a) : 0) + 0.5 - (CX + D / 2)) / D;
  }
  function strouhal() { // mean of the last five periods, once they agree
    if (ups.length < 6) return 0;
    var p = [], n = ups.length;
    for (var i = n - 5; i < n; i++) p.push(ups[i] - ups[i - 1]);
    var lo = Math.min.apply(null, p), hi = Math.max.apply(null, p), mean = (ups[n - 1] - ups[n - 6]) / 5;
    return hi - lo < 0.04 * mean ? D / (U * mean) : 0;
  }
  var shown = 0;
  function report() {
    if (taken - shown < 400 && taken > shown) return;
    shown = taken;
    var st = strouhal(), text;
    var settled = since > 9000 && Math.abs(eddy - eddyWas) < 0.004 && swing < 0.02;
    eddyWas = eddy;
    if (st && swing > 0.05) { state = "street"; text = "Shedding steadily. Strouhal number " + st.toFixed(3); }
    else if (settled && eddy > 0.03) { state = "eddies"; text = "Steady. Eddies " + eddy.toFixed(2) + " diameters long"; }
    else if (settled) { state = "creep"; text = "Steady. No eddies"; }
    else { state = "settling"; text = "Settling…"; }
    if (reads.textContent !== text) reads.textContent = text;
    box.setAttribute("data-state", state);
  }

  var playing = !still, seen = false, raf = 0, last = 0, pace = 20, mean = 16;
  function frame(t) {
    raf = 0;
    if (!playing || !seen || document.hidden) { last = 0; return; }
    if (last) {
      mean += (Math.min(t - last, 100) - mean) * 0.08;
      if (mean > 24 && pace > 6) { pace--; mean = 18; } else if (mean < 18 && pace < 24) pace += 0.05;
    }
    last = t;
    run(2 * Math.floor(pace / 2)); draw(); report(); wake();
  }
  function wake() { if (!raf && playing && seen && !document.hidden) raf = requestAnimationFrame(frame); }
  var job = 0;
  function quiet() { // reduced motion: solve out of sight, then show one still picture
    var mine = ++job, end = taken + 26000;
    (function more() {
      if (playing || mine !== job) return;
      run(24); report();
      if (taken < end && state !== "eddies" && state !== "creep" && !(state === "street" && since > 16000)) requestAnimationFrame(more); else draw();
    })();
  }
  function label() {
    toggle.setAttribute("aria-pressed", String(!playing));
    toggle.textContent = playing ? "Pause" : "Play";
  }
  function set(value) {
    re = value; since = 0; ups = []; swing = 0; before = 0; shown = 0; eddyWas = -1;
    out.textContent = String(value);
    slider.setAttribute("aria-valuetext", "Reynolds number " + value);
    reads.textContent = "Settling…"; box.setAttribute("data-state", "settling");
    if (says) says.textContent = value < 6 ? "The flow closes up behind the cylinder." : value < 47 ? "Two eddies sit still behind it." : "Eddies leave in turn from each side.";
    document.querySelectorAll("[data-set-re]").forEach(function (b) { b.setAttribute("aria-pressed", String(+b.getAttribute("data-set-re") === value)); });
    if (still && !playing) quiet(); else if (!playing) { playing = true; label(); wake(); }
  }
  // The slider runs in equal ratios, so the low numbers have room.
  function toRe(x) { var v = 4 * Math.pow(45, x / 1000); return v < 10 ? Math.round(v * 2) / 2 : Math.round(v); }
  function toX(v) { return Math.round(1000 * Math.log(v / 4) / Math.log(45)); }
  slider.addEventListener("input", function () { set(toRe(+slider.value)); });
  document.querySelectorAll("[data-set-re]").forEach(function (b) {
    b.addEventListener("click", function () { var v = +b.getAttribute("data-set-re"); slider.value = String(toX(v)); set(v); });
  });
  box.querySelectorAll("[data-view]").forEach(function (b, i, all) {
    b.addEventListener("click", function () {
      spin = b.getAttribute("data-view") === "spin";
      all.forEach(function (x) { x.setAttribute("aria-pressed", String(x === b)); });
      draw();
    });
  });
  toggle.addEventListener("click", function () { playing = !playing; label(); wake(); });
  document.addEventListener("visibilitychange", wake);
  window.addEventListener("resize", draw);
  canvas.addEventListener("webglcontextlost", function (e) { e.preventDefault(); playing = false; box.classList.remove("flowing"); box.classList.add("no-flow"); });

  run(1, true);
  slider.value = String(toX(re)); label(); box.classList.add("flowing");
  var first = true;
  new IntersectionObserver(function (e) {
    seen = e[0].isIntersecting;
    if (first && seen) { first = false; set(re); }
    wake();
  }).observe(canvas);
})();
