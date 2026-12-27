// Distance is measured in pack widths. The renderer wraps indices only when
// looking up art, so changing the number of packs never changes wheel speed.
window.createChaosSpin = function (tick) {
  const durationMs = 9000;
  const coastMs = 6500;
  const cruiseSpeed = .0108; // 10.8 packs per second
  let previous;
  return {
    durationMs,
    speed: 1,
    remaining(elapsedMs) {
      const left = Math.max(0, durationMs - elapsedMs);
      const x = Math.min(1, left / coastMs);
      // Integrate v(x) = x + x^2 - x^3 backwards from the selected pack.
      // Acceleration is zero at the cruise join. Speed reaches zero at center.
      this.speed = x + x*x - x*x*x;
      const coast = coastMs * (x*x / 2 + x**3 / 3 - x**4 / 4);
      const distance = cruiseSpeed * (Math.max(0, left - coastMs) + coast);
      const slot = Math.round(distance);
      if (previous !== undefined && slot < previous) tick(this.speed);
      previous = slot;
      return distance;
    }
  };
};
