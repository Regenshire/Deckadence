// Audition the same wheel timing and audio as a real spin, without opening a pack.
(() => {
  "use strict";
  const panel = document.getElementById("section_chaos_sounds");
  const enabled = panel.querySelector('[name="sound_enabled"]');
  const buttons = panel.querySelectorAll("[data-preview]");
  const status = panel.querySelector('[role="status"]');
  let active, sound, frame, timer;

  function stop() {
    cancelAnimationFrame(frame);
    clearTimeout(timer);
    sound?.stop();
    if (active) {
      active.querySelector("i").className = "fa-solid fa-play";
      active.querySelector("span").textContent = active.dataset.label;
    }
    active = sound = null;
    for (const button of buttons) button.disabled = !enabled.checked;
    status.textContent = enabled.checked ? "" : "Turn on sound to preview a profile.";
  }

  async function preview(button) {
    const wasPlaying = active === button;
    stop();
    if (wasPlaying || !enabled.checked) return;
    active = button;
    button.querySelector("i").className = "fa-solid fa-stop";
    button.querySelector("span").textContent = "Stop preview";
    const profile = panel.querySelector('[name="chaos_sound_profile"]:checked').value;
    const player = sound = window.createDraftTvSounds(true, 1, profile);
    const context = player.enable();
    if (context?.state === "suspended") await context.resume().catch(() => {});
    if (sound !== player) return;
    if (context?.state !== "running") {
      stop();
      status.textContent = "Audio is unavailable in this browser.";
      return;
    }
    if (button.dataset.preview === "jackpot") {
      player.win("neon", "jackpot");
      timer = setTimeout(stop, 2900);
      return;
    }

    player.press();
    timer = setTimeout(() => {
      player.start();
      const spin = window.createChaosSpin(player.tick);
      const start = performance.now();
      function advance(now) {
        const elapsed = Math.max(0, now - start);
        spin.remaining(elapsed);
        if (elapsed < spin.durationMs) frame = requestAnimationFrame(advance);
        else {
          player.win("neon", "normal");
          timer = setTimeout(stop, 2700);
        }
      }
      advance(start);
    }, 180);
  }

  for (const button of buttons) {
    button.dataset.label = button.querySelector("span").textContent;
    button.addEventListener("click", () => preview(button));
  }
  panel.addEventListener("change", stop);
  panel.querySelector(".collapsible-header").addEventListener("click", stop);
  window.addEventListener("pagehide", stop);
  stop();
})();
