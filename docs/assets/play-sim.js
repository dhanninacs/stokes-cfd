// Slipstream's engine: a live two-dimensional wind tunnel in WebGL 2, and the picture of it.
//
// The air: a lattice Boltzmann solver (D2Q9, regularised collision, a light Smagorinsky eddy viscosity,
// half-way bounce-back). What the player draws is a mask on the same lattice, so the flow is solved round
// exactly that shape. The mask may turn about a hub: its walls then move, and carry the air with them.
// The forces: momentum exchange on every link between air and wall, added up on the GPU and read back a
// frame or two late. Nothing in the game is scripted; the goals read these numbers.
// The scale: one cell is 62.5 micrometres, the wind is in metres a second, the air has the viscosity of the
// chosen world, so the pitch and the slow-motion factor are real ones.
// The lattice is the same on every device, so a shape scores the same everywhere.
window.Slipstream = function (canvas, options) {
  "use strict";
  var NX = 576, NY = 288, HX = 170, HY = 144, CELL = 62.5e-6;
  // Each place is a real fluid: kinematic viscosity (m2/s) and density (kg/m3).
  var WORLDS = {
    forest: { nu: 1.51e-5, rho: 1.2 },   // air at 20 C
    desert: { nu: 1.75e-5, rho: 1.11 },  // air at 45 C
    ocean: { nu: 1.05e-6, rho: 1025 },   // sea water at 20 C
    arctic: { nu: 1.08e-5, rho: 1.45 },  // air at -30 C
    mars: { nu: 5.3e-4, rho: 0.02 },     // thin carbon dioxide at -63 C
    dawn: { nu: 1.47e-5, rho: 1.23 },    // the forest again, at 15 C
    titan: { nu: 1.2e-6, rho: 5.4 }      // cold, thick nitrogen at -179 C
  };
  var gl = canvas.getContext("webgl2", { alpha: false, antialias: false, powerPreference: "high-performance" });
  if (!gl) return null;
  var full = gl.getExtension("EXT_color_buffer_float"), half = full || gl.getExtension("EXT_color_buffer_half_float");
  if (!half) return null;
  if (options && options.half) full = null; // to try the path of a device without 32-bit targets
  var FLOAT = full ? gl.RGBA32F : gl.RGBA16F;

  var HEAD = "#version 300 es\nprecision highp float;precision highp int;precision highp sampler2D;\n" +
    "const ivec2 N=ivec2(" + NX + "," + NY + ");const vec2 HUB=vec2(" + HX + ".," + HY + ".);\n";
  var QUAD = "#version 300 es\nin vec2 p;out vec2 uv;void main(){uv=p*.5+.5;gl_Position=vec4(p,0.,1.);}";
  var LATTICE =
    "uniform sampler2D A,B,C,M;uniform vec2 turn;uniform float om;\n" +
    "const ivec2 E[9]=ivec2[9](ivec2(0,0),ivec2(1,0),ivec2(0,1),ivec2(-1,0),ivec2(0,-1),ivec2(1,1),ivec2(-1,1),ivec2(-1,-1),ivec2(1,-1));\n" +
    "const int O[9]=int[9](0,3,4,1,2,7,8,5,6);\n" +
    "const float W[9]=float[9](4./9.,1./9.,1./9.,1./9.,1./9.,1./36.,1./36.,1./36.,1./36.);\n" +
    "float at(ivec2 q,int i){return i<4?texelFetch(A,q,0)[i]:i<8?texelFetch(B,q,0)[i-4]:texelFetch(C,q,0).x;}\n" +
    "bool wall(ivec2 q){if(turn.x==1.)return texelFetch(M,q,0).r>.5;vec2 d=vec2(q)+.5-HUB;\n" +
    " return textureLod(M,(vec2(turn.x*d.x+turn.y*d.y,turn.x*d.y-turn.y*d.x)+HUB)/vec2(N),0.).r>.5;}\n" +
    "vec2 skin(ivec2 q){vec2 d=vec2(q)+.5-HUB;return om*vec2(-d.y,d.x);}\n";
  var STEP = HEAD + LATTICE +
    "uniform sampler2D S;uniform vec2 up;uniform float lift;uniform vec4 whirl,swell;uniform float U,tau;uniform vec4 stir;uniform vec2 reach;uniform int init;\n" +
    "layout(location=0) out vec4 a;layout(location=1) out vec4 b;layout(location=2) out vec4 c;\n" +
    "float eq(int i,float r,vec2 u){float e=dot(vec2(E[i]),u);return W[i]*(r+(1.+r)*(3.*e+4.5*e*e-1.5*dot(u,u)));}\n" +
    "void put(float f[9],float r,vec2 u){a=vec4(f[0],f[1],f[2],f[3]);b=vec4(f[4],f[5],f[6],f[7]);c=vec4(f[8],r,u);}\n" +
    "void main(){ivec2 x=ivec2(gl_FragCoord.xy);float f[9];vec2 free=vec2(U,0.);\n" +
    // Inside the body: air at rest with the wall, so a cell the body leaves behind starts out right.
    " if(wall(x)){vec2 s=skin(x);for(int i=0;i<9;i++)f[i]=eq(i,0.,s);put(f,0.,s);return;}\n" +
    " if(init==1||x.x==0||x.y==0||x.y==N.y-1){for(int i=0;i<9;i++)f[i]=eq(i,0.,free);put(f,0.,free);return;}\n" +
    " if(x.x==N.x-1){vec4 s=texelFetch(C,x-ivec2(1,0),0);for(int i=0;i<9;i++)f[i]=eq(i,0.,s.zw);put(f,0.,s.zw);return;}\n" +
    " float r=0.;vec2 u=vec2(0);vec2 k=vec2(x)+.5-HUB;\n" + // most cells have no wall near them, and need not ask nine times
    " bool close=textureLod(M,(vec2(turn.x*k.x+turn.y*k.y,turn.x*k.y-turn.y*k.x)+HUB)/vec2(N),2.).r>0.;\n" +
    " for(int i=0;i<9;i++){ivec2 q=x-E[i];f[i]=close&&wall(q)?at(x,O[i])+6.*W[i]*dot(vec2(E[i]),skin(q)):at(q,i);r+=f[i];u+=f[i]*vec2(E[i]);}\n" +
    " u/=1.+r;vec2 d=gl_FragCoord.xy-stir.xy;u=mix(u,stir.zw,reach.y*exp(-dot(d,d)/(reach.x*reach.x)));\n" +
    // Weather, all of it off in the puzzles: gas that is lighter or heavier than the air, a whirl, a long swell.
    " if(lift!=0.)u+=up*lift*textureLod(S,gl_FragCoord.xy/vec2(N),0.).r;\n" +
    " if(whirl.w!=0.){vec2 w=gl_FragCoord.xy-whirl.xy;float q=dot(w,w)/(whirl.z*whirl.z);u=mix(u,whirl.w*vec2(-w.y,w.x)/whirl.z*exp(.5-.5*q),.03*exp(-.5*q));}\n" +
    " if(swell.x!=0.)u.y+=swell.x*sin(swell.y*gl_FragCoord.x-swell.z);\n" +
    " float edge=float(min(min(x.x,N.x-1-x.x),min(x.y,N.y-1-x.y)));\n" +
    " float s=x.x>N.x-14||edge>13.?0.:.06*(1.-edge/14.);u=mix(u,free,s);r*=1.-s;\n" +
    " float sp=length(u);if(sp>.25)u*=.25/sp;\n" +
    " vec3 P=vec3(0);float h[9];\n" +
    " for(int i=0;i<9;i++){h[i]=eq(i,r,u);float n=f[i]-h[i];vec2 e=vec2(E[i]);P+=n*vec3(e.x*e.x,e.y*e.y,e.x*e.y);}\n" +
    " float t=.5*(tau+sqrt(tau*tau+.18*sqrt(2.*(P.x*P.x+P.y*P.y+2.*P.z*P.z))));if(x.x>N.x-24)t=max(t,.75);\n" +
    " for(int i=0;i<9;i++){vec2 e=vec2(E[i]);f[i]=h[i]+(1.-1./t)*W[i]*4.5*((e.x*e.x-1./3.)*P.x+(e.y*e.y-1./3.)*P.y+2.*e.x*e.y*P.z);}\n" +
    " put(f,r,u);}";
  var PUSH = HEAD + LATTICE + // what each cell of air gives the body: force, and turning moment about the hub
    "out vec4 o;void main(){ivec2 x=ivec2(gl_FragCoord.xy);vec3 s=vec3(0);\n" +
    " if(x.x>1&&x.y>1&&x.x<N.x-2&&x.y<N.y-2&&!wall(x))for(int i=1;i<9;i++){ivec2 q=x-E[i];if(wall(q)){vec2 e=vec2(E[i]);\n" +
    "  float p=at(x,O[i]);vec2 g=-(2.*p+6.*W[i]*dot(e,skin(q)))*e;vec2 d=gl_FragCoord.xy-.5*e-HUB;s+=vec3(g,d.x*g.y-d.y*g.x);}}\n" +
    " o=vec4(s,0.);}";
  var SUM = HEAD + "uniform sampler2D T;uniform ivec2 size;out vec4 o;void main(){ivec2 b=ivec2(gl_FragCoord.xy)*4;vec4 s=vec4(0);\n" +
    " for(int j=0;j<4;j++)for(int i=0;i<4;i++){ivec2 q=b+ivec2(i,j);if(q.x<size.x&&q.y<size.y)s+=texelFetch(T,q,0);}o=s;}";
  // Threads: each remembers its cell and its place in it, so half floats are fine enough.
  var FIELD = "uniform sampler2D C;vec4 cell(ivec2 q){return texelFetch(C,clamp(q,ivec2(0),N-1),0);}\n" +
    "vec4 air(vec2 p){p-=.5;ivec2 q=ivec2(floor(p));vec2 t=fract(p);return mix(mix(cell(q),cell(q+ivec2(1,0)),t.x),mix(cell(q+ivec2(0,1)),cell(q+1),t.x),t.y);}\n" +
    "float spin(vec2 p){return air(p+vec2(1,0)).w-air(p-vec2(1,0)).w-air(p+vec2(0,1)).z+air(p-vec2(0,1)).z;}\n";
  var BODY = "uniform sampler2D M;uniform vec2 turn;vec2 held(vec2 p){vec2 d=p-HUB;return (vec2(turn.x*d.x+turn.y*d.y,turn.x*d.y-turn.y*d.x)+HUB)/vec2(N);}\n";
  var MOVE = HEAD + FIELD + BODY +
    "uniform sampler2D T;uniform float dt,seed;uniform vec4 source;uniform vec2 open[8];uniform int seeds,opened;out vec4 o;\n" +
    "float rnd(vec3 v){uvec3 q=floatBitsToUint(v+1.7);q=q*1664525u+1013904223u;q.x+=q.y*q.z;q.y+=q.z*q.x;q.z+=q.x*q.y;q^=q>>16u;q.x+=q.y*q.z;q.y+=q.z*q.x;return float((q.x^q.y)>>8u)/16777216.;}\n" +
    "void main(){ivec2 id=ivec2(gl_FragCoord.xy);vec4 s=texelFetch(T,id,0);vec2 p=s.xz+s.yw,v=air(p).zw;p+=dt*air(p+.5*dt*v).zw;\n" +
    " vec3 k=vec3(gl_FragCoord.xy,seed);bool sown=id.y<seeds,shed=sown&&id.y>0&&opened>=0;float die=rnd(k);\n" +
    " bool gone=p.x>float(N.x)-3.||p.y<2.||p.y>float(N.y)-2.||p.x<1.||(textureLod(M,held(p),0.).r>.5)||die<(shed?.0016:sown?.0004:.004);\n" +
    " if(gone){float a=rnd(k+3.1),b=rnd(k+7.7);if(shed){if(opened==0||(s.x>float(N.x)-3.&&rnd(k+5.9)>.009*dt/16.)){o=vec4(float(N.x-2),0.,1.,0.);return;}int w=int(floor(rnd(k+11.3)*float(opened)));float t=a*6.2832;p=open[min(w,opened-1)]+(2.+9.*b)*vec2(cos(t),sin(t));}\n" +
    "  else p=sown?source.xy+vec2(-a*source.w*8.,(b*2.-1.)*source.z):vec2(a*float(N.x-6)+3.,b*float(N.y-6)+3.);}\n" +
    " vec2 q=floor(p);o=vec4(q.x,p.x-q.x,q.y,p.y-q.y);}";
  // The gas: how much of it is in each cell. The solved air carries it, and it pushes back through `lift`.
  var GAS = HEAD + FIELD + BODY + "uniform sampler2D S;uniform float dt,fade;uniform vec4 pour;out vec4 o;\n" +
    "float gas(vec2 p){return textureLod(S,p/vec2(N),0.).r;}\n" +
    "void main(){vec2 p=gl_FragCoord.xy;if(textureLod(M,held(p),0.).r>.5){o=vec4(0);return;}vec2 v=air(p).zw;vec2 q=p-dt*air(p-.5*dt*v).zw;\n" +
    " float g=q.x<1.?0.:gas(q)*.92+.02*(gas(q+vec2(1,0))+gas(q-vec2(1,0))+gas(q+vec2(0,1))+gas(q-vec2(0,1)));vec2 d=p-pour.xy;\n" +
    " g=g*fade+pour.w*exp(-dot(d,d)/(pour.z*pour.z));o=vec4(min(g,1.4),0.,0.,1.);}";
  // Weather with weight. Each drop, grain or bubble has its own speed: the air drags it towards its own, its
  // weight pulls it, and `beta` is how much of the air's own acceleration it feels (0 for a raindrop, 3 for a
  // bubble). That last term is why bubbles spiral into eddies and sand is flung out of them.
  var FALL = HEAD + FIELD + BODY +
    "uniform sampler2D T,V;uniform float dt,seed,tau,beta,amount;uniform vec2 drop;uniform vec4 edge,pour;layout(location=0) out vec4 o;layout(location=1) out vec4 w;\n" +
    "float rnd(vec3 v){uvec3 q=floatBitsToUint(v+1.7);q=q*1664525u+1013904223u;q.x+=q.y*q.z;q.y+=q.z*q.x;q.z+=q.x*q.y;q^=q>>16u;q.x+=q.y*q.z;q.y+=q.z*q.x;return float((q.x^q.y)>>8u)/16777216.;}\n" +
    "void put(vec2 p,vec2 v){vec2 q=floor(p);o=vec4(q.x,p.x-q.x,q.y,p.y-q.y);w=vec4(v,0.,1.);}\n" +
    "void main(){ivec2 id=ivec2(gl_FragCoord.xy);vec4 s=texelFetch(T,id,0);vec2 p=s.xz+s.yw,v=texelFetch(V,id,0).xy;vec3 k=vec3(gl_FragCoord.xy,seed);bool mine=id.y>=16;\n" +
    " if(s.z<0.){float go=mine?pour.w:amount;if(rnd(k)<go){float a=rnd(k+3.1),b=rnd(k+7.7),c=a*6.2832;p=mine?pour.xy+pour.z*sqrt(b)*vec2(cos(c),sin(c)):mix(edge.xy,edge.zw,a);put(p,air(p).zw+drop*.6);}else{o=vec4(0.,0.,-9.,0.);w=vec4(0);}return;}\n" +
    " vec2 u=air(p).zw,to=u+drop*(.7+.6*fract(float(id.x)*.618+float(id.y)*.381));\n" +
    " vec2 gx=(air(p+vec2(1,0)).zw-air(p-vec2(1,0)).zw)*.5,gy=(air(p+vec2(0,1)).zw-air(p-vec2(0,1)).zw)*.5;\n" +
    " vec2 v1=to+(v-to)*exp(-dt/tau)+beta*tau*(1.-exp(-dt/tau))*(u.x*gx+u.y*gy);float q=length(v1);if(q>.3)v1*=.3/q;p+=dt*.5*(v+v1);\n" +
    " if(p.x<2.||p.y<2.||p.x>float(N.x)-3.||p.y>float(N.y)-2.||textureLod(M,held(p),0.).r>.5||rnd(k+5.)<dt*4e-5){o=vec4(0.,0.,-9.,0.);w=vec4(0);return;}put(p,v1);}";
  var VIEW = "uniform vec4 view;uniform float turned;vec2 screen(vec2 p){vec2 q=(p-view.xy)/view.zw*2.-1.;return turned>.5?vec2(-q.y,q.x):q;}\n";
  var THREAD = HEAD + FIELD + VIEW +
    "uniform sampler2D T;uniform float len,U,gain,glow,dots,petal;uniform int seeds,opened;uniform vec2 open[8];uniform vec3 pa,pb,pc,ps;out vec4 ink;out vec3 way;out float soft;\n" +
    "void main(){int n=gl_VertexID,id=dots>0.?n:n>>1;ivec2 z=textureSize(T,0);ivec2 k=ivec2(id%z.x,id/z.x);vec4 s=texelFetch(T,k,0);\n" +
    " vec2 p=s.xz+s.yw,v=air(p).zw;float w=spin(p)*gain,q=length(v)/U;bool sown=k.y<seeds;\n" +
    " float t=1.-exp(-abs(w)*1.3);vec3 c=mix(pc*(.22+.5*min(q,1.6)),(w>0.?pa:pb)*(1.+.9*t),t);\n" +
    " float a=glow*(.34+.42*t+.16*min(max(q-1.,0.),1.));if(sown){c=ps;a=glow*(petal<-.5?1.6:5.);}\n" +
    " if(!sown&&opened>0){float near=0.;for(int i=0;i<opened;i++){vec2 d=p-open[i];near+=exp(-dot(d,d)/1250.);}near=min(near,1.);c=mix(c,ps*1.15,near*.72);a*=1.+1.1*near;}\n" +
    " if(dots<=0.&&(n&1)==0)p-=v*len*(sown?1.6:1.);ink=vec4(c*a,1.);\n" +
    " gl_Position=vec4(screen(p),0.,1.);gl_PointSize=dots;\n" +
    " if(petal>.5){float n1=fract(float(id)*.61803),a=float(id)*2.4+p.x*(.03+.05*n1)+w*.5,z=.62+.75*fract(float(id)*.3819);bool nigh=id%47==5;gl_PointSize=dots*z*(nigh?4.6:1.);soft=nigh?1.:0.;way=vec3(cos(a),sin(a),.35+.65*abs(cos(p.x*.05+p.y*.03+float(id))));\n" +
    "  ink=vec4(mix(ps,pa,n1*.75)*mix(1.,1.25,fract(float(id)*.27)),smoothstep(14.,44.,p.x)*(1.-smoothstep(float(N.x)-60.,float(N.x)-14.,p.x))*(nigh?.3:1.));}}";
  var INK = "#version 300 es\nprecision highp float;in vec4 ink;in vec3 way;in float soft;uniform float dots,petal;out vec4 o;void main(){float a=1.;\n" +
    " if(petal>.5){vec2 d=gl_PointCoord*2.-1.;d=vec2(way.x*d.x+way.y*d.y,way.x*d.y-way.y*d.x);d.y/=way.z;float t=d.x*.5+.5;if(t<0.||t>1.)discard;\n" + // a petal seen at some tilt
    "  float w=.62*sin(3.1416*pow(t,.72)),e=1.-smoothstep(w-mix(.16,.6,soft),w,abs(d.y));if(soft>.5)e*=smoothstep(0.,.25,t)*smoothstep(1.,.7,t);if(e<=0.)discard;float vein=1.-.22*exp(-d.y*d.y*60.);o=vec4(ink.rgb*(.55+.5*t)*vein,e*ink.a*.95);return;}\n" +
    " if(dots>0.){vec2 d=gl_PointCoord*2.-1.;a=exp(-3.*dot(d,d));}o=vec4(ink.rgb*a,1.);}";
  var DROP = HEAD + VIEW + "uniform sampler2D T,V;uniform float dots;out vec2 way;out float much;\n" +
    "void main(){ivec2 k=ivec2(gl_VertexID%128,gl_VertexID/128);vec4 s=texelFetch(T,k,0);vec2 v=texelFetch(V,k,0).xy;float n=fract(float(gl_VertexID)*.61803);\n" +
    " gl_Position=s.z<0.?vec4(3.,3.,0.,1.):vec4(screen(s.xz+s.yw),0.,1.);gl_PointSize=dots*(.55+.9*n*n);way=turned>.5?vec2(-v.y,v.x):v;way/=max(length(way),1e-5);much=.45+.55*n;}";
  var WET = "#version 300 es\nprecision highp float;in vec2 way;in float much;uniform vec3 ps;uniform vec4 tint;uniform int kind;out vec4 o;\n" +
    "void main(){vec2 d=(gl_PointCoord*2.-1.)*vec2(1,-1);float r=length(d),a;vec3 c=tint.rgb;if(r>1.)discard;\n" +
    " if(kind==0){float l=dot(d,way),x=dot(d,vec2(-way.y,way.x));a=exp(-x*x*160.)*smoothstep(1.,.1,abs(l))*(.55+.45*l);}\n" + // a streak
    " else if(kind==1)a=exp(-r*r*4.)*.9;\n" + // a flake, or dust
    " else{a=.75*smoothstep(.16,.0,abs(r-.78))+.1*(1.-r)+.9*exp(-dot(d-vec2(-.34,.36),d-vec2(-.34,.36))*26.);c=mix(c,vec3(1.),.4*a);}\n" + // a bubble
    " o=vec4(c,a*tint.a*much);}";
  var FADE = "#version 300 es\nprecision highp float;out vec4 o;void main(){o=vec4(0,0,0,1);}";
  // Where we are. Each place is a few layers of noise, kept dim so the air stays the light. It changes
  // slowly, so it is painted at half size a few times a second and laid behind the rest.
  var SCENE = HEAD + "in vec2 uv;uniform float time,aspect,awake,eye,wonder,since;uniform vec4 lit[8];uniform int where,lamps;float aw=0.;uniform vec3 sky,ground,limb,pa,pb,ps;out vec4 o;\n" +
    "float h1(vec2 p){uvec2 q=uvec2(ivec2(floor(p*16.+.5))+90001);q=q*1664525u+1013904223u;q.x+=q.y*1664525u;q.y+=q.x*1664525u;q^=q>>16u;q.x+=q.y*1664525u;return float((q.x^(q.x>>16u))>>8u)/16777216.;}\n" +
    "float n1(float x){float i=floor(x),f=fract(x);f=f*f*(3.-2.*f);return mix(h1(vec2(i,3.)),h1(vec2(i+1.,3.)),f);}\n" +
    "float n2(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);return mix(mix(h1(i),h1(i+vec2(1,0)),f.x),mix(h1(i+vec2(0,1)),h1(i+1.),f.x),f.y);}\n" +
    "float fbm(vec2 p){float s=0.,a=.5;for(int i=0;i<4;i++){s+=a*n2(p);p=p*2.03+7.1;a*=.5;}return s;}\n" +
    "float hill(float x,float s){return n1(x+s)*.62+n1(x*2.3+s*3.)*.26+n1(x*5.1+s*7.)*.12;}\n" +
    "float pines(float x,float k,float s){float top=0.;for(int o=-1;o<2;o++){float i=floor(x*k)+float(o),c=i+.5+(h1(vec2(i,s))-.5)*.7,t=.55+.9*h1(vec2(i,s+9.));\n" +
    " float d=abs(x*k-c)/(.42*(.7+.4*t));float y=1.-d;y=y>0.?t*(y+.09*sin(y*34.)*(1.-y)):0.;top=max(top,y);}return top;}\n" +
    // Long weed that leans and sways, each strand its own height, with blades down one side.
    "float weed(vec2 p,float k,float s){float m=0.;for(int o=-1;o<2;o++){float i=floor(p.x*k)+float(o),q=h1(vec2(i,s));if(q<.42)continue;float top=.12+.42*h1(vec2(i,s+4.)),h=p.y/top;if(h<-.1||h>1.)continue;\n" +
    " float c=i+.5+(h1(vec2(i,s+2.))-.5)*.6+(.16*sin(time*.45+q*40.+p.y*6.)+.09*sin(time*.27+p.y*13.+q*9.))*k*.16*(.3+h*2.4),d=p.x*k-c,w=.026*k*.16*(1.25-h);\n" +
    " float leaf=.1*k*.16*pow(max(sin(p.y*92.+q*20.)*.5+.5,0.),1.4)*(1.-h*h*.8)*step(0.,d*sign(sin(p.y*46.+q*10.)));m=max(m,smoothstep(.03,-.03,abs(d)-w-leaf));}return m;}\n" +
    "float peaks(float x){float a=1.-abs(n1(x)*2.-1.),b=1.-abs(n1(x*2.3+3.7)*2.-1.),c=1.-abs(n1(x*5.3+1.9)*2.-1.),d=n1(x*17.);return a*.56+b*.26+c*.13+d*.05;}\n" +
    "vec3 stars(float a){vec2 q=gl_FragCoord.xy/7.,g=floor(q),k=fract(q)-.5;float n=h1(g);if(n<.9925)return vec3(0);float m=(n-.9925)/.0075;\n" +
    " return mix(vec3(.6,.75,1.),vec3(1.,.86,.72),fract(n*7e3))*m*m*.7*exp(-dot(k,k)*26.)*(.7+.3*sin(time*.9+n*4e4))*a;}\n" +
    "vec3 backdrop(){float x0=uv.x*aspect,x=x0,y=uv.y,t=time;vec3 c=mix(limb,sky,smoothstep(-.05,.95,y));\n" +
    " if(where==0||where==6){bool day=where==6;float moon=length(vec2(x-aspect*(day?.62:.78),y-(day?.47:.8)));c=mix(limb*(day?1.05:.75),sky,smoothstep(day?.2:.0,day?.95:.8,y));\n" +
    "  c+=day?vec3(1.,.72,.42)*(smoothstep(.074,.07,moon)*.75+exp(-moon*3.1)*.42)+vec3(.5,.24,.14)*fbm(vec2(x*1.6+t*.01,y*9.))*smoothstep(.35,.6,y)*smoothstep(1.,.65,y)*.5:vec3(.75,.85,.8)*(smoothstep(.052,.049,moon)*.34+exp(-moon*7.)*.11)+stars(smoothstep(.45,.9,y));\n" +
    "  for(int i=0;i<4;i++){float f=float(i),x=x0+eye*(.01+.022*f),b=.36-.085*f+.05*hill(x*1.3,f*11.)+(.13+.05*f)*pines(x+f*3.7,7.-1.1*f,f*5.);\n" +
    "   vec3 tone=mix(limb*.42,ground,(f+1.)/4.);tone+=limb*.3*exp(-max(y-(.2-.05*f),0.)*9.)*(.6+.4*fbm(vec2(x*1.5+t*.012*(f+1.),f)));c=mix(c,tone,smoothstep(b+.002,b-.002,y));}}\n" +
    " else if(where==1){float sun=length(vec2(x-aspect*.7,(y-.4)*1.02));c=mix(limb*1.15,sky,smoothstep(.22,.92,y))+vec3(1.,.55,.3)*(smoothstep(.092,.089,sun)*.5+exp(-sun*4.6)*.22)+stars(smoothstep(.6,1.,y));\n" +
    "  for(int i=0;i<4;i++){float f=float(i),x=x0+eye*(.01+.022*f),k=1.15-.17*f;float r1=n1(x*k+f*5.3),b=.4-.1*f+.15*pow(r1,1.5),sl=n1((x+.02)*k+f*5.3)-r1;\n" +
    "   float lit=smoothstep(-.004,.012,-sl);vec3 tone=mix(limb*.34,ground,f/3.)*(.55+.9*lit)+limb*.1*lit*exp(-(b-y)*14.);tone*=.93+.07*sin((x*38.+y*150.)*(1.4-.2*f)+4.*n1(x*4.));c=mix(c,tone,smoothstep(b+.0022,b-.0022,y));}}\n" +
    " else if(where==2){c=mix(sky,limb,pow(y,1.7));float ray=0.;for(int i=0;i<3;i++){float f=float(i),x=x0+eye*(.01+.022*f);ray+=pow(n1((x+(y-1.)*(.32+.1*f))*(4.+3.*f)+t*.05*(1.+f)+f*9.),3.);}c+=vec3(.25,.6,.62)*ray*.17*pow(y,1.5);\n" +
    "  float ca=pow(1.-abs(fbm(vec2(x*5.,y*11.)+t*.07)-fbm(vec2(x*5.+3.,y*11.)-t*.06)),14.);c+=vec3(.3,.7,.7)*ca*smoothstep(.72,1.,y)*.22;\n" +
    "  for(int i=0;i<3;i++){float f=float(i),x=x0+eye*(.01+.022*f),b=.17-.055*f+.12*hill(x*1.1,f*7.+2.);vec3 tone=mix(limb*.24,ground,(f+1.)/3.);c=mix(c,tone,smoothstep(b+.003,b-.003,y));c=mix(c,tone,weed(vec2(x+f*2.3,y-b),7.5-1.6*f,f*3.+1.));}\n" +
    "  vec2 q=vec2(x*9.,y*9.-t*.16),g=floor(q),k=fract(q)-.5;float n=h1(g);if(n>.82){k-=.3*(vec2(h1(g+3.),h1(g+5.))-.5);c+=vec3(.4,.7,.75)*exp(-dot(k,k)*(500.+900.*n))*.35;}}\n" +
    " else if(where==3){c=mix(limb*.7,sky,smoothstep(.1,.75,y))+stars(smoothstep(.3,.7,y));for(int i=0;i<3;i++){float f=float(i),x=x0+eye*(.01+.022*f),b=.52+.1*f+.16*(fbm(vec2(x*.7+t*.012+f*4.,t*.02+f))-.5)*2.;\n" +
    "   float d=y-b,v=exp(-max(d,0.)*(5.2-f))*smoothstep(-.025,.012,d),w=x+.05*fbm(vec2(x*3.+f,t*.04)),st=.35+.4*n1(w*21.+t*.1)+.25*n1(w*67.-t*.16);c+=mix(vec3(.12,.95,.55),vec3(.5,.25,.95),smoothstep(0.,.32,d))*v*st*(.27-.05*f)*(.6+.4*n1(x*1.3-t*.05+f*8.));}\n" +
    "  for(int i=0;i<3;i++){float f=float(i),x=x0+eye*(.01+.022*f),k=1.5-.25*f,r1=peaks(x*k+f*8.3),b=.4-.115*f+.36*(r1-.62)*(1.-.2*f),xs=x+max(b-y,0.)*(.95*n1(x*7.+f*3.)-.38),sl=peaks((xs+.006)*k+f*8.3)-peaks(xs*k+f*8.3),lit=smoothstep(-.012,.012,-sl+.004*sin(y*90.+x*40.));vec3 snow=mix(vec3(.07,.11,.17),ground*.5,f/2.)*(.42+.75*lit)*(.88+.24*n2(vec2(x*22.+y*30.,y*46.)));snow+=vec3(.02,.1,.075)*lit*exp(-(b-y)*13.);snow=mix(snow,limb*.3,.35*exp(-max(y-(.2-.09*f),0.)*16.)*(1.-f*.3));c=mix(c,snow,smoothstep(b+.002,b-.002,y));}}\n" +
    " else if(where==4){float sun=length(vec2(x-aspect*.72,y-.53));c=mix(limb,sky,smoothstep(.2,1.,y))+vec3(.32,.55,.8)*(exp(-sun*5.2)*.42+exp(-sun*17.)*.35)+vec3(.9,.97,1.)*smoothstep(.026,.023,sun)*.8;\n" + // sunsets there are blue
    "  for(int i=0;i<4;i++){float f=float(i),x=x0+eye*(.01+.022*f),h=hill(x*(.9+.25*f),f*13.+4.),b=.34-.085*f+.17*(f<2.?smoothstep(.4,.47,h)*.55+smoothstep(.56,.6,h)*.35+h*.2:h*.6);vec3 tone=mix(limb*.5,ground,f/3.)*(.8+.35*n2(vec2(x*30.,y*90.)));c=mix(c,tone,smoothstep(b+.002,b-.002,y));}}\n" +
    " else{float sun=length(vec2(x-aspect*.7,y-.74));c=mix(limb,sky*1.3,smoothstep(.1,1.05,y))*(.86+.28*fbm(vec2(x*1.1+t*.01,y*3.)))+vec3(.9,.6,.2)*exp(-sun*3.4)*.16;float far=.31+.05*hill(x*1.6,3.);c=mix(c,limb*.3,smoothstep(far+.004,far-.004,y));\n" +
    "  if(y<.27){float rip=n2(vec2(x*7.+t*.05,y*160.-t*.3));vec3 lake=mix(limb*.55,ground,smoothstep(.27,.0,y))+vec3(.9,.55,.16)*exp(-abs(x-aspect*.7)*(3.6+6.*rip))*(.1+.16*rip)*smoothstep(.0,.27,y);c=lake;}float shore=.075+.06*hill(x*2.,9.);c=mix(c,ground*.55,smoothstep(shore+.003,shore-.003,y));}\n" +
    " return max(c,0.);}\n" +
    "vec3 meadow(vec3 c){float x=uv.x*aspect+eye*.1,y=uv.y;for(int i=0;i<3;i++){float f=float(i),k=62.-13.*f,base=.03-.018*f+.03*hill(x*1.6,f*9.+20.);if(y>base+.2)continue;\n" +
    "  for(int o_=-1;o_<2;o_++){float n=floor(x*k)+float(o_),q=h1(vec2(n,f+40.)),tall=(.035+.075*q*q+.012*f)*(.45+.75*aw),h=(y-base)/tall;if(h<0.||h>1.25)continue;\n" +
    "   float gust=sin(x*5.-time*1.15+f)*.5+sin(x*2.1-time*.55)*.5,cx=n+.5+(q-.5)*.8+(.5+.55*gust+.5*q)*h*h*k*tall*.55,d=x*k-cx,w=(.17+.05*f)*(1.-h*.85);\n" +
    "   vec3 blade=mix(ground*.7,mix(limb,pb,.22)*.55,h*(.4+.6*aw))*(.8+.5*q);if(h<=1.)c=mix(c,blade,smoothstep(w,w*.4,abs(d))*.95);\n" +
    "   float r1=length(vec2(d,(y-base-tall)*k));if(q>.8-.35*aw){float on=smoothstep(q*.9,q*.9+.12,aw*1.12);c+=mix(pa,ps,fract(q*37.))*on*(.55*smoothstep(.5,.12,r1)+.2*exp(-r1*2.7));}}}return c;}\n" +
    // One rare sight for each place.
    "vec3 marvel(vec3 c){float x=uv.x*aspect,y=uv.y,t=time,W=wonder;\n" +
    " if(where==0){float R=min(.86,aspect*.62),k=(length(vec2(x-aspect*.45,y-(.86-R)))-R+.09)/.09;vec3 h=clamp(1.6*cos(6.2832*(vec3(.02,.34,.62)-(1.-k)*.78))*.5+.42,0.,1.);c+=h*smoothstep(0.,.2,k)*smoothstep(1.,.8,k)*smoothstep(.22,.6,y)*.42*W;}\n" +
    " else if(where==1){float b=(y-.8)-.24*(x/aspect-.5)*aspect,n=fbm(vec2(x*3.+4.,y*7.)),m=exp(-b*b*(40.-22.*n))*smoothstep(.44,.72,y);c+=(mix(vec3(.4,.42,.95),vec3(1.,.66,.5),n)*(.1+.42*n*n)*m+stars(1.)*m*1.6)*W;}\n" +
    " else if(where==2){vec2 q=vec2(x-(mod(since*.034+.12,aspect+1.3)-.65),y-.47-.025*sin(t*.3))/.36;float s_=q.x;q.y-=.09*sin(t*.9+s_*2.2)*(1.-s_)*.5;float h=.21*sqrt(max(1.-s_*s_,0.))*(s_>0.?.8+.2*s_:.8-.62*s_*s_);float m=smoothstep(.02,-.02,abs(q.y)-h)*step(abs(s_),1.);\n" +
    "  vec2 a=q-vec2(-1.04,.02);m=max(m,smoothstep(1.1,.85,length(vec2((a.x+abs(a.y)*.7)/.13,a.y/.17))));a=q-vec2(.3,-.25);a=vec2(a.x*.8+a.y*.6,a.y*.8-a.x*.6);m=max(m,smoothstep(1.1,.8,length(a/vec2(.07,.2))));\n" +
    "  c=mix(c,c*.22+vec3(.0,.02,.035)+vec3(.12,.3,.34)*smoothstep(-.1,.24,q.y)*.55,m*.86*W);}\n" +
    " else if(where==3){for(int i=0;i<4;i++){float f=float(i),T=t*.16+f*.27,j=floor(T),u=fract(T)*3.2;if(u>1.)continue;vec2 a=vec2((.25+.75*h1(vec2(j,f)))*aspect,.98-.2*h1(vec2(j,f+7.))),e=normalize(vec2(-1.,-.42)),q=vec2(x,y)-a-e*u*.55;float l=dot(q,e),z=dot(q,vec2(-e.y,e.x));c+=vec3(.8,.95,1.)*exp(-z*z*3e5)*smoothstep(-.26,0.,l)*step(l,0.)*sin(3.1416*u)*W;}}\n" +
    " else if(where==4){vec2 a=vec2(x-aspect*(.22+.03*sin(t*.02)),y-.8);float n=n2(a*70.+9.),d=length(a*vec2(1.,1.18))+.006*n;c+=vec3(.95,.8,.7)*smoothstep(.052,.048,d)*(.25+.5*smoothstep(-.05,.05,a.x-.4*a.y))*(.7+.4*n)*W;a=vec2(x-aspect*.47,y-.9);c+=vec3(1.,.9,.8)*smoothstep(.013,.01,length(a))*.6*W;a=vec2(x-aspect*.6,y-.72);c+=vec3(.55,.75,1.)*(exp(-dot(a,a)*6e4)+.25*exp(-length(a)*60.))*W;}\n" + // Phobos, Deimos, and Earth as the evening star
    " else if(where==5){vec2 a=vec2(x-aspect*.3,y-.74);a=vec2(a.x*.94+a.y*.34,a.y*.94-a.x*.34);float d=length(a),R=min(.11,aspect*.13),e=length(vec2(a.x,a.y*3.6))/R;float ball=smoothstep(R,R-.004,d),ring=smoothstep(1.24,1.28,e)*smoothstep(2.3,2.24,e)*(1.-.75*smoothstep(.05,.0,abs(e-1.95)))*(.78+.22*sin(e*13.));if(a.y>0.)ring*=1.-ball;\n" +
    "  c+=(vec3(1.,.82,.5)*ball*(1.-step(0.,-a.y)*.6*ring)*(.36+.06*sin(a.y*90.))*smoothstep(-1.1,.6,(a.x+a.y)/R)+vec3(1.,.87,.64)*ring*.36)*W;}\n" +
    " return c;}\n" +
    "void main(){aw=awake;float edge=0.;for(int i=0;i<lamps;i++){float d=length((uv-lit[i].xy)*vec2(aspect,1.))+.05*(fbm(uv*vec2(aspect,1.)*3.+time*.06)-.5),q=lit[i].z;\n" +
    " aw=max(aw,smoothstep(q,q*.45-.02,d));edge+=lit[i].w*exp(-abs(d-q)*(16.+20.*(1.-lit[i].w)));}\n" +
    " vec3 c=backdrop();float g=dot(c,vec3(.3,.55,.15));c=mix(vec3(g)*vec3(.6,.68,.78)*(where==0?.42:.66),c*(1.1+.45*aw),aw);if(wonder>0.)c=marvel(c);c=meadow(c);c+=mix(pa,ps,.7)*min(edge,1.4)*.34;o=vec4(c,1.);}";
  var PAINT = HEAD + FIELD + BODY +
    "in vec2 uv;uniform sampler2D L,K,S;uniform vec4 fog;uniform float bend;uniform vec4 view;uniform float turned,U,gain,time,white;uniform int look;uniform vec3 pa,pb;out vec4 o;\n" +
    "float h1(vec2 p){uvec2 q=uvec2(ivec2(floor(p*16.+.5))+90001);q=q*1664525u+1013904223u;q.x+=q.y*1664525u;q.y+=q.x*1664525u;q^=q>>16u;q.x+=q.y*1664525u;return float((q.x^(q.x>>16u))>>8u)/16777216.;}\n" +
    "vec2 lat(vec2 u){vec2 q=turned>.5?vec2(u.y,1.-u.x):u;return view.xy+q*view.zw;}\n" +
    "float smo(vec2 p){float s=0.;for(int j=-1;j<2;j++)for(int i=-1;i<2;i++)s+=spin(p+1.2*vec2(i,j))*(i==0&&j==0?.25:i==0||j==0?.125:.0625);return s;}\n" +
    "void main(){vec2 p=lat(uv);vec2 bent=uv;float g_=0.;if(fog.a>0.||bend>0.){vec2 z=p/vec2(N),e=2.5/vec2(N);g_=textureLod(S,z,0.).r;\n" +
    " vec2 q=vec2(textureLod(S,z+vec2(e.x,0),0.).r-textureLod(S,z-vec2(e.x,0),0.).r,textureLod(S,z+vec2(0,e.y),0.).r-textureLod(S,z-vec2(0,e.y),0.).r);if(turned>.5)q=vec2(-q.y,q.x);bent+=bend*(q+.25*g_*vec2(sin(p.y*.5+time*7.),cos(p.x*.4+time*6.)));}\n" +
    " vec3 c=texture(K,bent).rgb;c+=fog.rgb*fog.a*(1.-exp(-1.6*g_));vec4 v=air(p);float edgeIn=1.;\n" +
    " vec3 l=texture(L,uv).rgb;vec3 b=textureLod(L,uv,2.).rgb*.5+textureLod(L,uv,3.5).rgb*.42+textureLod(L,uv,5.).rgb*.3;\n" +
    " if(look==0)c+=l+b*.55;\n" +
    " else if(look==1){float w=smo(p)*gain*1.5,t=1.-exp(-abs(w)*.9);c+=(w>0.?pa:pb)*(t*.75+t*t*1.4)+l*.22;}\n" +
    " else{float f=v.y/(U*U)*2.*.3333;f=clamp(f,-3.,2.);float k=f*7.;float d=fwidth(k);float line=1.-smoothstep(0.,1.5,abs(fract(k+.5)-.5)/max(d,1e-4));\n" + // isobars
    "  float m=min(abs(f)*1.5,1.);c+=(f>0.?pa:pb)*(m*.34+line*(.25+m)*.8*(1.-smoothstep(.35,.9,d)))+l*.16;}\n" +
    // The body: polished stone, lit from the upper left, its rim warm where the air pushes and cool where it pulls.
    " vec2 k=held(p);float m=0.;for(int j=-1;j<2;j++)for(int i=-1;i<2;i++)m+=textureLod(M,k+vec2(i,j)*.8/vec2(N),0.).r*(i==0&&j==0?.25:i==0||j==0?.125:.0625);float e=fwidth(m)*.75+.01;float in_=smoothstep(.46-e,.46+e,m);\n" +
    " float near=textureLod(M,k,2.5).r;\n" +
    " if(near>.004){vec2 s=3./vec2(N);\n" +
    "  #define H(o_) (textureLod(M,held(p+o_),1.5).r+textureLod(M,held(p+o_),3.).r)\n" +
    "  vec2 n=vec2(H(vec2(3,0))-H(vec2(-3,0)),H(vec2(0,3))-H(vec2(0,-3)));float nl=length(n);vec2 u=n/max(nl,1e-3);\n" +
    "  float push=(air(p-u*3.5).y*.4+air(p-u*3.5+vec2(-u.y,u.x)*2.5).y*.3+air(p-u*3.5-vec2(-u.y,u.x)*2.5).y*.3)/(U*U)*.6667;vec3 rim=(push>0.?pa:pb)*min(abs(push)*1.15+.16,1.35);\n" +
    "  if(in_>0.){float pay=textureLod(M,k,0.).g;vec3 N3=normalize(vec3(-n*1.5,1.));vec3 light=normalize(vec3(-.5,.7,.65));\n" +
    "   float dif=max(dot(N3,light),0.),spec=pow(max(dot(reflect(-light,N3),vec3(0,0,1)),0.),38.);\n" +
    "   vec3 stone=mix(vec3(.012,.018,.022)+vec3(.05,.065,.075)*dif,vec3(.62,.63,.6)*(.3+.75*dif),pay);\n" +
    "   stone=mix(stone,vec3(.97,.985,.96)*(1.15+.75*dif),white);stone+=spec*mix(.85,.4,pay)+rim*(smoothstep(.12,.95,nl)*mix(.85,.16,white));c=mix(c,stone,in_);}\n" +
    "  c+=rim*(1.-in_)*smoothstep(.02,.5,near)*smoothstep(.0,.3,near)*mix(.26,.5,textureLod(M,k,2.).g);}\n" +
    " c=1.-exp(-c*1.18);c=pow(c,vec3(.92));vec2 z=uv*2.-1.;c*=1.-.16*dot(z,z);c+=(h1(gl_FragCoord.xy+fract(time))-.5)/160.;o=vec4(c,1.);}";
  // Two dyes for the two directions of spin, silk for still air, and the light of each world.
  var LIGHT = {
    forest: { place: 0, pa: [1, 0.42, 0.44], pb: [0.3, 0.95, 0.68], pc: [0.62, 0.78, 0.7], ps: [1, 0.86, 0.5], sky: [0.012, 0.05, 0.062], limb: [0.2, 0.47, 0.4], ground: [0.004, 0.018, 0.017] },
    desert: { place: 1, pa: [1, 0.5, 0.3], pb: [0.62, 0.56, 1], pc: [0.92, 0.74, 0.62], ps: [1, 0.9, 0.62], sky: [0.022, 0.014, 0.05], limb: [0.62, 0.27, 0.16], ground: [0.034, 0.014, 0.022] },
    ocean: { place: 2, pa: [1, 0.62, 0.72], pb: [0.25, 0.9, 1], pc: [0.42, 0.74, 0.86], ps: [1, 0.93, 0.7], sky: [0.002, 0.018, 0.04], limb: [0.05, 0.34, 0.44], ground: [0.001, 0.01, 0.018] },
    arctic: { place: 3, pa: [0.86, 0.5, 1], pb: [0.34, 1, 0.74], pc: [0.68, 0.82, 1], ps: [1, 0.9, 0.66], sky: [0.006, 0.012, 0.034], limb: [0.1, 0.16, 0.3], ground: [0.02, 0.032, 0.055] },
    mars: { place: 4, pa: [1, 0.46, 0.26], pb: [0.48, 0.8, 1], pc: [0.9, 0.66, 0.52], ps: [0.62, 0.95, 1], sky: [0.05, 0.022, 0.018], limb: [0.3, 0.14, 0.09], ground: [0.03, 0.01, 0.007] },
    dawn: { place: 6, pa: [1, 0.5, 0.42], pb: [0.42, 0.86, 0.78], pc: [1, 0.84, 0.7], ps: [1, 0.9, 0.62], sky: [0.07, 0.1, 0.17], limb: [0.72, 0.4, 0.27], ground: [0.02, 0.028, 0.03] },
    titan: { place: 5, pa: [1, 0.62, 0.22], pb: [0.7, 0.55, 1], pc: [0.92, 0.74, 0.44], ps: [0.7, 1, 0.9], sky: [0.042, 0.024, 0.006], limb: [0.46, 0.25, 0.06], ground: [0.016, 0.009, 0.004] }
  };

  function program(vs, fs) {
    var p = gl.createProgram(), u = {};
    [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]].forEach(function (x) {
      var s = gl.createShader(x[0]);
      gl.shaderSource(s, x[1]); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
      gl.attachShader(p, s);
    });
    gl.bindAttribLocation(p, 0, "p"); gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
    for (var i = 0; i < gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS); i++) {
      var n = gl.getActiveUniform(p, i).name; u[n.replace("[0]", "")] = gl.getUniformLocation(p, n); // a list is called name[0]
    }
    return { p: p, u: u };
  }
  function target(w, h, inner, count, filter, levels) {
    var fb = gl.createFramebuffer(), t = [], at = [];
    gl.bindFramebuffer(gl.FRAMEBUFFER, fb);
    for (var i = 0; i < count; i++) {
      t[i] = gl.createTexture(); at[i] = gl.COLOR_ATTACHMENT0 + i;
      gl.bindTexture(gl.TEXTURE_2D, t[i]);
      gl.texStorage2D(gl.TEXTURE_2D, levels || 1, inner, w, h);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, levels ? gl.LINEAR_MIPMAP_LINEAR : filter);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, filter);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      gl.framebufferTexture2D(gl.FRAMEBUFFER, at[i], gl.TEXTURE_2D, t[i], 0);
    }
    gl.drawBuffers(at);
    if (gl.checkFramebufferStatus(gl.FRAMEBUFFER) !== gl.FRAMEBUFFER_COMPLETE) throw new Error("framebuffer");
    return { fb: fb, t: t, w: w, h: h };
  }
  function drop(x) { gl.deleteFramebuffer(x.fb); x.t.forEach(function (t) { gl.deleteTexture(t); }); }
  function bind(unit, tex) { gl.activeTexture(gl.TEXTURE0 + unit); gl.bindTexture(gl.TEXTURE_2D, tex); }
  function use(pr, to, w, h) { gl.useProgram(pr.p); gl.bindFramebuffer(gl.FRAMEBUFFER, to); gl.viewport(0, 0, w, h); return pr.u; }
  function rect() { gl.drawArrays(gl.TRIANGLES, 0, 3); }

  var PW = 512, PH = Math.max(32, Math.round((options && options.threads || 131072) / PW));
  var P = {}, flow, sums = [], push, threads, trail = null, scene = null, painted = -9, mask, f = 0, g = 0, gas, drops, a_ = 0, b_ = 0, found = 0;
  try {
    P.step = program(QUAD, STEP); P.push = program(QUAD, PUSH); P.sum = program(QUAD, SUM); P.move = program(QUAD, MOVE);
    P.thread = program(THREAD, INK); P.fade = program(QUAD, FADE); P.paint = program(QUAD, PAINT); P.scene = program(QUAD, SCENE); P.gas = program(QUAD, GAS); P.fall = program(QUAD, FALL); P.drop = program(DROP, WET);
    flow = [0, 1].map(function () { return target(NX, NY, FLOAT, 3, gl.NEAREST); });
    push = target(NX, NY, FLOAT, 1, gl.NEAREST);
    for (var w = NX, h = NY; w > 1 || h > 1;) { w = Math.ceil(w / 4); h = Math.ceil(h / 4); sums.push(target(w, h, FLOAT, 1, gl.NEAREST)); }
    threads = [0, 1].map(function () { return target(PW, PH, FLOAT, 1, gl.NEAREST); });
    gas = [0, 1].map(function () { return target(NX, NY, gl.R16F, 1, gl.LINEAR); });
    drops = [0, 1].map(function () { return target(128, 32, FLOAT, 2, gl.NEAREST); });
  } catch (e) { if (window.console) console.warn("Slipstream:", e.message); return null; }
  var tri = gl.createBuffer(), corners = gl.createVertexArray(), none = gl.createVertexArray();
  gl.bindVertexArray(corners); gl.bindBuffer(gl.ARRAY_BUFFER, tri);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
  mask = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, mask);
  gl.texStorage2D(gl.TEXTURE_2D, 6, gl.RG8, NX, NY);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  (function scatter() {
    var d = new Float32Array(PW * PH * 4);
    for (var i = 0; i < d.length; i += 4) { d[i] = 3 + Math.floor(Math.random() * (NX - 8)); d[i + 1] = Math.random(); d[i + 2] = 3 + Math.floor(Math.random() * (NY - 8)); d[i + 3] = Math.random(); }
    gl.bindTexture(gl.TEXTURE_2D, threads[0].t[0]);
    gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, PW, PH, gl.RGBA, gl.FLOAT, d);
  })();

  var me = {
    NX: NX, NY: NY, HX: HX, HY: HY, cell: CELL, worlds: WORLDS, gl: gl, precise: !!full,
    world: "forest", wind: 1, look: 0, awake: 1, petals: false, rows: 2, open: null, lit: [], lively: false, eye: 0, white: 0, source: null, free: false, taken: 0, angle: 0, omega: 0, inertia: 1, rub: 0, far: 20,
    U: 0.09, nu: 0.02, dt: 1, view: [0, 0, 1, 1], turned: false, onForce: null, onSeeds: null, lost: false
  };
  var stir = { x: 0, y: 0, u: 0, v: 0, r: 19, k: 0 };

  // The wind in lattice units: 0.09 cells a step, less where the air is so thick that a step would be too coarse.
  me.set = function (world, wind) {
    var before = me.U;
    me.world = world; me.wind = wind;
    var nu = WORLDS[world].nu;
    me.U = Math.min(0.09, 0.17 * CELL * wind / nu);
    me.dt = CELL * me.U / wind;
    me.nu = nu * me.dt / (CELL * CELL);
    if (Math.abs(before - me.U) > 1e-4) me.restart();
  };
  me.restart = function () { hush(); painted = -9; me.taken = 0; me.angle = 0; me.omega = 0; steps(1, true); };
  me.shape = function (rg) { // NX x NY pairs of bytes: solid, and whether it is the part the player was given
    gl.bindTexture(gl.TEXTURE_2D, mask); gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
    gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, NX, NY, gl.RG, gl.UNSIGNED_BYTE, rg);
    gl.generateMipmap(gl.TEXTURE_2D);
  };
  // A gust: the air round the hand is drawn along at the hand's own speed, in cells a step, up to twice the wind.
  me.stir = function (x, y, u, v, wide) {
    var q = Math.hypot(u, v), top = 0.17, k = q > top ? top / q : 1;
    stir.r = wide || 19; stir.x = x; stir.y = y; stir.u = u * k; stir.v = v * k; stir.k = Math.min(0.05, q * 0.6);
  };

  // Weather. `sky` is one place's: see SKIES in play.js. Null means still, plain air, as the puzzles need.
  me.sky = null; me.amount = 0; me.pour = { x: 0, y: 0, k: 0 }; me.whirl = [0, 0, 1, 0]; me.swell = [0, 0, 0]; me.wonder = 0; me.onDrops = null;
  function hush() { // nothing in the air
    gl.clearColor(0, 0, 0, 1); gas.forEach(function (t) { gl.bindFramebuffer(gl.FRAMEBUFFER, t.fb); gl.clear(gl.COLOR_BUFFER_BIT); });
    drops.forEach(function (t) { gl.bindFramebuffer(gl.FRAMEBUFFER, t.fb); gl.clearBufferfv(gl.COLOR, 0, [0, 0, -9, 0]); gl.clearBufferfv(gl.COLOR, 1, [0, 0, 0, 0]); });
  }
  function upward() { return me.turned ? [1, 0] : [0, 1]; }
  function weather(n) {
    var k = me.sky, u, up = upward(), q = me.pour, v = me.view;
    if (!k) return;
    gl.bindVertexArray(corners);
    if (k.lift) {
      u = use(P.gas, gas[1 - a_].fb, NX, NY); bind(4, gas[a_].t[0]); bind(2, flow[f].t[2]); bind(3, mask);
      gl.uniform1i(u.S, 4); gl.uniform1i(u.C, 2); gl.uniform1i(u.M, 3); turn(u, me.angle);
      gl.uniform1f(u.dt, n); gl.uniform1f(u.fade, Math.exp(-n / 5200)); gl.uniform4f(u.pour, q.x, q.y, k.wide || 15, q.k * (1 - Math.exp(-n / 260)));
      rect(); a_ = 1 - a_;
    }
    u = use(P.fall, drops[1 - b_].fb, 128, 32); bind(0, drops[b_].t[0]); bind(1, drops[b_].t[1]); bind(2, flow[f].t[2]); bind(3, mask);
    gl.uniform1i(u.T, 0); gl.uniform1i(u.V, 1); gl.uniform1i(u.C, 2); gl.uniform1i(u.M, 3); turn(u, me.angle);
    gl.uniform1f(u.dt, n); gl.uniform1f(u.seed, me.taken % 9973 + 0.5); gl.uniform1f(u.tau, k.tau); gl.uniform1f(u.beta, k.beta || 0);
    gl.uniform2f(u.drop, up[0] * k.rise, up[1] * k.rise);
    // Where it comes from: the top of the picture, the bottom, or upwind.
    var top = v[0] + v[2] - 2, e = k.from === "wind" ? [6, 8, 6, NY - 8] : me.turned ? (k.from === "top" ? [Math.min(top, NX - 8), 6, Math.min(top, NX - 8), NY - 6] : [6, 6, 6, NY - 6]) : k.from === "top" ? [4, NY - 5, NX - 60, NY - 5] : [4, 5, NX - 60, 5];
    gl.uniform4f(u.edge, e[0], e[1], e[2], e[3]); gl.uniform1f(u.amount, me.amount * k.thick * n / 16); gl.uniform4f(u.pour, q.x, q.y, k.wide || 15, k.dry ? 0 : q.k * (k.pours || 0.012) * n / 16);
    rect(); b_ = 1 - b_;
    if (me.onDrops && q.k > 0) ask(drops[b_].fb, 128, 8, me.onDrops, gl.COLOR_ATTACHMENT0, 0, 16);
  }
  function lattice(u) {
    gl.uniform1i(u.A, 0); gl.uniform1i(u.B, 1); gl.uniform1i(u.C, 2); gl.uniform1i(u.M, 3);
    bind(3, mask); gl.uniform1f(u.om, me.free ? me.omega : 0);
  }
  function turn(u, a) { gl.uniform2f(u.turn, a ? Math.cos(a) : 1, a ? Math.sin(a) : 0); }
  function steps(n, init) {
    gl.disable(gl.BLEND); gl.bindVertexArray(corners);
    var u = use(P.step, flow[0].fb, NX, NY);
    lattice(u);
    gl.uniform1f(u.U, me.U); gl.uniform1f(u.tau, 0.5 + 3 * me.nu); gl.uniform1i(u.init, init ? 1 : 0);
    gl.uniform4f(u.stir, stir.x, stir.y, stir.u, stir.v); gl.uniform2f(u.reach, stir.r, stir.k);
    var sky = init ? null : me.sky, w = me.whirl, up = upward(); bind(4, gas[a_].t[0]); gl.uniform1i(u.S, 4); gl.uniform2f(u.up, up[0], up[1]);
    gl.uniform1f(u.lift, sky && sky.lift ? sky.lift : 0); gl.uniform4f(u.whirl, w[0], w[1], w[2], sky ? w[3] : 0); gl.uniform4f(u.swell, sky ? me.swell[0] : 0, me.swell[1], me.swell[2], 0);
    for (var k = 0; k < n; k++) {
      if (me.free) me.angle += me.omega;
      turn(u, me.angle);
      gl.bindFramebuffer(gl.FRAMEBUFFER, flow[1 - f].fb);
      for (var i = 0; i < 3; i++) bind(i, flow[f].t[i]);
      rect(); f = 1 - f;
    }
    if (!init) me.taken += n;
  }

  // Reading back without waiting: the numbers arrive a frame or two later, each with the step it belongs to.
  var waiting = [];
  function ask(fb, w, h, then, attachment, x0, y0) {
    if (waiting.length > 8) return;
    var b = gl.createBuffer(), stamp = me.taken;
    gl.bindFramebuffer(gl.FRAMEBUFFER, fb); gl.readBuffer(attachment || gl.COLOR_ATTACHMENT0);
    gl.bindBuffer(gl.PIXEL_PACK_BUFFER, b); gl.bufferData(gl.PIXEL_PACK_BUFFER, w * h * 16, gl.STREAM_READ);
    gl.readPixels(x0 || 0, y0 || 0, w, h, gl.RGBA, gl.FLOAT, 0);
    gl.bindBuffer(gl.PIXEL_PACK_BUFFER, null);
    waiting.push({ b: b, s: gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE, 0), n: w * h * 4, then: then, at: stamp });
  }
  function collect() {
    while (waiting.length) {
      var x = waiting[0], s = gl.clientWaitSync(x.s, 0, 0);
      if (s === gl.TIMEOUT_EXPIRED) return;
      waiting.shift(); gl.deleteSync(x.s);
      var d = new Float32Array(x.n);
      gl.bindBuffer(gl.PIXEL_PACK_BUFFER, x.b); gl.getBufferSubData(gl.PIXEL_PACK_BUFFER, 0, d); gl.bindBuffer(gl.PIXEL_PACK_BUFFER, null);
      gl.deleteBuffer(x.b);
      if (x.at <= me.taken) x.then(d, x.at);
    }
  }
  function weigh() {
    var u = use(P.push, push.fb, NX, NY), from = push;
    lattice(u); turn(u, me.angle);
    for (var i = 0; i < 3; i++) bind(i, flow[f].t[i]);
    rect();
    sums.forEach(function (to) {
      var v = use(P.sum, to.fb, to.w, to.h);
      bind(0, from.t[0]); gl.uniform1i(v.T, 0); gl.uniform2i(v.size, from.w, from.h);
      rect(); from = to;
    });
    ask(from.fb, 1, 1, function (d, at) {
      if (d[0] !== d[0] || Math.abs(d[0]) > 1e3) { me.restart(); return; }
      if (me.onForce) me.onForce(d[0], d[1], d[2], at);
    });
  }
  // The wind inside a box of the lattice, as a share of the free wind (the shelter level).
  me.probe = function (x, y, w, h, then) {
    ask(flow[f].fb, w, h, function (d) {
      var s = 0;
      for (var i = 0; i < d.length; i += 4) s += Math.sqrt(d[i + 2] * d[i + 2] + d[i + 3] * d[i + 3]);
      then(s / (w * h) / me.U);
    }, gl.COLOR_ATTACHMENT2, x, y);
  };
  // The turning body: its spin changes by the moment the air was measured to give it.
  me.torque = function (t, n) {
    if (!me.free) return;
    me.omega += n * (t - me.rub * me.omega) / me.inertia;
    var top = 0.17 / me.far;
    me.omega = Math.max(-top, Math.min(top, me.omega));
  };

  function carry(n) {
    var u = use(P.move, threads[1 - g].fb, PW, PH), s = me.source;
    bind(0, threads[g].t[0]); bind(2, flow[f].t[2]); bind(3, mask);
    gl.uniform1i(u.T, 0); gl.uniform1i(u.C, 2); gl.uniform1i(u.M, 3); turn(u, me.angle);
    gl.uniform1f(u.dt, n); gl.uniform1f(u.seed, me.taken % 9973 + 0.5); gl.uniform1i(u.seeds, s ? me.rows : 0);
    if (s) gl.uniform4f(u.source, s.x, s.y, s.r, me.U * n);
    gl.uniform1i(u.opened, me.open ? Math.min(8, me.open.length / 2) : -1);
    if (me.open && me.open.length) gl.uniform2fv(u.open, new Float32Array(me.open.slice(0, 16)));
    rect(); g = 1 - g;
    if (s && me.onSeeds) ask(threads[g].fb, PW, me.rows, me.onSeeds);
  }
  me.size = function () {
    var r = canvas.getBoundingClientRect(), dpr = Math.min(window.devicePixelRatio || 1, me.sharp || 2);
    var w = Math.max(2, Math.round(r.width * dpr)), h = Math.max(2, Math.round(r.height * dpr));
    if (canvas.width === w && canvas.height === h && trail) return;
    canvas.width = w; canvas.height = h;
    me.turned = w / h < 0.8;
    var ar = me.turned ? h / w : w / h, sy = Math.min(NY - 24, (NX - 28) / ar), sx = sy * ar;
    me.view = [Math.max(10, Math.min(NX - 18 - sx, HX - sx * 0.33)), HY - sy / 2, sx, sy];
    var k = Math.min(1, 1500 / Math.max(w, h));
    if (trail) { drop(trail); drop(scene); }
    scene = target(Math.max(2, w >> 1), Math.max(2, h >> 1), gl.RGBA16F, 1, gl.LINEAR); painted = -9;
    trail = target(Math.round(w * k), Math.round(h * k), gl.RGBA16F, 1, gl.LINEAR, 6);
    gl.clearColor(0, 0, 0, 1); gl.clear(gl.COLOR_BUFFER_BIT);
  };
  function colours(u, l) { ["pa", "pb", "pc", "ps", "sky", "ground", "limb"].forEach(function (n) { if (u[n]) gl.uniform3fv(u[n], l[n]); }); }
  function seen(u) { gl.uniform4fv(u.view, me.view); gl.uniform1f(u.turned, me.turned ? 1 : 0); }
  function lamp(u) { gl.uniform1i(u.opened, me.open ? Math.min(8, me.open.length / 2) : 0); if (me.open && me.open.length) gl.uniform2fv(u.open, new Float32Array(me.open.slice(0, 16))); }
  function silk(n) {
    gl.bindVertexArray(corners); gl.enable(gl.BLEND);
    use(P.fade, trail.fb, trail.w, trail.h);
    gl.blendColor(0, 0, 0, Math.pow(0.93, me.beat || 1)); gl.blendFunc(gl.ZERO, gl.CONSTANT_ALPHA); rect();
    gl.blendFunc(gl.ONE, gl.ONE); gl.bindVertexArray(none);
    var u = use(P.thread, trail.fb, trail.w, trail.h), l = LIGHT[me.world];
    bind(0, threads[g].t[0]); bind(2, flow[f].t[2]);
    gl.uniform1i(u.T, 0); gl.uniform1i(u.C, 2); seen(u); colours(u, l);
    gl.uniform1f(u.len, n * 1.5); gl.uniform1f(u.U, me.U); gl.uniform1f(u.gain, 7 / me.U);
    gl.uniform1i(u.seeds, me.source ? me.rows : 0);
    // The same light whatever the size of the screen: more pixels, more light a thread.
    gl.uniform1f(u.glow, 0.05 * Math.min(me.beat || 1, 2.5) * Math.sqrt(trail.w * trail.h / 1e6) * Math.sqrt(131072 / (PW * PH)));
    lamp(u); gl.uniform1f(u.petal, me.petals ? -1 : 0); gl.uniform1f(u.dots, 0); gl.drawArrays(gl.LINES, 0, PW * PH * 2);
    if (me.source && !me.petals) { gl.uniform1f(u.dots, Math.max(3, trail.w / 330)); gl.drawArrays(gl.POINTS, 0, PW * me.rows); }
    gl.disable(gl.BLEND);
    bind(0, trail.t[0]); gl.generateMipmap(gl.TEXTURE_2D);
  }
  function paint(time) {
    var l = LIGHT[me.world], u;
    gl.bindVertexArray(corners); gl.disable(gl.BLEND);
    if (Math.abs(time - painted) > (me.lively ? 0.03 : 0.1)) {
      painted = time;
      u = use(P.scene, scene.fb, scene.w, scene.h); colours(u, l);
      gl.uniform1f(u.time, time % 1000); gl.uniform1f(u.aspect, canvas.width / canvas.height); gl.uniform1i(u.where, l.place); gl.uniform1f(u.awake, me.awake); gl.uniform1f(u.eye, me.eye); gl.uniform1f(u.wonder, me.wonder); if (!me.wonder) found = time; gl.uniform1f(u.since, time - found);
      gl.uniform1i(u.lamps, me.lit.length / 4); if (me.lit.length) gl.uniform4fv(u.lit, new Float32Array(me.lit));
      rect();
    }
    u = use(P.paint, null, canvas.width, canvas.height); bind(1, scene.t[0]); gl.uniform1i(u.K, 1);
    bind(0, trail.t[0]); bind(2, flow[f].t[2]); bind(3, mask);
    gl.uniform1i(u.L, 0); gl.uniform1i(u.C, 2); gl.uniform1i(u.M, 3); seen(u); turn(u, me.angle); colours(u, l);
    gl.uniform1f(u.U, me.U); gl.uniform1f(u.gain, 7 / me.U); gl.uniform1f(u.time, time % 1000);
    gl.uniform1i(u.look, me.look); gl.uniform1f(u.white, me.white);
    var k = me.sky, z = k && k.lift ? k.fog : [0, 0, 0, 0]; bind(4, gas[a_].t[0]); gl.uniform1i(u.S, 4); gl.uniform4fv(u.fog, z); gl.uniform1f(u.bend, k && k.bend || 0);
    rect();
    if (k) {
      gl.enable(gl.BLEND); gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ZERO, gl.ONE); gl.bindVertexArray(none);
      u = use(P.drop, null, canvas.width, canvas.height); bind(0, drops[b_].t[0]); bind(1, drops[b_].t[1]); gl.uniform1i(u.T, 0); gl.uniform1i(u.V, 1); seen(u);
      gl.uniform1f(u.dots, Math.max(3, k.size * Math.sqrt(canvas.width * canvas.height) / 900)); gl.uniform4fv(u.tint, k.tint); gl.uniform1i(u.kind, k.kind);
      gl.drawArrays(gl.POINTS, 0, 4096); gl.disable(gl.BLEND);
    }
    if (me.source && me.petals) {
      gl.enable(gl.BLEND); gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ZERO, gl.ONE); gl.bindVertexArray(none);
      u = use(P.thread, null, canvas.width, canvas.height); bind(0, threads[g].t[0]); bind(2, flow[f].t[2]);
      gl.uniform1i(u.T, 0); gl.uniform1i(u.C, 2); seen(u); colours(u, l); gl.uniform1f(u.U, me.U); gl.uniform1f(u.gain, 7 / me.U); gl.uniform1f(u.petal, 1);
      gl.uniform1i(u.seeds, me.rows); gl.uniform1f(u.dots, Math.max(7, Math.sqrt(canvas.width * canvas.height) / 62)); gl.drawArrays(gl.POINTS, 0, PW * me.rows);
      gl.disable(gl.BLEND);
    }
  }
  me.frame = function (n, time) {
    me.size(); collect();
    if (n > 0) { steps(n); weigh(); weather(n); carry(n); silk(n); stir.k *= Math.pow(0.8, me.beat || 1); }
    paint(time);
  };
  me.gather = function () { // lay the seeds out along the stream they will arrive in
    var n = PW * me.rows, d = new Float32Array(n * 4), s = me.source;
    for (var i = 0; i < n; i++) { var x = s.x + Math.random() * (NX - s.x - 20), y = s.y + (Math.random() * 2 - 1) * s.r; d.set(me.open && i >= PW ? [NX - 2, 0, 1, 0] : [Math.floor(x), x % 1, Math.floor(y), y % 1], i * 4); }
    gl.bindTexture(gl.TEXTURE_2D, threads[g].t[0]); gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, PW, me.rows, gl.RGBA, gl.FLOAT, d);
  };
  me.gas = function () { // for the checks: the most gas in any cell, all of it, and where its middle is
    var d = new Float32Array(NX * NY * 4), m = 0, t = 0, y = 0, v = -1, e = new Float32Array(NX * NY * 4);
    gl.bindFramebuffer(gl.FRAMEBUFFER, gas[a_].fb); gl.readBuffer(gl.COLOR_ATTACHMENT0); gl.readPixels(0, 0, NX, NY, gl.RGBA, gl.FLOAT, d);
    gl.bindFramebuffer(gl.FRAMEBUFFER, flow[f].fb); gl.readBuffer(gl.COLOR_ATTACHMENT2); gl.readPixels(0, 0, NX, NY, gl.RGBA, gl.FLOAT, e);
    for (var i = 0, w = 0; i < d.length; i += 4) { m = Math.max(m, d[i]); t += d[i]; y += d[i] * Math.floor(i / 4 / NX); w += d[i] * e[i + 3]; }
    return { most: m, total: t, height: t ? y / t : 0, climb: t ? w / t / me.U : 0, error: gl.getError() };
  };
  me.lights = LIGHT;
  me.light = function () { return LIGHT[me.world]; };
  me.toScreen = function (x, y) {
    var a = (x - me.view[0]) / me.view[2], b = (y - me.view[1]) / me.view[3];
    return me.turned ? [1 - b, 1 - a] : [a, 1 - b];
  };
  me.toLattice = function (a, b) { // fractions of the canvas from its top left
    var u = me.turned ? 1 - b : a, v = me.turned ? 1 - a : 1 - b;
    return [me.view[0] + u * me.view[2], me.view[1] + v * me.view[3]];
  };
  canvas.addEventListener("webglcontextlost", function (e) { e.preventDefault(); me.lost = true; });
  me.set("forest", 1); steps(1, true);
  return me;
};
