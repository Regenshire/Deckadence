(() => {
  "use strict";
  const byId = id => document.getElementById(id);
  const api = window.draftTvApi(document.body.dataset.tvUrl, "viewer");
  if (location.hash) {
    api.key = location.hash.slice(1);
    history.replaceState(null, "", location.pathname);
  }

  const stage = byId("tvStage");
  const qr = byId("tvQr");
  const scan = byId("tvScan");
  qr.onload = () => { qr.hidden = scan.hidden = false; };
  qr.onerror = () => { qr.hidden = scan.hidden = true; };
  const sound = window.createDraftTvSounds(document.body.dataset.sound === "1", 1.4);
  const reveal = window.createDraftReveal(stage, sound);
  const audio = byId("tvAudio");
  const disconnect = document.createElement("button");
  disconnect.id = "tvDisconnect";
  disconnect.type = "button";
  disconnect.textContent = "Disconnect & show code";
  disconnect.hidden = true;
  audio.after(disconnect);
  const events = [];
  let revision = null;
  let hold;
  let spinning = false;
  let controlsTimer;
  let controllerAway = false;

  // Silk and other browsers can require a remote click to start Web Audio.
  function enableSound() {
    const context = sound.enable();
    if (!context) return;
    const update = () => { audio.hidden = context.state === "running"; };
    context.onstatechange = update;
    update();
  }
  audio.addEventListener("click", enableSound);
  enableSound();

  // Keep the stage clear until the viewer asks for controls or the phone goes quiet.
  function showControls() {
    if (stage.hidden) return;
    disconnect.hidden = false;
    clearTimeout(controlsTimer);
    controlsTimer = setTimeout(() => {
      controlsTimer = null;
      disconnect.hidden = !controllerAway;
    }, 8000);
  }
  stage.addEventListener("click", showControls);
  document.addEventListener("keydown", e => {
    const select = e.key === "Enter" || e.key === "Select";
    if (!audio.hidden && select && e.target !== disconnect) {
      e.preventDefault();
      enableSound();
      return;
    }
    if (stage.hidden || (!select && !e.key.startsWith("Arrow"))) return;
    if (e.repeat) { e.preventDefault(); return; }
    e.preventDefault();
    if (e.target === disconnect && select) return disconnect.click();
    showControls();
    disconnect.focus();
  });
  disconnect.addEventListener("click", () => {
    // Detach locally even if the server is unreachable. An unseen screen expires on its own.
    api.send("leave", {}).catch(() => {});
    api.key = "";
    reset();
  });

  function theme(id) {
    const root = document.documentElement;
    if (root.dataset.theme === id) return;
    const palette = window.DeckadenceThemeCatalog.find(t => t.id === id);
    if (!palette) return;
    root.dataset.theme = id;
    root.dataset.themeScheme = palette.scheme;
    for (const [name, value] of Object.entries(palette.colors)) {
      root.style.setProperty("--" + name, value);
    }
  }

  function next() {
    if (spinning) return;
    while (events.length) {
      const {state, animate} = events.shift();
      theme(state.theme);
      reveal.identity(state);
      byId("tvIdle").hidden = Boolean(state.packs || state.empty);
      byId("tvEmpty").hidden = !state.empty;
      if (!state.packs) {
        if (state.empty) {
          reveal.stop();
          stage.classList.add("idle");
          byId("tvEmpty").textContent = state.empty === "exhausted"
            ? "No packs left in this draft." : "No packs in this campaign.";
          continue;
        }
        const returning = reveal.toIdle(byId("tvIdle").querySelector(".chaos-draft-spin-logo"));
        if (returning) {
          // Preserve a new spin queued while this viewer was finishing a result.
          spinning = true;
          returning.then(completed => {
            if (!completed) return; // A disconnect cleared this session.
            spinning = false;
            next();
          });
          return;
        }
        continue;
      }

      stage.classList.remove("idle");
      spinning = animate;
      if (animate) {
        sound.setProfile(state.soundProfile);
        if (sound.enable()?.state === "running") sound.press();
      }
      reveal.play(state, animate, () => {
        if (!animate) return;
        // Keep the result visible if the phone has already advanced.
        hold = setTimeout(() => { spinning = false; next(); }, 2600);
      });
      if (spinning) return;
    }
  }

  function reset() {
    reveal.stop();
    sound.stop();
    enableSound();
    clearTimeout(hold);
    clearTimeout(controlsTimer);
    controlsTimer = null;
    controllerAway = false;
    disconnect.hidden = true;
    spinning = false;
    revision = null;
    events.length = 0;
    stage.hidden = true;
    byId("tvPair").hidden = false;
    byId("tvCode").textContent = "····";
    qr.hidden = scan.hidden = true;
    qr.removeAttribute("src");
    theme("dark");
  }

  async function poll() {
    let delay = 500;
    const viewer = api.key;
    try {
      const data = await api.send("screen", {since:revision});
      if (viewer !== api.key) return;
      byId("tvOffline").hidden = true;
      if (data.code) {
        api.key = data.viewer;
        if (revision === null) {
          byId("tvCode").textContent = data.code;
          if (data.qr) qr.src = data.qr;
        }
      } else {
        if (stage.hidden && document.body.dataset.musicUrl) {
          sound.loop(document.body.dataset.musicUrl, api.key);
        }
        byId("tvPair").hidden = true;
        byId("tvStage").hidden = false;
        controllerAway = Boolean(data.controllerAway);
        disconnect.hidden = !controllerAway && !controlsTimer;
        events.push(...data.events);
        next();
      }
      revision = data.revision;
    } catch (e) {
      if (viewer !== api.key) return;
      if (e.status === 410) {
        api.key = "";
        reset();
        delay = 0;
      } else {
        byId("tvOffline").hidden = false;
        delay = 2000;
      }
    } finally {
      setTimeout(poll, delay);
    }
  }
  poll();
})();
