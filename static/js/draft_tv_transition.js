// The selected pack and possible pulls converge on the actual idle logo.
// Keep the timeline seekable so the motion preview uses the same choreography.
window.createDraftTransition = function (stage, logo) {
  "use strict";
  const shell = stage.closest("#chaosDraftSpinner");
  const fold = stage.querySelector(".rc-fold");
  const cards = [...stage.querySelectorAll(".rc-pull")];
  const canvas = document.createElement("canvas");
  canvas.className = "rc-trails";
  canvas.setAttribute("aria-hidden", "true");
  const ctx = canvas.getContext("2d");
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const duration = 1100;
  const fadeDuration = 230;
  const pi = Math.PI, sin = Math.sin, cos = Math.cos;
  const clamp = x => Math.min(1, Math.max(0, x));
  const phase = (ms, a, b) => clamp((ms - a) / (b - a));
  const smooth = p => p*p*(3-2*p);
  const out = p => 1 - (1-p)**3;
  const lerp = (a,b,p) => a + (b-a)*p;
  const end = {};
  const wrapper = {start:95, finish:610, lift:80};
  let origins, scale, fromHeight, toHeight, pixelScale;

  // A short desktop stage is wider than the TV. Scale both axes by height
  // and measure the real targets, including the cards below a phone's stage.
  function measure() {
    if (shell) shell.style.height = "";
    fold.style.transform = logo.style.transform = "";
    for (const el of cards) el.style.transform = "";
    const box = stage.getBoundingClientRect();
    scale = box.height / 900;
    const center = rect => ({
      x:(rect.x+rect.width/2-box.x)/scale,
      y:(rect.y+rect.height/2-box.y)/scale
    });
    const mark = logo.getBoundingClientRect();
    Object.assign(end,center(mark),{radius:mark.height*.45/scale});
    Object.assign(wrapper,center(fold.querySelector(".rc-hero").getBoundingClientRect()));
    fold.style.transformOrigin = wrapper.x*scale+"px "+wrapper.y*scale+"px";
    origins = cards.map((el,i) => {
      const art = el.querySelector(".rc-stack, .rc-card").getBoundingClientRect();
      el.style.transformOrigin = "50% " + (art.y+art.height/2-el.getBoundingClientRect().top) + "px";
      return {...center(art),start:i ? 5 : 58,finish:i ? 471 : 544,lift:i ? -99 : 123};
    });
    if (shell) {
      fromHeight = shell.getBoundingClientRect().height;
      toHeight = shell.querySelector(".chaos-draft-spinner-window").getBoundingClientRect().height;
    }
    // Include the extra row below the picture on phones, and keep circular
    // effects circular even when the idle screen is taller than the result.
    const height = Math.max(box.height, fromHeight || 0, toHeight || 0);
    canvas.style.height = height+"px";
    canvas.width = Math.min(1280,Math.round(box.width*devicePixelRatio));
    canvas.height = Math.round(canvas.width*height/box.width);
    pixelScale = scale*canvas.width/box.width;
    ctx.setTransform(pixelScale,0,0,pixelScale,0,0);
  }

  function path(origin, ms) {
    const p = phase(ms, origin.start, origin.finish);
    const u = p*p*(2-p);
    return {p, u,
      x:lerp(origin.x,end.x,u) + (origin.x < end.x ? -22 : 17)*sin(2*pi*p),
      y:lerp(origin.y,end.y,u) - origin.lift*sin(pi*p)};
  }

  function glow(x,y,r,color,alpha) {
    if (alpha <= 0) return;
    const grad = ctx.createRadialGradient(x,y,0,x,y,r);
    grad.addColorStop(0,color);
    grad.addColorStop(1,"transparent");
    ctx.globalAlpha = alpha;
    ctx.fillStyle = grad;
    ctx.fillRect(x-r,y-r,2*r,2*r);
  }

  function ring(x,y,r,angle,length,color,alpha,weight) {
    if (alpha <= 0 || r <= 0) return;
    ctx.globalAlpha = alpha;
    ctx.beginPath();
    ctx.strokeStyle = color;
    ctx.lineWidth = weight;
    ctx.arc(x,y,r,angle-length,angle);
    ctx.stroke();
  }

  function drawLight(ms) {
    ctx.clearRect(0,0,canvas.width/pixelScale,canvas.height/pixelScale);
    if (ms <= 0 || ms >= duration || reduced.matches) return;
    ctx.globalCompositeOperation = "lighter";
    const charge = smooth(phase(ms,80,410)) * (1-smooth(phase(ms,580,860)));
    const travel = smooth(phase(ms,130,635));
    const x = lerp(wrapper.x,end.x,travel), y = lerp(wrapper.y,end.y,travel);
    const radius = lerp(353,end.radius,travel) - sin(travel*pi)*24;
    const spin = travel*3.75 + ms*.0016;
    // Carry the gold edge of the pack halo over to the orbit of the idle logo.
    for (let i=0; i<3; i++) {
      const angle = spin + i*2*pi/3;
      const r = radius + (i-1)*14;
      ring(x,y,r,angle,pi*1.6,"#fff2ae",charge*.33,1.1);
      ring(x,y,r,angle,1.06,"#ffeda7",charge*.84,2.4);
      glow(x+r*cos(angle), y+r*sin(angle), 26,"#ffe8a3",charge*.92);
    }
    // Each card leaves a tapered ribbon along its own flight path.
    for (const origin of [...origins,wrapper]) {
      const color = origin === origins[0] ? "#ffdd84" : "#76efff";
      const trail = smooth(phase(ms,origin.start+90,origin.start+305)) *
        (1-smooth(phase(ms,origin.finish,origin.finish+145)));
      if (!trail) continue;
      let prev = path(origin,ms);
      for (let i=1; i<=21; i++) {
        const point = path(origin,ms-i*10);
        const k = 1-i/22;
        ctx.globalAlpha = trail*k*.86;
        ctx.lineWidth = 4*k;
        ctx.strokeStyle = color;
        ctx.beginPath();
        ctx.moveTo(prev.x,prev.y);
        ctx.lineTo(point.x,point.y);
        ctx.stroke();
        glow(point.x,point.y,47*k,color,trail*k*.19);
        prev = point;
      }
    }
    const peak = smooth(phase(ms,410,586)) * (1-out(phase(ms,605,885)));
    glow(end.x,end.y,370,"#00c6ff",peak*.78);
    glow(end.x,end.y,165,"#fff5c2",peak);
    ctx.save();
    ctx.translate(end.x,end.y);
    ctx.scale(1,.035);
    glow(0,0,495,"#fffbd9",peak*.9);
    ctx.restore();
    const burst = phase(ms,560,duration);
    if (burst <= 0) return;
    const wave = out(burst);
    ring(end.x,end.y,42+330*wave,0,2*pi,"#abfaff",(1-burst)**3,2);
    for (let i=0;i<66;i++) {
      const angle = i*2.39996 + wave*.25;
      const distance = (160+((i*79)%320))*wave;
      const a = 1 - smooth(phase(burst,.08,.67+(i%4)*.11));
      if (!a) continue;
      const px = end.x + cos(angle)*distance, py = end.y + sin(angle)*distance;
      const color = i%3 ? "#99efff" : "#ffde8e";
      const w = 1.15+(i%5)*.42;
      ctx.globalAlpha = a;
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.arc(px,py,w,0,pi*2);
      ctx.fill();
      glow(px,py,5*w,color,a*.58);
    }
  }

  function render(ms) {
    const still = reduced.matches;
    const fade = smooth(still ? clamp(ms/fadeDuration) : phase(ms,65,590));
    const scene = 1-fade;
    const copy = still ? scene : 1-smooth(phase(ms,0,213));
    stage.style.setProperty("--scene",scene);
    stage.style.setProperty("--copy",copy);
    stage.style.setProperty("--drop",still ? "0px" : (1-copy)*37*scale+"px");
    if (shell && Math.abs(toHeight-fromHeight) > .5) {
      const slide = still ? fade : smooth(phase(ms,245,675));
      shell.style.height = lerp(fromHeight,toHeight,slide)+"px";
    }
    cards.forEach((el,i) => {
      const origin = origins[i];
      const {x,y,u,p} = path(origin, ms);
      const turn = (i ? -1 : 1);
      const size = 1 + .046*sin(p*pi*2) - .91*u;
      el.style.opacity = still ? scene : 1-smooth(phase(p,.78,1));
      el.style.transform = still ? "none" :
        "translate("+(x-origin.x)*scale+"px,"+(y-origin.y)*scale+"px) "+
        "perspective("+1056*scale+"px) rotateZ("+turn*(38*u-10*sin(p*pi))+"deg) "+
        "rotateY("+turn*79*u+"deg) scale("+size+")";
    });
    const {x,y,p,u} = path(wrapper,ms);
    fold.style.opacity = still ? scene : 1-smooth(phase(p,.82,1));
    fold.style.transform = still ? "none" :
      "translate("+(x-wrapper.x)*scale+"px,"+(y-wrapper.y)*scale+"px) "+
      "rotateZ("+(10*sin(p*pi)-24*u)+"deg) rotateY("+-82*u+"deg) "+
      "scale("+(1+.055*sin(2*pi*p)-.92*u)+")";
    fold.style.setProperty("--gleam",still ? 0 : .76*sin(pi*p));
    fold.style.setProperty("--sweep",(p*234-117)+"%");
    const arrive = phase(ms,535,1070);
    const size = .12 + .88*out(arrive) + .096*sin(pi*arrive)**2;
    logo.style.opacity = still ? fade : smooth(phase(ms,530,700));
    logo.style.transform = still ? "none" :
      "scale("+size+") rotate("+(-46*(1-out(arrive)))+"deg)";
    drawLight(ms);
  }

  function destroy() {
    canvas.remove();
    stage.classList.remove("returning");
    for (const name of ["--scene","--copy","--drop"]) stage.style.removeProperty(name);
    fold.removeAttribute("style");
    logo.style.opacity = logo.style.transform = "";
    if (shell) {
      shell.classList.remove("returning");
      shell.style.height = "";
    }
  }

  stage.classList.add("returning");
  shell?.classList.add("returning");
  stage.append(canvas);
  measure();
  return {
    get duration() { return reduced.matches ? fadeDuration : duration; },
    measure, render, destroy
  };
};
