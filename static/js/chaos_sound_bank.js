// Sounds 09–16 shared by Chaos Draft and the sound design preview.
(() => {
  "use strict";
  const sets = ["Paddle wheel", "Marbles", "Clockwork", "Card table",
    "Arcade", "Concert hall", "Starlight", "Pinball"];
  const names = {
    press: ["Thumb latch", "Bubble button", "Shutter snap", "Felt pad", "Insert coin", "Mallet thump", "Gem touch", "Spring catch"],
    launch: ["Wheel release", "Marble chute", "Key winds up", "Card shuffle", "Power up", "Drum pickup", "Harp glissando", "Plunger release"],
    fast: ["Rolling pegs", "Bubble stream", "Escapement", "Card edges", "Pixel skips", "Brush roll", "Tiny stars", "Ball bearings"],
    slow: ["Pop and clack", "Water drops", "Clock hands", "Corner flicks", "Step lights", "Rim taps", "Harp sparks", "Rubber bumpers"],
    final: ["Winning pop", "Last bounce", "Bolt seats", "Deck lands", "Token drops", "Drum flam", "Crystal bloom", "Score bell"],
    normal: ["Prize chime", "Celesta flourish", "Trumpet call", "Pizzicato bow", "Extra life", "Horn salute", "Wish granted", "Brass swing"],
    jackpot: ["Ribbon burst", "Waterfall", "Medal parade", "Curtain call", "High score", "Grandstand", "Star shower", "Big band finish"]
  };

  // Standard fanfare 04 uses the original score with a lower brass section.
  const lowHorns = {
    section: [[.25,.24,.27,.012], [.25,.19,-.52,.024], [.5,.30,-.18,0]],
    pitch: .75, pace: 1.1, sustain: 1.02
  };

  // Use the one-based numbers from the audition page. Classic keeps the
  // original live effects and doesn't use a numbered set.
  const profiles = {
    crystal_harp:     {press:15, launch:15, fast:15, slow:15, final:15, normal:4,  jackpot:1},
    pixelated:        {press:13, launch:13, fast:13, slow:13, final:13, normal:13, jackpot:13},
    wheel_of_fortune: {press:13, launch:16, fast:16, slow:16, final:16, normal:4,  jackpot:1},
    classic: null
  };
  function profileFor(id) {
    return Object.prototype.hasOwnProperty.call(profiles, id) ? profiles[id] : profiles.crystal_harp;
  }
  function tickPhase(speed) {
    return speed < .17 ? "final" : speed < .78 ? "slow" : "fast";
  }

  function create(ctx, level = 1.4) {
    const bus = ctx.createGain();
    const limiter = ctx.createDynamicsCompressor();
    // The audition mix was tuned at the TV level. Keep the controller quieter.
    bus.gain.value = .67 * level / 1.4;
    limiter.threshold.value = -12;
    limiter.knee.value = 8;
    limiter.ratio.value = 5;
    limiter.attack.value = .002;
    limiter.release.value = .12;
    const soften = ctx.createBiquadFilter();
    soften.type = "highshelf";
    soften.frequency.value = 2550;
    soften.gain.value = -3;
    bus.connect(soften).connect(limiter).connect(ctx.destination);

    // Two small, damped reflections give the switches and pegs a physical body.
    const mechanics = ctx.createGain();
    mechanics.connect(bus);
    for (const [time, pan] of [[.013, -.48], [.021, .48]]) {
      const slap = ctx.createDelay(.05);
      slap.delayTime.value = time;
      const damp = ctx.createBiquadFilter();
      damp.frequency.value = 1750;
      const level = ctx.createGain();
      level.gain.value = .135;
      mechanics.connect(slap).connect(damp).connect(level);
      route(level, pan);
    }

    const noise = ctx.createBuffer(1, ctx.sampleRate * 2, ctx.sampleRate);
    const samples = noise.getChannelData(0);
    for (let i = 0; i < samples.length; i++) samples[i] = Math.random() * 2 - 1;
    let origin, beat = 0, hall;
    const waves = {};
    function wave(name, harmonics) {
      waves[name] = ctx.createPeriodicWave(new Float32Array(harmonics.length), new Float32Array(harmonics));
    }
    wave("trumpet", [0, .62, 1, .79, .53, .36, .3, .25, .16, .13, .08, .06, .035]);
    wave("horn", [0, 1, .64, .45, .21, .09, .05, .03]);
    wave("chip", [0, 1, .13, .26, .05, .12, .03, .05]);
    wave("reed", [0, 1, .12, .24, .035, .06]);

    // Dry, close-up mechanics. Only the melodic stings get a room tail.
    function room() {
      if (hall) return hall;
      hall = ctx.createGain();
      hall.connect(bus);
      const reverb = ctx.createConvolver();
      const impulse = ctx.createBuffer(2, Math.floor(ctx.sampleRate * 1.15), ctx.sampleRate);
      for (let channel = 0; channel < 2; channel++) {
        const data = impulse.getChannelData(channel);
        for (let i = Math.round(.018 * ctx.sampleRate); i < data.length; i++) {
          data[i] = (Math.random() * 2 - 1) * Math.exp(-5 * i / data.length);
        }
      }
      reverb.buffer = impulse;
      const wet = ctx.createGain();
      wet.gain.value = .83;
      hall.connect(reverb).connect(wet).connect(bus);
      return hall;
    }

    function route(source, pan, target = bus) {
      if (!pan || !ctx.createStereoPanner) return source.connect(target);
      const panner = ctx.createStereoPanner();
      panner.pan.value = pan;
      source.connect(panner).connect(target);
    }

    // Times are relative to the audio clock, including closely spaced rebounds.
    function hit(kind, at, hz, endHz, length, level, attack = .001, pan = 0, sweep = .5) {
      const t = origin + at;
      const amp = ctx.createGain();
      const air = kind === "air";
      const src = air ? ctx.createBufferSource() : ctx.createOscillator();
      const tone = air ? ctx.createBiquadFilter() : src;
      if (air) {
        src.buffer = noise;
        tone.type = "bandpass";
        tone.Q.value = .88;
        src.connect(tone);
      } else if (waves[kind]) src.setPeriodicWave(waves[kind]);
      else src.type = kind;
      tone.frequency.setValueAtTime(hz, t);
      if (endHz !== hz) tone.frequency.exponentialRampToValueAtTime(endHz, t + length * sweep);
      amp.gain.setValueAtTime(0, t);
      amp.gain.linearRampToValueAtTime(level, t + attack);
      amp.gain.exponentialRampToValueAtTime(.18 * level, t + attack + .34 * (length - attack));
      amp.gain.exponentialRampToValueAtTime(.00001, t + length);
      tone.connect(amp);
      route(amp, pan, mechanics);
      if (air) src.start(t, Math.random() * (noise.duration - length));
      else src.start(t);
      src.stop(t + length);
    }

    function knock(t, hz, v, len = .065, pan = 0) {
      hit("sine", t, hz * 1.08, hz, len, .29*v, .0008, pan, .10);
      hit("sine", t, hz*2.63, hz*2.63, len*.47, .13*v, .0006, pan);
      hit("air", t, 2850, 1280, len*.45, .64*v, .0006, pan);
    }
    function pop(t, hz, v, len = .092, pan = 0) {
      // Short rising cavity resonance with a much quieter upper partial.
      hit("sine", t, hz, hz*2.05, len, .31*v, .004, pan, .53);
      hit("sine", t, hz*2.05, hz*3.7, len*.6, .072*v, .002, pan);
    }
    function drum(t, hz, v, len = .22) {
      hit("sine", t, hz*1.84, hz, len, .47*v, .003, 0, .16);
      hit("triangle", t, hz*2.3, hz*1.47, len*.55, .16*v, .002, 0, .16);
      hit("air", t, 950, 340, .06, .46*v);
    }
    function bell(t, hz, v, len = .55, pan = 0) {
      hit("sine", t, hz, hz, len, .19*v, .003, pan);
      hit("sine", t, hz*2.01, hz*2.01, len*.6, .062*v, .002, pan);
      hit("sine", t, hz*3.94, hz*3.94, len*.23, .024*v, .001, pan);
    }
    function paper(t, v, pan = 0) {
      hit("air", t, 1300, 4550, .061, .52*v, .012, pan);
      hit("air", t+.011, 820, 410, .048, .58*v, .002, pan);
      hit("sine", t+.011, 410, 250, .052, .13*v, .001, pan, .24);
    }

    function latch(t, v) {
      hit("air",t,2300,600,.058,.76*v,.002);
      hit("air",t+.026,4700,1050,.085,.69*v,.001);
      hit("air",t+.031,825,370,.138,.82*v,.004);
      for (const [f,level] of [[198,.32],[272,.21],[413,.12],[857,.09],[1543,.04]]) {
        hit("sine",t+.027,f*1.04,f,.09,level*v,.0015);
      }
      knock(t+.063,684,.42*v,.04);
    }

    function paddle(t, v, pan) {
      hit("air",t,1830,720,.043,.48*v,.001,pan);
      hit("sine",t,390,272,.063,.23*v,.0015,pan,.21);
      hit("sine",t,703,688,.032,.125*v,.001,pan);
      hit("air",t+.014,2900,1300,.041,.31*v,.001,-pan);
      hit("triangle",t+.014,1280,774,.031,.098*v,.001,-pan);
    }

    const buttons = [
      () => { latch(0,1.15); hit("sine",.031,224,103,.164,.30,.003,0,.23); },
      () => { pop(0,260,1.18,.114); pop(.065,504,.56,.089); knock(.004,310,.56); },
      () => { hit("air",0,4300,1400,.05,.8); knock(.009,920,.56,.043); latch(.041,.73); bell(.072,1270,.25,.16); },
      () => { paper(0,.81); drum(.021,118,.84,.17); hit("air",.015,510,280,.132,.88); },
      () => { knock(0,385,.7); hit("chip",.008,440,440,.091,.19); hit("chip",.062,660,660,.155,.2); },
      () => { drum(0,168,.96); knock(.012,370,.54,.095); hit("sine",.014,255,241,.24,.12); },
      () => { hit("air",0,700,3100,.18,.21,.043); bell(.03,784,.96,.39); bell(.076,1175,.65,.31); },
      () => { latch(0,.81); hit("triangle",.012,180,485,.146,.14,.003,0,.82); knock(.102,760,.44,.05); }
    ];

    function launch(i) {
      switch (i) {
        case 0:
          hit("air",0,530,1640,.34,.40,.059);
          latch(.051,.72); drum(.09,112,.65,.29);
          hit("air",.103,280,850,1.23,.44,.17);
          for (let j=0;j<10;j++) paddle(.135+.064*j-.0018*j*j,.35-.024*j,0);
          break;
        case 1:
          for (let j=0;j<10;j++) pop(.09*j-.004*j*j, 216+28*j, .75-j*.031, .11, .43*Math.sin(j));
          hit("air",0,470,1150,.53,.43,.08);
          break;
        case 2:
          for (let j=0;j<11;j++) knock(.065*j-.0024*j*j, j%2 ? 807:516, .45-j*.017,.05);
          hit("air",.02,370,1960,.65,.38,.16); latch(.39,.68); bell(.44,830,.39,.34);
          break;
        case 3:
          for (let j=0;j<16;j++) paper(.029*j+.006*Math.sin(4*j),.3+.22*Math.sin(j*.2),j/14-.54);
          knock(.47,272,.83,.1);
          break;
        case 4:
          [220,330,440,554,660,880].forEach((f,j)=>hit("chip",j*.054,f,f,.115,.19-j*.013,.002));
          hit("triangle",0,110,439,.48,.21,.014,0,.9);
          break;
        case 5:
          [121,151,178,215].forEach((f,j)=>drum([0,.16,.275,.352][j],f,.8-j*.064));
          hit("air",.05,810,3800,.74,.29,.31);
          break;
        case 6:
          [294,440,587,740,880,1175,1480].forEach((f,j)=>bell(j*.065,f,.79-j*.065,.63,j*.12-.36));
          hit("air",.01,940,3210,.86,.14,.29);
          break;
        case 7:
          drum(0,131,.66); hit("triangle",.014,163,730,.23,.19,.008,0,.67);
          [0,.14,.23,.29,.33].forEach((t,j)=>knock(t+.058,615+95*j,.8-.1*j,.047,j%2 ? .34 : -.34));
      }
    }

    function tick(i, speed, slow) {
      const n = beat++;
      const pan = n%2 ? .12 : -.12;
      const weight = 1-speed;
      const strength = (.40 + .34*weight) * (n%4 ? 1 : 1.12);
      const pitch = 1 + .034*Math.sin(n*2.4);
      // A peg has a front and a back edge. Let the two parts separate as it coasts.
      const next = Math.min(.175,.044/Math.max(.22,speed));
      switch (i) {
        case 0: {
          const open = slow ? 1 : Math.min(1,n/45);
          paddle(0,strength*1.05,pan);
          if (!slow) paddle(next,strength*(.7-.52*open),-pan);
          pop(next, (285+84*open)*pitch, strength*(.19+.72*open), .072+.043*weight, -pan);
          break;
        }
        case 1:
          pop(0,(slow?365:225)*pitch, strength*1.14,.074+.045*weight,pan);
          if (slow) pop(next,530*pitch,strength*.46,.078,-pan);
          break;
        case 2:
          knock(0, (n%2?760:570)*pitch, strength,.049,pan);
          hit("air",.003,3700,1840,.036,.34*strength);
          if (slow) knock(next*.56,1080,strength*.42,.036);
          break;
        case 3:
          paper(0,strength*1.4,pan);
          if (slow) paper(.031+.045*weight,strength*.59,-pan);
          break;
        case 4: {
          const hz = (slow?[659,523,392,330]:[392,494,587,494])[n%4];
          hit("chip",0,hz,hz,.061+.047*weight,.31*strength,.002,pan);
          if (slow) hit("sine",next,hz*2,hz*2,.113,.082);
          break;
        }
        case 5:
          hit("air",0,2080,680,.063,.69*strength,.003,pan);
          if (slow) knock(.006,365*pitch,strength*.84,.086);
          else hit("air",next,1450,710,.05,.18,.003,-pan);
          break;
        case 6: {
          const hz = (slow?[988,784,659,587]:[659,784,988,1175])[n%4];
          bell(0,hz,strength*.85,slow ? .29 : .127,pan*2);
          break;
        }
        case 7:
          knock(0,325*pitch,strength,.068,pan);
          if (slow) pop(.024,202*pitch,strength,.13,-pan);
          else knock(.027,936*pitch,strength*.46,.029,-pan);
      }
    }

    const stops = [
      () => { paddle(0,.86,0); pop(.39,366,1,.13); },
      () => { pop(0,319,.99,.129); pop(.143,451,.72); pop(.226,535,.35,.065); },
      () => { knock(0,980,.61); hit("air",.01,2150,430,.128,.58,.026); drum(.074,126,.74); latch(.054,.85); },
      () => { paper(0,.76,-.15); paper(.016,.71,.15); knock(.046,264,.83,.104); drum(.052,108,.69,.174); },
      () => { hit("chip",0,622,622,.092,.19); hit("chip",.085,932,932,.16,.18); bell(.09,1244,.37,.31); },
      () => { drum(0,228,.51,.128); drum(.048,124,.71,.357); hit("air",.039,2150,620,.212,.29); },
      () => { bell(0,659,.88,.6,-.2); bell(.057,988,.77,.57,.2); bell(.104,1318,.39,.43); },
      () => { knock(0,310,.8); bell(.035,887,1,.44); bell(.041,894,.48,.36); }
    ];

    // Each phrase is a sequence of [onset, hold, ...MIDI pitches] in seconds.
    // The short prize stings resolve immediately. Longer calls crest with the pack.
    const scores = [
      ["chip",
        [[0,.08,62,69],[.105,.30,62,66,73,78]],
        [[0,.09,66,73],[.12,.09,69,76],[.24,.18,74,81],[.49,.106,73,76],[.65,.47,62,69,78,83]]],
      ["celesta",
        [[0,.4,64],[.082,.42,71],[.165,.47,78],[.248,.65,80],[.34,.78,71,83]],
        [[0,.36,61],[.07,.43,68],[.14,.46,73],[.21,.49,76],[.28,.51,80],[.35,.5,85],
          [.48,.46,83],[.58,.43,80],[.7,.48,76],[.83,.64,68,78],[.96,.83,73,85,88]]],
      ["trumpet",
        [[0,.14,55,62],[.19,.095,67],[.314,.18,59,71],[.55,.55,55,62,69,74]],
        [[0,.15,50,62],[.19,.1,57,69],[.325,.11,57,69],[.47,.28,62,66,74],
          [.84,.14,55,64,71],[1.02,.12,57,69],[1.19,.79,50,62,66,76]]],
      ["plucked",
        [[0,.18,48,67],[.132,.18,72],[.294,.17,64,71],[.465,.39,48,64,67,76]],
        [[0,.2,53,69],[.145,.17,60,72],[.286,.27,65,77],[.55,.18,64,76],
          [.69,.18,60,72],[.83,.18,67,79],[1,.57,53,65,69,81]]],
      ["arcade",
        [[0,.06,72],[.068,.06,79],[.136,.06,76],[.204,.06,81],[.29,.235,72,84]],
        [[0,.067,64],[.078,.067,71],[.156,.067,76],[.234,.067,80],[.312,.138,59,83],
          [.5,.07,78],[.586,.07,80],[.672,.07,83],[.76,.35,64,80,88]]],
      ["horn",
        [[0,.205,46,58,65],[.29,.166,53,60,69],[.505,.69,46,58,65,70]],
        [[0,.275,43,55,62],[.35,.116,55,59,67],[.5,.12,55,62,71],[.66,.31,48,60,64,72],
          [1.025,.14,50,57,69],[1.212,.86,43,55,59,67,74]]],
      ["reed",
        [[0,.24,64,71],[.21,.25,68,75],[.426,.67,64,71,78]],
        [[0,.235,57,64],[.14,.26,66],[.29,.44,61,69],[.54,.27,64,76],
          [.8,.25,66,73],[1.07,.8,57,64,71,81]]],
      ["swing",
        [[0,.13,53,60,69],[.225,.09,65,72],[.34,.144,63,70],[.56,.41,53,62,69,77]],
        [[0,.14,48,64,67],[.225,.09,67,72],[.34,.16,65,69,74],[.59,.1,64,72],
          [.715,.17,53,69,76],[.96,.09,67,74],[1.08,.49,48,64,69,79],[1.76,.14,48,60,67,76]]]
    ];
    const hzFor = key => 440 * 2 ** ((key-69)/12);
    function voice(kind, t, hz, length, v, pan, cents) {
      const start = origin + t;
      const end = start + length;
      const brass = kind === "horn" || kind === "trumpet";
      const pluck = kind === "plucked";
      const attack = pluck ? .003 : brass ? .023 : kind === "reed" ? .053 : .006;
      const release = pluck ? .09 : brass || kind === "reed" ? .21 : .062;
      const src = ctx.createOscillator();
      const amp = ctx.createGain();
      const filter = ctx.createBiquadFilter();
      src.setPeriodicWave(waves[pluck ? "horn" : kind]);
      src.frequency.value = hz;
      src.detune.setValueAtTime(cents - (brass ? 52 : 0),start);
      src.detune.linearRampToValueAtTime(cents,start+attack);
      if (length > .35 && brass) {
        for (let s=.17;s<length;s+=.04) {
          src.detune.linearRampToValueAtTime(cents + 7*Math.sin(33*s+pan),start+s);
        }
      }
      if (brass) src.detune.linearRampToValueAtTime(cents-22,end+.082);
      filter.type = "lowpass";
      filter.Q.value = -.8;
      filter.frequency.setValueAtTime(hz*(brass ? 1.42 : 6), start);
      filter.frequency.exponentialRampToValueAtTime(Math.min(4700,hz*9),start+attack);
      if (brass && length>.22) filter.frequency.exponentialRampToValueAtTime(hz*3.4,start+.115);
      filter.frequency.exponentialRampToValueAtTime(hz*(pluck ? 1.06 : brass ? 5.4 : 3),end);
      filter.frequency.exponentialRampToValueAtTime(hz,end+release*.6);
      amp.gain.setValueAtTime(0,start);
      amp.gain.linearRampToValueAtTime(v,start+attack);
      if (pluck) amp.gain.exponentialRampToValueAtTime(v*.035,end);
      else {
        amp.gain.linearRampToValueAtTime(v*.7, start+length*.55);
        amp.gain.linearRampToValueAtTime(v*(length>.3 ? .94 : .62),end);
      }
      amp.gain.exponentialRampToValueAtTime(.00001,end+release);
      src.connect(filter).connect(amp);
      route(amp,pan,room());
      src.start(start);
      src.stop(end+release);
    }

    function fanfare(i, jackpot) {
      const score = scores[i];
      const type = score[0], phrase = score[jackpot ? 2 : 1];
      const finish = phrase[phrase.length-1][0];
      for (const [t,len,...pitches] of phrase) {
        const level = (jackpot ? .41 : .36) / Math.sqrt(pitches.length);
        pitches.forEach((note,j) => {
          const hz = hzFor(note);
          const pan = (j - (pitches.length-1)/2)*.22;
          if (type === "celesta") {
            bell(t,hz,level*2.15,len,Math.sin(6*t)*.37);
            voice("reed",t,hz/2,len*.65,level*.32,pan,0);
            return;
          }
          let kind = type;
          if (type === "arcade") kind = "chip";
          if (type === "swing") kind = note<67 ? "horn" : "trumpet";
          if (type === "horn" && jackpot && note>=69) kind = "trumpet";
          const volume = kind === "chip" ? .58 : kind === "reed" ? .66 : .88;
          voice(kind,t+j*.003,hz,len,level*volume,pan,-4*pan);
          if (kind === "horn" || kind === "trumpet") {
            voice(kind,t+.013,hz,len,level*.39,-pan+.11,8);
            if (len>.35 && j===0) voice("horn",t+.018,hz/2,len,level*.61,-.19,1);
          }
        });
      }
      switch (type) {
        case "chip":
          bell(finish,1175,.75,.48); drum(finish,147,.54); break;
        case "celesta":
          bell(finish+.09,jackpot ? 2217 : 1976,.44,.71,.39); break;
        case "trumpet": case "horn": case "swing":
          if (jackpot) {
            for (let j=0;j<7;j++) hit("air",finish-.44+j*.06,2450,950,.1,.075+j*.028,.002);
          }
          drum(0,118,.55);
          drum(finish,104,.86,.46);
          hit("air",finish,4750,1860,.72,.22,.014);
          break;
        case "plucked":
          knock(0,214,.32); bell(finish,1047,.6,.52); break;
        case "arcade":
          hit("triangle",finish,262,131,.26,.24); break;
        case "reed":
          hit("air",0,890,4120,.96,.12,.28);
          [880,1319,1760,1976].forEach((f,j)=>bell(finish+j*.088,f,.52-j*.069,.68,j*.23-.35));
      }
    }

    return function play(phase, index, speed = 0, when = ctx.currentTime) {
      origin = when + .006;
      switch (phase) {
        case "press": return buttons[index]();
        case "launch": beat = 0; return launch(index);
        case "fast": case "slow": return tick(index, speed, phase === "slow");
        case "final": return stops[index]();
        default: return fanfare(index, phase === "jackpot");
      }
    };
  }

  window.draftSoundBank = {sets, names, create, lowHorns, profileFor, tickPhase};
})();
