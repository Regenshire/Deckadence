// Shared score for the standard and jackpot reveals. Each note contains
// frequency (Hz), duration (s), onset (s), and the original spinner level.
window.chaosFanfares = {
  normal: [
    [784, .18, 0, .045],
    [988, .18, .14, .045],
    [1175, .22, .28, .045],
    [1568, .6, .46, .055],
  ],
  jackpot: [
    [784, .16, 0, .055],
    [988, .16, .12, .055],
    [1175, .18, .24, .055],
    [1568, .22, .38, .059],
    [1175, .18, .58, .055],
    [1568, .2, .72, .059],
    [1976, .24, .88, .061],
    [2350, .95, 1.06, .065],
  ],
};
window.createChaosSounds = function (soundEnabled, level = 1) {
  let audioContext = null;

  function getAudioContext() {
    if (!soundEnabled) {
      return null;
    }

    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (!AudioContextClass) {
      return null;
    }

    if (!audioContext) {
      try { audioContext = new AudioContextClass(); } catch (_) { return null; }
    }

    if (audioContext.state === "suspended") {
      audioContext.resume().catch(function () {});
    }

    return audioContext;
  }

  function playTone(
    frequency,
    durationSeconds,
    type,
    volume,
    whenOffsetSeconds,
  ) {
    const ctx = getAudioContext();
    if (!ctx || ctx.state !== "running") {
      return;
    }

    const oscillator = ctx.createOscillator();
    const gainNode = ctx.createGain();
    const startAt = ctx.currentTime + (whenOffsetSeconds || 0);

    oscillator.type = type || "sine";
    oscillator.frequency.setValueAtTime(frequency, startAt);

    gainNode.gain.setValueAtTime(0.0001, startAt);
    gainNode.gain.exponentialRampToValueAtTime(
      Math.max((volume || 0.03) * level, 0.0001),
      startAt + 0.01,
    );
    gainNode.gain.exponentialRampToValueAtTime(
      0.0001,
      startAt + durationSeconds,
    );

    oscillator.connect(gainNode);
    gainNode.connect(ctx.destination);

    oscillator.start(startAt);
    oscillator.stop(startAt + durationSeconds + 0.02);
  }

  function playDecayingTone(
    frequency,
    durationSeconds,
    type,
    volume,
    whenOffsetSeconds,
  ) {
    const ctx = getAudioContext();
    if (!ctx || ctx.state !== "running") {
      return;
    }

    const oscillator = ctx.createOscillator();
    const gainNode = ctx.createGain();
    const startAt = ctx.currentTime + (whenOffsetSeconds || 0);

    oscillator.type = type || "sine";
    oscillator.frequency.setValueAtTime(frequency, startAt);

    gainNode.gain.setValueAtTime(0.0001, startAt);
    gainNode.gain.exponentialRampToValueAtTime(
      Math.max((volume || 0.03) * level, 0.0001),
      startAt + 0.008,
    );
    gainNode.gain.exponentialRampToValueAtTime(
      0.0001,
      startAt + durationSeconds,
    );

    oscillator.connect(gainNode);
    gainNode.connect(ctx.destination);

    oscillator.start(startAt);
    oscillator.stop(startAt + durationSeconds + 0.03);
  }

  function playRouletteTick() {
    //playTone(1150, 0.028, "triangle", 0.010, 0.00);
    //playTone(820, 0.040, "triangle", 0.006, 0.008);
    playTone(484, 0.115, "square", 0.012, 0.0);
    playTone(968, 0.07, "square", 0.0035, 0.0);
  }

  function playFanfare(jackpot) {
    const notes = window.chaosFanfares[jackpot ? "jackpot" : "normal"];
    for (const [hz, duration, start, level] of notes) {
      playTone(hz, duration, "sawtooth", level, start);
    }
    if (jackpot) {
      playTone(4700, 0.72, "triangle", 0.012, 1.08);
      playTone(3136, 0.82, "triangle", 0.01, 1.06);
    } else {
      playTone(3136, 0.5, "triangle", 0.012, 0.46);
    }
  }

  function playBadPackSound() {

    const v = 0.045;

    // First horn (shorter)
    playDecayingTone(370, 0.55, "sawtooth", v, 0.0); // F#4-ish
    playDecayingTone(740, 0.4, "triangle", 0.01, 0.0); // harmonic layer

    // Second horn (longer, lower, sadder)
    playDecayingTone(277, 0.95, "sawtooth", v + 0.004, 0.38); // C#4-ish
    playDecayingTone(554, 0.7, "triangle", 0.01, 0.38); // harmonic
  }

  return {
    enable: getAudioContext,
    tick: playRouletteTick,
    win(effect) {
      if (effect === "badpack") playBadPackSound();
      else playFanfare(effect === "jackpot");
    }
  };
};
