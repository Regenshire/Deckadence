// Feedback is a subscriber to accepted scans. It never owns the camera, the
// recognition queue, phone acknowledgement, or the catalogue transaction.
(() => {
  "use strict";
  const assets = new URL("sounds/", document.currentScript.src);
  const names = ["scan", "silver", "gold", "mythic"];
  const preference = "deckadence.scanner.sound";
  const prices = window.CataloguePrices;

  window.createScanSounds = function (host) {
    const master = host.dataset.sound !== "0";
    let volume = 55, enabled = master;
    try {
      const settings = JSON.parse(localStorage.getItem(preference));
      if (Number.isInteger(settings?.volume)) volume = Math.max(0, Math.min(100, settings.volume));
      if (typeof settings?.enabled === "boolean") enabled = master && settings.enabled;
    } catch { /* Storage may be disabled. */ }

    let context, output, loading, clip, ticket;
    const buffers = [];
    const audible = () => enabled && volume > 0;
    async function prepare() {
      // Called within the user's open or settings gesture. Nothing awaits
      // this from the capture path. Load one small file at a time.
      try {
        if (!master) return;
        if (!context) {
          context = new (window.AudioContext || window.webkitAudioContext)();
          output = context.createGain();
          output.connect(context.destination);
        }
        if (context.state === "suspended") context.resume().catch(() => {});
        if (loading) return;
        loading = true;
        try {
          for (const [i, name] of names.entries()) {
            if (buffers[i]) continue;
            try {
              const response = await fetch(new URL(name + ".mp3" + (name === "mythic" ? "?v=bonus-heart-1" : ""), assets), {priority:"low"});
              if (response.ok) buffers[i] = await context.decodeAudioData(await response.arrayBuffer());
            } catch { /* Missing effects leave scanning available. */ }
          }
        } finally { loading = false; }
      } catch { /* Some browsers or devices have no audio output. */ }
    }
    function silence() {
      if (ticket) clearTimeout(ticket.timer);
      ticket = null;
      try { clip?.stop(); } catch { /* Finished already. */ }
      clip = null;
    }
    function play(index, level) {
      if (context?.state !== "running" || !level || document.hidden) return;
      const buffer = buffers[index] || buffers[0];
      if (!buffer) return;
      try {
        silence();
        output.gain.value = level / 100;
        clip = context.createBufferSource();
        clip.buffer = buffer;
        clip.connect(output);
        clip.start();
      } catch { /* Audio errors must not interrupt recognition. */ }
    }
    function deliver(pending, cents) {
      if (!pending || pending !== ticket) return;
      clearTimeout(pending.timer);
      ticket = null;
      if (audible() && pending.valid() && performance.now() < pending.expires) {
        play(prices.tier(cents), volume);
      }
    }

    // A cached quote can play immediately. Give a new local quote up to
    // 90 ms, then use the ordinary scan cue once, even on a very slow link.
    function tryPrice() {
      if (!ticket) return;
      if (!ticket.uid) return deliver(ticket, null);
      const quote = prices.get(ticket.uid, ticket.finish);
      if (performance.now() >= ticket.deadline || !prices.enabled) deliver(ticket, null);
      else if (quote.cents != null || !quote.pending) deliver(ticket, quote.cents);
    }
    prices.subscribe(tryPrice);
    function accepted(uid, finish, valid) {
      if (!audible() || !context || !output) return;
      if (ticket) clearTimeout(ticket.timer);
      const time = performance.now();
      const pending = ticket = {uid, finish, valid, deadline:time + 90, expires:time + 250};
      pending.timer = setTimeout(() => deliver(pending, null), 90);
      setTimeout(tryPrice, 0);
    }
    function close() { silence(); }
    function configure(on, value) {
      enabled = master && on;
      volume = Math.min(100, Math.max(0, value));
      try { localStorage.setItem(preference, JSON.stringify({enabled,volume})); } catch {}
      if (audible()) prepare(); else close();
    }
    return {accepted, close, configure, master,
      get enabled() { return enabled; }, get volume() { return volume; },
      open() { if (audible()) prepare(); },
      preview(index, level = volume) { prepare().then(() => play(index, level)).catch(() => {}); }
    };
  };
})();
