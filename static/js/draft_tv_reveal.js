// The viewer only animates the controller's result. No picks are made here.
window.createDraftReveal = function (stage, sound) {
  "use strict";
  const one = selector => stage.querySelector(selector);
  const rail = one('.rc-dial'), hero = one('.rc-hero');
  const face = one('.rc-face'), prism = one('.rc-prism'), shine = one('.rc-lustre');
  const heading = one('h2'), caption = one('.rc-caption'), label = one('.rc-kicker span');
  const highlights = one('.rc-highlights');
  const g = one('.rc-land').getContext('2d'), fx = one('.rc-fx').getContext('2d');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const fallback = stage.dataset.fallback;
  const pi = Math.PI, turn = 2 * pi, sin = Math.sin, cos = Math.cos;
  const clamp = x => Math.max(0, Math.min(1, x));
  const ease = x => 1 - (1 - clamp(x)) ** 3;
  const palettes = {
    neon: ['#6cffff', '#ff41c0', '#172561'],
    fire: ['#ffdc8f', '#ff4b15', '#58100b'],
    glass: ['#ffedac', '#55e2ff', '#103353']
  };
  const cards = Array.from({length: 9}, () => {
    const el = document.createElement('div');
    el.className = 'rc-pack';
    const img = new Image();
    img.alt = '';
    img.onerror = () => { if (img.getAttribute('src') !== fallback) img.src = fallback; };
    el.append(img);
    rail.append(el);
    return el;
  });
  let style, palette, sky, t, frame, width, height, sceneWidth, active, lastPaint = 0;

  function identity(state) {
    const byId = id => one("#" + id);
    byId("tvLabel").textContent = state.campaignMode ? "Current player" : "Basic";
    byId("tvName").textContent = state.campaignMode ? state.player || "No Player Selected" : "Chaos Draft";
    byId("tvDraft").parentElement.hidden = !state.campaignMode;
    byId("tvDraft").hidden = !state.draft;
    byId("tvDraft").textContent = state.draft.replace(/^Draft\s+/i, "");
    const portrait = byId("tvPortrait");
    portrait.hidden = !state.campaignMode;
    const image = portrait.querySelector("img");
    const initial = portrait.querySelector("span");
    initial.textContent = state.player.slice(0, 1).toUpperCase() || "?";
    image.hidden = !state.portrait;
    initial.hidden = !image.hidden;
    image.onerror = () => { image.hidden = true; initial.hidden = false; };
    if (state.portrait) image.src = state.portrait;
  }

  function gradient(ctx,x,y,x2,y2,stops) {
    const c=ctx.createLinearGradient(x,y,x2,y2);
    stops.forEach(([p,v])=>c.addColorStop(p,v));
    return c;
  }
  function wash(ctx,x,y,r,c,a) {
    if(a<=0) return;
    const f=ctx.createRadialGradient(x,y,0,x,y,r);
    f.addColorStop(0,c); f.addColorStop(1,c+'00');
    ctx.globalAlpha=clamp(a); ctx.fillStyle=f;
    ctx.fillRect(x-r,y-r,2*r,2*r);
    ctx.globalAlpha=1;
  }
  function line(ctx,x,y,xx,yy,color,width=1) {
    ctx.beginPath(); ctx.moveTo(x,y); ctx.lineTo(xx,yy);
    ctx.strokeStyle=color; ctx.lineWidth=width; ctx.stroke();
  }
  function glint(ctx,x,y,s,color,alpha) {
    ctx.save();ctx.translate(x,y);ctx.globalAlpha=clamp(alpha);
    ctx.fillStyle=color;
    ctx.beginPath();
    ctx.moveTo(-s,0); ctx.quadraticCurveTo(-1,-1,0,-s*.72);
    ctx.quadraticCurveTo(1,-1,s,0);ctx.quadraticCurveTo(1,1,0,s*.72);
    ctx.quadraticCurveTo(-1,1,-s,0);ctx.fill();ctx.restore();
  }
  function ring(ctx,x,y,r,color,opacity,width=1,angle=0,arc=turn) {
    if (r<=0) return;
    ctx.globalAlpha=clamp(opacity);ctx.strokeStyle=color;ctx.lineWidth=width;
    ctx.beginPath();ctx.arc(x,y,r,angle,angle+arc);ctx.stroke();ctx.globalAlpha=1;
  }


  function size() {
    const bounds = stage.getBoundingClientRect();
    width = bounds.width || 1600;
    height = bounds.height || 900;
    // Keep 900 units of height. The shorter desktop layout shows more scene
    // on each side, with the same scale for circles, artwork and pack motion.
    sceneWidth = 900 * width / height;
    // Keep canvas work bounded even when the TV reports a 4K viewport.
    const w = Math.max(2, Math.min(1280, Math.round(width * (devicePixelRatio || 1))));
    const h = Math.max(1, Math.round(w * height / width));
    for (const ctx of [g, fx]) {
      ctx.canvas.width = w;
      ctx.canvas.height = h;
      ctx.setTransform(w / sceneWidth, 0, 0, h / 900, 0, 0);
    }
  }

  // Prefer the dominant wrapper color for sets outside the three preview editions.
  function styleFor(img, code, effect) {
    if (effect === 'jackpot') return 'glass';
    if (effect === 'badpack') return 'fire';
    if (code === 'NEO') return 'neon';
    if (code === 'HOU') return 'fire';
    if (code === 'DMU') return 'glass';
    if (!img.naturalWidth) return 'neon';
    try {
      const sample = document.createElement('canvas');
      sample.width = sample.height = 1;
      const ctx = sample.getContext('2d');
      ctx.drawImage(img, 0, 0, 1, 1);
      const [r, g, b] = ctx.getImageData(0, 0, 1, 1).data;
      if (r > g * 1.2 && r > b * 1.1) return 'fire';
      return b > g * 1.08 ? 'neon' : 'glass';
    } catch (_) {
      return 'neon';
    }
  }

  // View the middle of the actual wrapper, below the logo and above the set name.
  // Coordinates are relative to the 400 x 694 reference size.
  function backdrop(img, code) {
    const [a, b, base] = palette;
    const [sy, sh, px, py] = ({
      NEO: [196, 278, 162, 253], HOU: [189, 254, 215, 265], DMU: [176, 291, 166, 230]
    })[code] || [195, 268, 200, 266];
    const bg = document.createElement('canvas');
    bg.width = 1600;
    bg.height = 900;
    const ctx = bg.getContext('2d');
    ctx.fillStyle = '#080a13';
    ctx.fillRect(0, 0, 1600, 900);
    if (img.naturalWidth && code !== '_FALLBACK') {
      const sx = img.naturalWidth / 400, fy = img.naturalHeight / 694;
      const scale = 868 / sh, dx = 405 - (px - 16) * scale, dy = 337 - (py - sy) * scale;
      ctx.drawImage(img, 16*sx, sy*fy, 368*sx, sh*fy, dx, dy, 368*scale, 868);
      ctx.fillStyle = gradient(ctx, 0, 0, 0, 900, [
        [0,'#050713'], [Math.max(.02,dy/900),'#050713'], [(dy+86)/900,'#05071313'],
        [.52,'#06071911'], [.75,'#050714b8'], [1,'#040610']
      ]);
      ctx.fillRect(0, 0, 1600, 900);
      ctx.fillStyle = gradient(ctx, 0, 0, 950, 0, [
        [0,'#06081866'], [.35,'#06081800'], [.56,'#07081222'], [.85,'#070812e6'], [1,'#080a13']
      ]);
      ctx.fillRect(0, 0, 1600, 900);
    }
    ctx.fillStyle = gradient(ctx, 620, 0, 1600, 0, [[0,base+'00'],[.38,base+'ee'],[.96,base+'55']]);
    ctx.fillRect(590, 0, 1010, 900);
    wash(ctx, 1160, 430, 810, base, .8);
    wash(ctx, 1190, 440, 590, b, .58);
    wash(ctx, 1060, 334, 415, a, .8);
    return bg;
  }

  function selectArt(img, state) {
    const code = img.src.split('/').slice(-2)[0].toUpperCase();
    style = styleFor(img, code, state.effect);
    palette = palettes[style];
    stage.style.setProperty('--glow', palette[0]);
    // Local previews cannot load file:// images as CSS masks in Chromium.
    const mask = location.protocol === 'file:' ? 'none' : 'url(' + JSON.stringify(img.src) + ')';
    face.style.maskImage = mask;
    face.style.webkitMaskImage = mask;
    hero.querySelector('img').src = img.src;
    sky = backdrop(img, code);
  }

  function fitTitle() {
    // Measure at the layout's preferred size so short names keep their full size.
    heading.style.fontSize = '';
    const space = heading.clientWidth;
    const text = heading.scrollWidth;
    if (space && text > space) {
      const size = parseFloat(getComputedStyle(heading).fontSize);
      heading.style.fontSize = size * (space - 1) / text + 'px';
    }
  }

  function title(name) {
    heading.textContent = name;
    fitTitle();
  }

  function pullArt(card) {
    const art = document.createElement('div');
    art.className = 'rc-card';
    const image = new Image();
    image.alt = card.rarity ? card.name + ' (' + card.rarity + ')' : card.name;
    image.onerror = () => { art.textContent = 'Image unavailable'; };
    image.src = '/chaos-card-image-preview/' + encodeURIComponent(card.uuid);
    art.append(image);
    if (card.foilEffect) {
      window.DeckadenceCardEffects.attach(art, {finish:card.foilEffect});
    }
    return art;
  }

  function possiblePull(card, front) {
    const item = document.createElement('div');
    item.className = 'rc-pull';
    const value = card.kind === 'value';
    const tag = document.createElement('strong');
    tag.textContent = value ? 'Most Valuable' : 'Best Low Rarity';
    item.append(tag);
    if (front) {
      const stack = document.createElement('div');
      stack.className = 'rc-stack';
      stack.append(pullArt(card), pullArt(front));
      item.classList.add('rc-pair');
      item.append(stack);
    } else {
      item.append(pullArt(card));
    }
    if (value) {
      const price = document.createElement('div');
      price.className = 'rc-price';
      price.textContent = '$' + Math.ceil(card.price).toLocaleString('en-US');
      item.append(price);
    }
    return item;
  }

  async function loadHighlights(run) {
    const {setCode, booster} = run.state;
    if (!highlights || !setCode || !booster || !stage.dataset.highlights) return;
    run.abort = new AbortController();
    try {
      const response = await fetch(stage.dataset.highlights, {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({setCode, booster}), signal: run.abort.signal
      });
      if (!response.ok) return;
      const {cards} = await response.json();
      if (active !== run || run.abort.signal.aborted || !cards?.length) return;
      const value = cards.find(card => card.kind === 'value');
      const [back, front] = cards.filter(card => card.kind === 'low');
      const slots = [];
      if (value) slots.push(possiblePull(value));
      if (back) slots.push(possiblePull(back, front));
      highlights.replaceChildren(...slots);
      run.foils = highlights.querySelectorAll('.rc-card.card-effects');
      highlights.hidden = Boolean(active.spin);
      if (!highlights.hidden) fitTitle();
    } catch (error) {
      if (error.name !== 'AbortError') console.warn('Possible pulls unavailable.', error);
    }
  }

  function finish(now) {
    const {state, art, animate, done} = active;
    active.spin = null;
    active.hitAt = animate ? now : now - 6000;
    const winner = state.packs[state.stop];
    selectArt(art[state.stop], state);
    hero.dataset.effect = state.effect;
    rail.hidden = true;
    hero.hidden = false;
    stage.classList.remove('rolling');
    if (highlights) highlights.hidden = !highlights.childElementCount;
    const code = (state.setCode || '').trim().toUpperCase();
    const suffix = '(' + code + ')';
    const name = winner.name.trim();
    title(code && name.toUpperCase().endsWith(suffix) ? name.slice(0, -suffix.length).trimEnd() : name);
    label.textContent = 'Pack selected';
    one('#tvAnnouncement').textContent = [state.player, winner.name].filter(Boolean).join(' selected ');
    const type = state.booster.replace(/[_-]+/g, ' ').trim();
    const booster = !type ? 'Booster' : /booster|pack/i.test(type) ? type : type + ' Booster';
    const details = one('#tvDetails');
    details.replaceChildren(booster, document.createElement('b'), state.count + (state.count === 1 ? ' card' : ' cards'));
    if (code) details.prepend(code, document.createElement('b'));
    if (animate) sound.win(style, state.effect);
    done();
  }

  // Foil reflection follows the package tilt and sweeps once on impact.
  function pack(x,y,h,rx,ry,rz,sweep) {
    hero.style.transform='translate3d('+x*width/sceneWidth+'px,'+y*height/900+'px,0) translate(-50%,-50%) rotateZ('+rz+'deg) rotateX('+rx+'deg) rotateY('+ry+'deg) scale('+h/900+')';
    const v=clamp(sweep);
    prism.style.backgroundPosition='0 0,'+(108-v*139)+'% 50%';
    shine.style.backgroundPosition=(110-v*125)+'% 50%';
    shine.style.opacity = ".49";
  }
  const seeds=Array.from({length:170},()=>Array.from({length:7},()=>Math.random()));
  function aura(x,y,age) {
    const [a,b]=palette;
    const pulse=1+sin(1.5*t)*.023;
    g.save();
    g.translate(x,y);
    g.globalCompositeOperation='lighter';
    g.scale(pulse,pulse);
    ring(g,0,0,343,a,.39,1.6);
    ring(g,0,0,352,a,.32,1);
    ring(g,0,0,369,b,.25,1);
    ring(g,0,0,291,b,.29,2);
    for(let j=0;j<4;j++) {
      const ang=t*.18+j*pi/2;
      ring(g,0,0,348,a,.72,2,ang,1.17);
      ring(g,0,0,323,b,.68,3,-ang,.8);
      glint(g,cos(ang)*348,sin(ang)*348,19,'#ffffff',.94);
    }
    g.rotate(-t*.078);
    for(let j=0;j<120;j++) {
      g.rotate(turn/120);
      g.globalAlpha=j%10===0?.7:.38;
      line(g,0,-356,0,j%10?-360:-378,a,j%10?1.4:2.7);
      if(j%15===0) {
        g.beginPath(); g.moveTo(0,-390); g.lineTo(-8,-368);g.lineTo(0,-346);g.lineTo(8,-368);g.closePath();g.stroke();
      }
    }
    g.restore();
    if (age<1.2) {
      const p=ease(age/1.2);
      ring(g,x,y,120+p*890,a,1-p,4);
      ring(g,x,y,100+p*670,b,1-p,14*(1-p)+1);
    }
  }
  function streak(ctx,x,y,age,front) {
    const [a,b]=palette;
    ctx.save();ctx.translate(x,y);
    ctx.globalCompositeOperation='lighter';
    ctx.rotate(style === 'neon'?-.32:style === 'fire'?.24:-.13);
    for(let k=0;k<3;k++) {
      const angle=t*(style === 'neon'?1.77:1.09)+k*2.094+5*ease(age/1.5);
      const color=k===1?b:a;
      const radius=370+k*29;
      for(let i=0;i<52;i++) {
        const phase=angle-i*.027;
        if ((sin(phase)>0)!==front) continue;
        const h=120+20*k;
        ctx.globalAlpha=(1-i/52)**2*(front?.52:.38);
        const f=q=>[radius*cos(q),h*sin(q)+sin(q*2+t)*17];
        const u=f(phase),v=f(phase-.032);
        line(ctx,...u,...v,color,2.9*(1-i/52)+.3);
        if(i===0) {
          glint(ctx,...u,22,'#ffffff',.8);
          wash(ctx,...u,27,color,.42);
        }
      }
    }
    ctx.restore();
  }

  function particles(age) {
    const [a,b]=palette;
    fx.save();fx.globalCompositeOperation='lighter';
    for(let i=0;i<100;i++) {
      const [u,v,w,k,q,z]=seeds[i], burst=i%2 && age<2;
      const d=age*.72;
      const r=150+ease(d)*(230+u*580);
      const x=burst?sceneWidth*.7+cos(v*turn)*r:(u*sceneWidth+t*(27*k+7))%sceneWidth;
      const y=burst?445+sin(v*turn)*r+age*age*42:((v*900+t*(style === 'fire'?-108:40)*(1+k))%900+900)%900;
      const alpha=burst?clamp(2-age):(.42+.4*sin(3*t+v*36))*(y>600&&x<sceneWidth*.53?.2:1);
      const color=q>.5?a:b;
      fx.globalAlpha=alpha;
      if(style === 'fire') line(fx,x,y,x+4,y+22*k,color,1+w*3);
      else if(style === 'glass') glint(fx,x,y,3+15*w,color,alpha);
      else {
        fx.fillStyle=color;fx.beginPath();
        fx.ellipse(x,y,2+w*7,1+Math.abs(sin(t+u*9))*3,t*z+u*32,0,turn);fx.fill();
      }
    }
    fx.restore();
  }
  function reveal(age) {
    const p=ease(age/.78), l=ease((age-.18)/.62), x=sceneWidth*(.5+.2*p), y=435+10*p+sin(t*1.65)*7;
    g.fillStyle='#080b1b';g.fillRect(0,0,sceneWidth,900);
    // Fill the backdrop like background-size: cover, cropping only the edges.
    const scale = Math.max(sceneWidth / sky.width, 900 / sky.height);
    const w = sky.width * scale, h = sky.height * scale;
    g.globalAlpha=ease(age/.6);g.drawImage(sky,(sceneWidth-w)/2,(900-h)/2,w,h);g.globalAlpha=1;
    aura(x,y,age);streak(g,x,y,age,false);
    pack(x,y,475+142*p+sin(age*9)*Math.exp(-age*3.6)*120,4*cos(t),-10*sin(t*1.4)-27*(1-p),3*sin(t*.93)-4,age<1.65?age/1.65:.51-.36*cos((age-1.65)*1.6));
    streak(fx,x,y,age,true);
    particles(age);
    if (!reduced.matches && active.foils) {
      // Sweep with the reveal, then pass a softer light across the foil at rest.
      active.foils.forEach((surface, i) => {
        const elapsed = Math.max(0, age - .45 - i * .18);
        const angle = pi * (Math.min(1, elapsed / 1.45) + Math.max(0, elapsed - 1.45) / 3.2);
        window.DeckadenceCardEffects.setLight(surface, -cos(angle), sin(angle) * .6,
          .24 + Math.abs(sin(angle)) * (elapsed < 1.45 ? .66 : .42));
      });
    }
    if(age<.54) wash(fx,x,y,980,palette[0],.85*(1-ease(age/.54)));
    caption.style.opacity=l;
    caption.style.transform='translateY('+((1-l)*24)+'px)';
  }

  function roll(now) {
    const {state, art, spin, start} = active;
    const elapsed = Math.max(0, now - start);
    const left = spin.durationMs - elapsed;
    if (left <= 0 || reduced.matches) {
      finish(now);
      reveal(reduced.matches ? 6 : 0);
      return;
    }
    const center = state.stop - spin.remaining(elapsed);
    const tail = spin.speed;
    const near = Math.round(center);
    const indexAt = n => (n % art.length + art.length) % art.length;
    if (left < 3000) {
      const name = state.packs[indexAt(near)].name;
      if (heading.textContent !== name) title(name);
    }

    const cx = sceneWidth / 2;
    g.fillStyle = '#060915';
    g.fillRect(0, 0, sceneWidth, 900);
    wash(g, cx + 20, 430, 840, '#343e99', .94);
    wash(g, cx - 30, 460, 470, '#28cfff', .65);
    for (const [u, v, k] of seeds) {
      const f = (v + t * (.2 + k * .47)) % 1, r = 200 + (cx - 40) * f;
      g.globalAlpha = sin(pi * f) * .64;
      const x = cos(u * turn), y = sin(u * turn), end = r + 60 * tail + 4;
      line(g, cx + x*r, 430 + y*r, cx + x*end, 430 + y*end, '#76dafa', 1.5);
    }
    g.globalAlpha = 1;
    // Recycle just the visible cards, including when a draft has only one pack left.
    const spacing = 1600 * .179 * height / 900;
    for (let j = near - 4; j <= near + 4; j++) {
      const el = cards[(j % 9 + 9) % 9];
      const img = art[indexAt(j)];
      if (el.firstChild.src !== img.src) el.firstChild.src = img.src;
      const dx = j - center, distance = Math.abs(dx), side = clamp(distance);
      el.style.opacity = 1 - side * (.26 + clamp(1 - left / 700) * .74);
      el.style.transform =
        'translate(' + (width / 2 + dx * spacing) + 'px,' + height * (.473 + side*.025) + 'px)' +
        ' translate(-50%,-50%) rotateY(' + (-Math.sign(dx)*side*22) + 'deg)' +
        ' rotateZ(' + dx*1.7 + 'deg) scale(' + (.53 - .12*side - .026*distance) + ')';
    }
    glint(fx, cx, 148, 36, '#fff0b1', 1);
    wash(fx, cx, 150, 92, '#ffd876', .75);
    fx.fillStyle = '#ffe3a0';
    fx.beginPath();
    fx.moveTo(cx - 23, 155);
    fx.lineTo(cx + 23, 155);
    fx.lineTo(cx, 190);
    fx.fill();
  }

  function paint(now) {
    if (!active) return;
    frame = null;
    if (active.returning) {
      const {motion, start, resolve} = active.returning;
      const elapsed = Math.max(0, now - start);
      if (elapsed >= motion.duration) {
        motion.destroy();
        active.returning = null;
        stop();
        stage.classList.add("idle");
        resolve(true);
        return;
      }
      motion.render(elapsed);
      frame = requestAnimationFrame(paint);
      return;
    }
    // Only the initial burst and carousel need full frame rate.
    if (!active.spin && !reduced.matches && now - active.hitAt > 2200 && now - lastPaint < 32) {
      frame = requestAnimationFrame(paint);
      return;
    }
    lastPaint = now;
    t = reduced.matches ? 1.3 : now / 1000;
    fx.clearRect(0, 0, sceneWidth, 900);
    if (active.spin) roll(now);
    else reveal(reduced.matches ? 6 : Math.max(0, (now - active.hitAt) / 1000));
    if (active && !reduced.matches) frame = requestAnimationFrame(paint);
  }

  function stop() {
    cancelAnimationFrame(frame);
    if (active?.returning) {
      active.returning.motion.destroy();
      active.returning.resolve(false);
    }
    active?.abort?.abort();
    if (highlights) {
      highlights.hidden = true;
      highlights.replaceChildren();
    }
    active = sky = null;
    hero.hidden = rail.hidden = true;
    stage.classList.remove('rolling');
    stage.style.removeProperty('--glow');
    one('#tvAnnouncement').textContent = '';
    for (const card of cards) card.firstChild.removeAttribute('src');
    hero.querySelector('img').removeAttribute('src');
    face.style.maskImage = face.style.webkitMaskImage = '';
  }

  function toIdle(logo) {
    if (active?.returning) return active.returning.promise;
    // Initial pairing, empty drafts and already-opened packs have no result
    // on screen. Leave their existing idle/expand behavior intact.
    if (!active || active.spin || !stage.offsetHeight || !logo) {
      stop();
      stage.classList.add("idle");
      return null;
    }
    cancelAnimationFrame(frame);
    active.abort?.abort();
    const motion = window.createDraftTransition(stage, logo);
    const start = performance.now();
    const promise = new Promise(resolve => {
      active.returning = {motion, start, resolve};
    });
    active.returning.promise = promise;
    paint(start);
    return promise;
  }

  function play(state, animate, done) {
    stop();
    size();
    const art = state.packs.map(pack => {
      const img = new Image();
      img.onerror = () => {
        img.onerror = null;
        img.src = fallback;
      };
      img.src = pack.image;
      return img;
    });
    const start = performance.now();
    const spin = animate && !reduced.matches
      ? window.createChaosSpin(speed => sound.tick(speed))
      : null;
    active = {state, art, start, spin, animate, done};
    loadHighlights(active);
    // A refreshed TV can receive a settled result before its image is decoded.
    const winner = art[state.stop];
    winner.onload = () => {
      if (active?.art !== art || active.spin || active.returning) return;
      selectArt(winner, state);
      if (reduced.matches) paint(performance.now());
    };
    if (spin) {
      stage.classList.add('rolling');
      rail.hidden = false;
      caption.style.opacity = 1;
      caption.style.transform = 'none';
      label.textContent = 'Spinning';
      title('Let the wheel decide');
      sound.start();
    } else {
      finish(start);
    }
    paint(start);
  }

  function resize() {
    if (!active) return;
    cancelAnimationFrame(frame);
    size();
    fitTitle();
    if (active.returning) {
      reveal(6);
      active.returning.motion.measure();
    }
    paint(performance.now());
  }
  window.addEventListener('resize', resize);
  reduced.addEventListener('change', resize);
  return {play, stop, identity, resize, toIdle};
};
