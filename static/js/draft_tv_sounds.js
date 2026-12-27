// Music has its own gain so changing profiles doesn't interrupt the loop.
window.createDraftTvSounds = function (enabled, level = 1, profileId = "crystal_harp") {
  const bank = window.draftSoundBank;
  const background = 0.08;
  let audio, output, noise, musicGain, musicVolume, loading, brass;
  let profile, playBank;
  let tickIndex = 0;

  function setProfile(id) {
    profile = bank.profileFor(id);
  }
  setProfile(profileId);

  function playCue(phase, speed) {
    if (!playBank) playBank = bank.create(audio, level);
    playBank(phase, profile[phase] - 9, speed);
  }

  function enable() {
    if (!enabled) return null;
    try {
      if (!audio) {
        audio = new (window.AudioContext || window.webkitAudioContext)();
        const limiter = audio.createDynamicsCompressor();
        limiter.threshold.value = -10;
        limiter.knee.value = 8;
        limiter.ratio.value = 6;
        limiter.attack.value = .004;
        limiter.release.value = .16;
        const master = audio.createGain();
        master.gain.value = .84;
        limiter.connect(master).connect(audio.destination);

        musicGain = audio.createGain();
        musicGain.gain.value = background;
        // Keep the device mute independent of the spin and reveal fades.
        musicVolume = audio.createGain();
        musicGain.connect(musicVolume).connect(limiter);

        output = audio.createGain();
        output.gain.value = .52 * level;
        // Keep the impact audible on TV speakers without relying on sub-bass.
        const body = audio.createBiquadFilter();
        body.type = "peaking";
        body.frequency.value = 210;
        body.Q.value = .78;
        body.gain.value = 3.5;
        const soften = audio.createBiquadFilter();
        soften.type = "lowpass";
        soften.frequency.value = 3200;
        soften.Q.value = -.5;
        output.connect(body).connect(soften).connect(limiter);

        noise = audio.createBuffer(1, audio.sampleRate * 3, audio.sampleRate);
        const samples = noise.getChannelData(0);
        for (let i = 0; i < samples.length; i++) samples[i] = Math.random() * 2 - 1;
      }
      if (audio.state === "suspended") audio.resume().catch(() => {});
      return audio;
    } catch (_) {
      enabled = false;
      return null;
    }
  }

  // One loop per audio context. Muting keeps its place, even while loading.
  function muteMusic(muted) {
    if (musicVolume) musicVolume.gain.setTargetAtTime(muted ? 0 : 1, audio.currentTime, .015);
  }

  async function loop(url, viewer) {
    if (!enabled || !audio || !musicGain || !url) return false;
    if (loading) return true;
    const context = audio;
    loading = new AbortController();
    try {
      const options = viewer
        ? {headers: {"X-Draft-TV": viewer}}
        : {method: "POST", headers: {"Content-Type": "application/json"}, body: "{}"};
      const response = await fetch(url, {...options, signal: loading.signal});
      if (!response.ok) throw new Error("Music unavailable");
      const data = await response.arrayBuffer();
      if (context !== audio) return;
      const buffer = await context.decodeAudioData(data);
      if (context !== audio) return;
      const track = context.createBufferSource();
      track.buffer = buffer;
      track.loop = true;
      track.connect(musicGain);
      track.start();
      return true;
    } catch (error) {
      if (error.name !== "AbortError" && context === audio) {
        loading = null;
        console.warn("Draft background audio unavailable. Check data/chaos-tv.mp3.");
      }
      return false;
    }
  }

  function lowerMusic(reveal) {
    if (!musicGain) return;
    const gain = musicGain.gain;
    const now = audio.currentTime;
    gain.cancelScheduledValues(now);
    gain.setTargetAtTime(reveal ? .015 : .035, now, .04);
    if (reveal) gain.setTargetAtTime(background, now + 1.9, .45);
  }

  function effect(kind, from, to, length, amount, delay = 0, attack = .008) {
    if (!audio || !output || !noise) return;
    const when = audio.currentTime + delay;
    const amp = audio.createGain();
    let src, pitch;
    if (kind === "air") {
      src = audio.createBufferSource();
      src.buffer = noise;
      const filter = audio.createBiquadFilter();
      filter.type = "bandpass";
      filter.Q.value = .65;
      src.connect(filter).connect(amp);
      pitch = filter.frequency;
    } else {
      src = audio.createOscillator();
      src.type = kind;
      src.connect(amp);
      pitch = src.frequency;
    }
    pitch.setValueAtTime(from, when);
    // A short pitch drop gives a solid attack without a long electronic chirp.
    const sweep = kind === "air" ? length * .45 : Math.min(.085, length * .095);
    pitch.exponentialRampToValueAtTime(to, when + Math.max(attack, sweep));
    // Keep the body of each hit audible before the final fade.
    const decay = length - attack;
    amp.gain.setValueAtTime(0, when);
    amp.gain.linearRampToValueAtTime(amount, when + attack);
    amp.gain.exponentialRampToValueAtTime(amount * .17, when + attack + decay * .44);
    amp.gain.exponentialRampToValueAtTime(.00001, when + length);
    amp.connect(output);
    if (kind === "air") src.start(when, Math.random() * (noise.duration - length));
    else src.start(when);
    src.stop(when + length + .01);
  }

  function press() {
    if (!enable()) return;
    if (profile) return playCue("press");
    // A switch clicks, then the plunger bottoms out against the housing.
    effect("air", 2900, 1050, .039, .64, 0, .001);
    effect("triangle", 875, 370, .046, .18, .001, .001);
    effect("air", 1030, 410, .075, .54, .026, .001);
    effect("sine", 286, 126, .118, .38, .026, .002);
  }

  function tick(speed) {
    if (audio?.state !== "running") return;
    if (profile) return playCue(bank.tickPhase(speed), speed);
    // The last, more widely spaced clicks have more weight and a longer decay.
    const weight = 1 - speed;
    const accent = tickIndex++ % 4 === 0 ? 1.13 : 1;
    const pitch = (.91 + .18 * Math.random()) * (1 - weight * .17);
    effect("triangle", 640 * pitch, 232 * pitch, .068 + weight * .06,
      (.12 + weight * .056) * accent, 0, .0015);
    effect("air", 1930 * pitch, 515, .062 + weight * .042, .39 * accent, .001, .002);
  }

  // Let the brass speak in the midrange. The harmonics bloom as the
  // player attacks a note, then soften on release. Only brass gets reverb.
  function createBrass() {
    const partials = new Float32Array([0, .82, 1, .75, .53, .4, .3, .18, .14, .09, .07, .04]);
    const wave = audio.createPeriodicWave(new Float32Array(partials.length), partials);
    const bus = audio.createGain();
    bus.gain.value = 1.5;
    bus.connect(output);
    const hall = audio.createConvolver();
    const tail = audio.createBuffer(2, Math.floor(audio.sampleRate * .84), audio.sampleRate);
    for (let c = 0; c < 2; c++) {
      const data = tail.getChannelData(c);
      for (let i = Math.floor(.024 * audio.sampleRate); i < data.length; i++) {
        data[i] = (Math.random() * 2 - 1) * Math.exp(-5.4 * i / data.length);
      }
    }
    hall.buffer = tail;
    const wet = audio.createGain();
    wet.gain.value = .69;
    bus.connect(hall).connect(wet).connect(output);
    return {wave, bus};
  }

  function horn(start, hz, duration, amount, position, cents) {
    const source = audio.createOscillator();
    const filter = audio.createBiquadFilter();
    const amp = audio.createGain();
    const end = start + duration;
    const held = duration > .38;
    source.setPeriodicWave(brass.wave);
    source.frequency.value = hz;
    // Slight scoop from the lip attack and a gentle vibrato on held notes.
    const bend = source.detune;
    bend.setValueAtTime(cents - 38, start);
    bend.linearRampToValueAtTime(cents + 4, start + .028);
    bend.linearRampToValueAtTime(cents, start + .08);
    if (held) {
      for (let i = 0; .18 + i * .045 < duration; i++) {
        bend.linearRampToValueAtTime(cents + 8 * Math.sin(i * 1.49 + position), start + .18 + i * .045);
      }
    }
    bend.linearRampToValueAtTime(cents - 15, end + .055);
    filter.type = "lowpass";
    filter.Q.value = -2;
    filter.frequency.setValueAtTime(hz * 1.12, start);
    filter.frequency.exponentialRampToValueAtTime(Math.min(4200, hz * 8), start + .04);
    filter.frequency.exponentialRampToValueAtTime(hz * 3.6, start + .09);
    filter.frequency.exponentialRampToValueAtTime(hz * (held ? 6 : 3.2), end - .02);
    filter.frequency.exponentialRampToValueAtTime(hz, end + .085);
    amp.gain.setValueAtTime(0, start);
    amp.gain.linearRampToValueAtTime(amount, start + .026);
    amp.gain.linearRampToValueAtTime(amount * (held ? .59 : .78), start + .08);
    amp.gain.linearRampToValueAtTime(amount * (held ? .9 : .55), end - .035);
    amp.gain.exponentialRampToValueAtTime(.0001, end + .105);
    source.connect(filter).connect(amp);
    if (audio.createStereoPanner) {
      const stereo = audio.createStereoPanner();
      stereo.pan.value = position;
      amp.connect(stereo).connect(brass.bus);
    } else amp.connect(brass.bus);
    source.start(start);
    source.stop(end + .11);
  }

  function fanfare(style, result, voice = {}) {
    lowerMusic(true);
    if (!audio || audio.state !== "running" || !output) return;
    const jackpot = result === "jackpot";
    const phase = jackpot ? "jackpot" : "normal";
    if (profile) {
      if (profile[phase] >= 9) return playCue(phase);
      // Crown salute (01) uses the original jackpot voicing.
      if (profile[phase] === 4) voice = bank.lowHorns;
    }
    if (!brass) brass = createBrass();
    const notes = window.chaosFanfares[phase];
    const start = audio.currentTime + .012;
    // The normal fanfare lands with the pack at 0.78s. The jackpot reprise
    // continues through the first foil sweep, finishing before the next turn.
    const pace = (jackpot ? 1.21 : .76 / notes[notes.length - 1][2]) * (voice.pace ?? 1);
    const low = style === "fire" ? .25 : .17;
    for (const [i, [frequency, length, onset]] of notes.entries()) {
      const hz = frequency * (voice.pitch ?? 1);
      const last = i === notes.length - 1;
      const when = start + onset * pace;
      const hold = last ? (voice.sustain ?? .84) : Math.min(length * pace, (notes[i + 1][2] - onset) * pace * (voice.gate ?? .87));
      const accent = last || i === 0 ? 1 : .86;
      if (voice.section) {
        for (const [ratio, gain, pan, delay] of voice.section) {
          horn(when + delay, hz * ratio, hold, gain * accent, pan, pan * 11);
        }
        if (!last || !voice.chord) continue;
        notes.slice(0, 3).forEach(([freq], j) => {
          horn(when + .015 * j, freq * voice.pitch / 2, hold, .12, (j - 1) * .5, j * 3);
        });
        continue;
      }
      horn(when, hz / 2, hold, .27 * accent, -.26, -3);
      horn(when + .012, hz / 4, hold + .018, low * accent, .28, 4);
      if (style === "glass" || last) {
        horn(when + .017, hz / 2, hold * .94, .115, .49, 6);
      }
      if (last) {
        // Spread the same opening triad across the section on the final hit.
        horn(when + .018, notes[0][0] / 4, hold, .135, -.44, 2);
        horn(when + .023, notes[1][0] / 2, hold - .08, .12, .4, -5);
        horn(when + .008, notes[2][0] / 2, hold - .05, .135, .12, 5);
      }
    }
  }

  return {
    enable, loop, muteMusic, tick, press, effect, setProfile, win: fanfare,
    start() {
      tickIndex = 0;
      lowerMusic(false);
      if (audio?.state !== "running") return;
      if (profile) return playCue("launch");
      effect("air", 120, 1450, 1.5, .62, 0, .32);
      effect("sine", 189, 68, .68, .45);
    },
    stop() {
      loading?.abort();
      if (audio) {
        audio.onstatechange = null;
        audio.close().catch(() => {});
      }
      audio = output = noise = musicGain = musicVolume = loading = brass = playBank = null;
    }
  };
};
