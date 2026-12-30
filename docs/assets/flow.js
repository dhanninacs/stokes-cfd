// The live flow round the word in the hero: a two-dimensional lattice Boltzmann solver (D2Q9) in
// WebGL 2. The heading itself is the obstacle: its letters are drawn into a mask at the lattice's
// resolution, so the flow is solved round whatever the page shows. Regularised collision with a
// Smagorinsky eddy viscosity (it stays stable at a few cells per boundary layer), half-way
// bounce-back on the letters, free stream on the other edges. The colour is vorticity: one dye for
// each direction of spin, white where the fluid does not turn. An illustration, not a benchmark.
// Populations are stored as deviations from their rest weights, which keeps float32 accurate.
(function () {
  "use strict";
  var tank = document.querySelector("[data-tank]");
  if (!tank) return;
  var canvas = tank.querySelector("canvas");
  var word = tank.querySelector("[data-obstacle]");
  var toggle = tank.querySelector("[data-toggle]");
  var note = tank.querySelector("[data-cells]");
  var still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var night = window.matchMedia("(prefers-color-scheme: dark)");
  var gl = canvas.getContext("webgl2", { alpha: false, antialias: false, powerPreference: "low-power" });
  if (!gl || !gl.getExtension("EXT_color_buffer_float")) { tank.classList.add("no-flow"); return; }

  var U0 = 0.075;      // free-stream speed, lattice units
  var REYNOLDS = 650;  // on the letters' height
  var STILL_STEPS = 5200;

  var VS = "#version 300 es\nin vec2 p;void main(){gl_Position=vec4(p,0.,1.);}";
  var STEP = "#version 300 es\n" +
    "precision highp float;precision highp sampler2D;\n" +
    "uniform sampler2D A,B,C,M;uniform ivec2 N;uniform float U,tau;uniform vec4 stir;uniform float R;uniform int init;\n" +
    "layout(location=0) out vec4 a;layout(location=1) out vec4 b;layout(location=2) out vec4 c;\n" +
    "const ivec2 E[9]=ivec2[9](ivec2(0,0),ivec2(1,0),ivec2(0,1),ivec2(-1,0),ivec2(0,-1),ivec2(1,1),ivec2(-1,1),ivec2(-1,-1),ivec2(1,-1));\n" +
    "const int O[9]=int[9](0,3,4,1,2,7,8,5,6);\n" +
    "const float W[9]=float[9](4./9.,1./9.,1./9.,1./9.,1./9.,1./36.,1./36.,1./36.,1./36.);\n" +
    "float at(ivec2 q,int i){return i<4?texelFetch(A,q,0)[i]:i<8?texelFetch(B,q,0)[i-4]:texelFetch(C,q,0).x;}\n" +
    "bool wall(ivec2 q){return texelFetch(M,q,0).r>.5;}\n" +
    "float eq(int i,float r,vec2 u){float e=dot(vec2(E[i]),u);return W[i]*(r+(1.+r)*(3.*e+4.5*e*e-1.5*dot(u,u)));}\n" +
    "void put(float f[9],float r,vec2 u){a=vec4(f[0],f[1],f[2],f[3]);b=vec4(f[4],f[5],f[6],f[7]);c=vec4(f[8],r,u);}\n" +
    "void main(){\n" +
    " ivec2 x=ivec2(gl_FragCoord.xy);float f[9];\n" +
    " if(wall(x)){a=vec4(0);b=vec4(0);c=vec4(0);return;}\n" +
    " vec2 free=vec2(U,0.);\n" +
    " if(init==1||x.x==0||x.y==0||x.y==N.y-1){for(int i=0;i<9;i++)f[i]=eq(i,0.,free);put(f,0.,free);return;}\n" +
    " if(x.x==N.x-1){vec4 s=texelFetch(C,x-ivec2(1,0),0);for(int i=0;i<9;i++)f[i]=eq(i,0.,s.zw);put(f,0.,s.zw);return;}\n" +
    " float r=0.;vec2 m=vec2(0);\n" +
    " for(int i=0;i<9;i++){ivec2 q=x-E[i];f[i]=wall(q)?at(x,O[i]):at(q,i);r+=f[i];m+=f[i]*vec2(E[i]);}\n" +
    " vec2 u=m/(1.+r);\n" +
    " vec2 d=gl_FragCoord.xy-stir.xy;float g=exp(-dot(d,d)/(R*R));u+=g*stir.zw;\n" +
    // Soft edges: the last cells before a boundary relax towards the free stream, so nothing reflects.
    " float edge=float(min(min(x.x,N.x-1-x.x),min(x.y,N.y-1-x.y)));\n" +
    " float s=x.x>N.x-14||edge>13.?0.:.06*(1.-edge/14.);u=mix(u,free,s);r*=1.-s;\n" +
    " float sp=length(u);if(sp>.25)u*=.25/sp;\n" +
    " vec3 P=vec3(0);float h[9];\n" +
    " for(int i=0;i<9;i++){h[i]=eq(i,r,u);float n=f[i]-h[i];vec2 e=vec2(E[i]);P+=n*vec3(e.x*e.x,e.y*e.y,e.x*e.y);}\n" +
    " float Q=sqrt(2.*(P.x*P.x+P.y*P.y+2.*P.z*P.z));\n" +
    " float t=.5*(tau+sqrt(tau*tau+.52*Q));\n" + // Smagorinsky constant about 0.17
    " if(x.x>N.x-24)t=max(t,.75);\n" +
    " for(int i=0;i<9;i++){vec2 e=vec2(E[i]);float q=(e.x*e.x-1./3.)*P.x+(e.y*e.y-1./3.)*P.y+2.*e.x*e.y*P.z;f[i]=h[i]+(1.-1./t)*W[i]*4.5*q;}\n" +
    " put(f,r,u);}";
  var DRAW = "#version 300 es\n" +
    "precision highp float;precision highp sampler2D;uniform sampler2D C,M;uniform vec2 S;uniform ivec2 N;uniform float k,dark;out vec4 o;\n" +
    "vec2 u(ivec2 q){return texelFetch(C,clamp(q,ivec2(0),N-1),0).zw;}\n" +
    "float w(ivec2 q){return (u(q+ivec2(1,0)).y-u(q-ivec2(1,0)).y-u(q+ivec2(0,1)).x+u(q-ivec2(0,1)).x)*.5;}\n" +
    // Quadratic B-spline of the vorticity: smooth when one cell covers several pixels.
    "float smoothw(vec2 p){ivec2 c=ivec2(floor(p));vec2 t=fract(p);vec2 a=.5*(1.-t)*(1.-t),d=.5*t*t,b=1.-a-d;float s=0.;\n" +
    " vec3 X=vec3(a.x,b.x,d.x),Y=vec3(a.y,b.y,d.y);for(int j=0;j<3;j++)for(int i=0;i<3;i++)s+=X[i]*Y[j]*w(c+ivec2(i-1,j-1));return s;}\n" +
    "vec3 dye(vec3 w,vec3 a,vec3 b,vec3 c,float t){return t<.4?mix(w,a,t/.4):t<.75?mix(a,b,(t-.4)/.35):mix(b,c,(t-.75)/.25);}\n" +
    "void main(){vec2 p=gl_FragCoord.xy/S*vec2(N);vec2 z=min(p,vec2(N)-p);float v=smoothw(p)*k*smoothstep(6.,34.,p.x)*smoothstep(8.,34.,z.y);float t=.92*(1.-exp(-.75*abs(v)));t=smoothstep(.015,1.,t);\n" +
    // On white the dyes deepen; in the dark scheme they light up out of the page's own colour.
    " vec3 l=dark<.5?dye(vec3(1),vec3(.984,.808,.796),vec3(.886,.208,.357),vec3(.62,.07,.25),t):dye(vec3(.059,.086,.078),vec3(.33,.13,.17),vec3(.86,.27,.41),vec3(1.,.62,.69),t);\n" +
    " vec3 g=dark<.5?dye(vec3(1),vec3(.733,.878,.827),vec3(.055,.486,.416),vec3(.03,.33,.28),t):dye(vec3(.059,.086,.078),vec3(.08,.23,.20),vec3(.12,.58,.49),vec3(.55,.90,.80),t);\n" +
    " o=vec4(v>0.?l:g,1.);}";

  function shader(type, src) {
    var s = gl.createShader(type);
    gl.shaderSource(s, src); gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
    return s;
  }
  function program(fs) {
    var p = gl.createProgram(), u = {};
    gl.attachShader(p, shader(gl.VERTEX_SHADER, VS)); gl.attachShader(p, shader(gl.FRAGMENT_SHADER, fs));
    gl.bindAttribLocation(p, 0, "p"); gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
    for (var i = 0; i < gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS); i++) {
      var n = gl.getActiveUniform(p, i).name; u[n] = gl.getUniformLocation(p, n);
    }
    return { p: p, u: u };
  }
  function texture(inner, format, type, w, h, data) {
    var t = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, t);
    gl.texImage2D(gl.TEXTURE_2D, 0, inner, w, h, 0, format, type, data || null);
    [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER].forEach(function (k) { gl.texParameteri(gl.TEXTURE_2D, k, gl.NEAREST); });
    [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T].forEach(function (k) { gl.texParameteri(gl.TEXTURE_2D, k, gl.CLAMP_TO_EDGE); });
    return t;
  }

  var stepper, drawer, sides = [], mask = null, nx = 0, ny = 0, now = 0, tau = 0.52, gain = 1, taken = 0;
  var stir = { x: 0, y: 0, u: 0, v: 0, r: 8 };
  try { stepper = program(STEP); drawer = program(DRAW); } catch (e) { tank.classList.add("no-flow"); return; }
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);

  function build() {
    var box = tank.getBoundingClientRect(), dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(box.width * dpr); canvas.height = Math.round(box.height * dpr);
    nx = Math.round(Math.max(360, Math.min(840, box.width * 0.6)));
    var scale = nx / box.width; ny = Math.round(box.height * scale);
    // The letters, drawn where the page draws them.
    var pad = document.createElement("canvas"); pad.width = nx; pad.height = ny;
    var c = pad.getContext("2d", { willReadFrequently: true }), style = getComputedStyle(word), size = parseFloat(style.fontSize);
    var range = document.createRange(); range.selectNodeContents(word);
    var r = range.getBoundingClientRect();
    c.scale(scale, scale);
    c.font = style.fontWeight + " " + style.fontSize + " " + style.fontFamily;
    if ("letterSpacing" in c) c.letterSpacing = style.letterSpacing;
    var m = c.measureText(word.textContent);
    // The text box is the font's ascent and descent, so the baseline sits at that share of it.
    var asc = m.fontBoundingBoxAscent, desc = m.fontBoundingBoxDescent;
    c.fillText(word.textContent, r.left - box.left, r.top - box.top + r.height * asc / (asc + desc));
    var px = c.getImageData(0, 0, nx, ny).data, solid = new Uint8Array(nx * ny);
    for (var j = 0; j < ny; j++) for (var i = 0; i < nx; i++) solid[(ny - 1 - j) * nx + i] = px[(j * nx + i) * 4 + 3] > 110 ? 255 : 0;
    var letters = size * 0.7 * scale;
    tau = 0.5 + 3 * U0 * letters / REYNOLDS;
    gain = letters / U0 / 9;
    stir.r = letters * 0.16;

    sides.forEach(function (s) { gl.deleteFramebuffer(s.fb); s.t.forEach(function (t) { gl.deleteTexture(t); }); });
    if (mask) gl.deleteTexture(mask);
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
    mask = texture(gl.R8, gl.RED, gl.UNSIGNED_BYTE, nx, ny, solid);
    sides = [0, 1].map(function () {
      var fb = gl.createFramebuffer(), t = [0, 1, 2].map(function () { return texture(gl.RGBA32F, gl.RGBA, gl.FLOAT, nx, ny); });
      gl.bindFramebuffer(gl.FRAMEBUFFER, fb);
      t.forEach(function (x, i) { gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0 + i, gl.TEXTURE_2D, x, 0); });
      gl.drawBuffers([gl.COLOR_ATTACHMENT0, gl.COLOR_ATTACHMENT1, gl.COLOR_ATTACHMENT2]);
      return { fb: fb, t: t };
    });
    if (gl.checkFramebufferStatus(gl.FRAMEBUFFER) !== gl.FRAMEBUFFER_COMPLETE) return false;
    now = 0; taken = 0; steps(1, true);
    if (note) note.textContent = (nx * ny).toLocaleString("en-AU");
    return true;
  }
  function steps(n, init) {
    var u = stepper.u;
    gl.useProgram(stepper.p); gl.viewport(0, 0, nx, ny);
    gl.uniform1i(u.A, 0); gl.uniform1i(u.B, 1); gl.uniform1i(u.C, 2); gl.uniform1i(u.M, 3);
    gl.uniform2i(u.N, nx, ny); gl.uniform1f(u.U, U0); gl.uniform1f(u.tau, tau); gl.uniform1i(u.init, init ? 1 : 0);
    gl.uniform4f(u.stir, stir.x, stir.y, stir.u, stir.v); gl.uniform1f(u.R, stir.r);
    gl.activeTexture(gl.TEXTURE3); gl.bindTexture(gl.TEXTURE_2D, mask);
    for (var k = 0; k < n; k++) {
      var from = sides[now], to = sides[1 - now];
      gl.bindFramebuffer(gl.FRAMEBUFFER, to.fb);
      for (var i = 0; i < 3; i++) { gl.activeTexture(gl.TEXTURE0 + i); gl.bindTexture(gl.TEXTURE_2D, from.t[i]); }
      gl.drawArrays(gl.TRIANGLES, 0, 3);
      now = 1 - now;
    }
    taken += n;
  }
  function draw() {
    gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, canvas.width, canvas.height);
    gl.useProgram(drawer.p);
    gl.activeTexture(gl.TEXTURE2); gl.bindTexture(gl.TEXTURE_2D, sides[now].t[2]);
    gl.uniform1i(drawer.u.C, 2); gl.uniform2i(drawer.u.N, nx, ny);
    gl.uniform2f(drawer.u.S, canvas.width, canvas.height); gl.uniform1f(drawer.u.k, gain);
    gl.uniform1f(drawer.u.dark, night.matches ? 1 : 0);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }

  // The loop: as many steps a frame as the machine keeps up with, none while the tank is off screen,
  // the tab is hidden or the visitor paused it.
  var playing = !still, seen = true, raf = 0, last = 0, pace = 14, mean = 16;
  function frame(t) {
    raf = 0;
    if (!playing || !seen || document.hidden) { last = 0; return; }
    if (last) {
      mean += (Math.min(t - last, 100) - mean) * 0.08;
      if (mean > 24 && pace > 3) { pace--; mean = 18; } else if (mean < 18 && pace < 20) pace += 0.05;
    }
    last = t;
    steps(Math.floor(pace));
    stir.u *= 0.86; stir.v *= 0.86;
    draw();
    wake();
  }
  function wake() { if (!raf && playing && seen && !document.hidden) raf = requestAnimationFrame(frame); }
  function quiet() { // reduced motion: solve out of sight, then show one still picture
    if (playing) return;
    steps(24);
    if (taken < STILL_STEPS) requestAnimationFrame(quiet); else { draw(); tank.classList.add("flowing"); }
  }
  function label() {
    toggle.querySelector("span").textContent = playing ? "Pause" : "Play";
  }
  function start() {
    if (!build()) { tank.classList.add("no-flow"); return; }
    if (playing) { draw(); tank.classList.add("flowing"); }
    toggle.hidden = false; label();
    if (playing) wake(); else quiet();
  }
  toggle.addEventListener("click", function () { playing = !playing; if (playing) tank.classList.add("flowing"); label(); wake(); });
  document.addEventListener("visibilitychange", wake);
  night.addEventListener("change", function () { if (sides.length && (playing || taken >= STILL_STEPS)) draw(); });
  new IntersectionObserver(function (e) { seen = e[0].isIntersecting; wake(); }).observe(tank);
  canvas.addEventListener("webglcontextlost", function (e) { e.preventDefault(); playing = false; tank.classList.add("no-flow"); });

  var was = null;
  tank.addEventListener("pointermove", function (e) {
    if (!nx) return;
    var b = tank.getBoundingClientRect(), x = (e.clientX - b.left) / b.width * nx, y = (1 - (e.clientY - b.top) / b.height) * ny;
    if (was && e.timeStamp - was.t < 120) {
      var dt = Math.max(e.timeStamp - was.t, 4), k = 0.016 / dt * 16 / pace, lim = 0.03;
      stir.x = x; stir.y = y;
      stir.u = Math.max(-lim, Math.min(lim, (x - was.x) * k)); stir.v = Math.max(-lim, Math.min(lim, (y - was.y) * k));
    }
    was = { x: x, y: y, t: e.timeStamp };
  });
  var width = 0, wait = 0;
  window.addEventListener("resize", function () { // a phone's address bar changes only the height
    if (window.innerWidth === width) return;
    width = window.innerWidth; clearTimeout(wait);
    wait = setTimeout(function () { if (build()) { if (playing) { draw(); wake(); } else quiet(); } }, 250);
  });
  width = window.innerWidth;
  var font = getComputedStyle(word);
  Promise.race([document.fonts.load(font.fontWeight + " 100px " + font.fontFamily, word.textContent),
    new Promise(function (r) { setTimeout(r, 2500); })]).then(start, start);
})();
