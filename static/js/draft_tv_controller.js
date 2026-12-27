// The phone remains the only draft controller. Mirror successful changes in order.
(() => {
  const icon = document.getElementById("draftTvButton");
  const dialog = document.getElementById("draftTvDialog");
  const api = window.draftTvApi(dialog.dataset.url, "controller");
  const player = document.getElementById("campaignPlayerSelect");
  const pin = document.getElementById("draftTvCode");
  const error = document.getElementById("draftTvError");
  const status = dialog.querySelector("[data-status]");
  let current = {...appearance(), empty:document.getElementById("chaosDraftScreen").dataset.emptyState};
  let queue = Promise.resolve();
  const pageId = Date.now().toString(36);
  let serial = 0;

  function appearance() {
    const selected = player?.selectedOptions[0]?.dataset;
    return {
      campaignMode: Boolean(player),
      draft: document.querySelector(".campaign-draft-number-chip")?.textContent.trim() || "",
      player: selected?.playerName || "",
      portrait: selected?.portrait || "",
      theme: document.documentElement.dataset.theme || "dark"
    };
  }

  function refresh(online = true) {
    const paired = Boolean(api.key);
    const label = !paired ? "Broadcast to TV" : online ? "TV connected" : "Waiting for TV";
    icon.title = label;
    icon.setAttribute("aria-label", label);
    icon.setAttribute("aria-pressed", String(paired));
    dialog.querySelector("[data-pair]").hidden = paired;
    dialog.querySelector("[data-live]").hidden = !paired;
    status.textContent = label;
  }

  function report(e) {
    if (e.status === 410) api.key = "";
    refresh(false);
    error.textContent = e.status ? e.message : "Cannot reach Deckadence. Check the connection and try again.";
  }

  function publish(state, spin = false) {
    current = state;
    if (!api.key) return;
    const owner = api.key;
    const event = spin ? pageId + "-" + (++serial) : "";
    queue = queue.then(async () => {
      if (owner !== api.key) return;
      try {
        const data = await api.send("controller", {state, event});
        if (owner === api.key) refresh(data.online);
      } catch (e) {
        if (owner === api.key) report(e);
      }
    });
  }

  window.draftTV = {
    get paired() { return Boolean(api.key); },
    appearance,
    idle(empty = "") {
      const state = {...appearance(), empty};
      publish(state);
      document.dispatchEvent(new CustomEvent("deckadence:draft-idle", {detail: state}));
    },
    spin(result, effect) {
      const state = {
        ...appearance(), effect,
        packs: result.display_packs.map(pack => ({name:pack.display_name, image:pack.image_src})),
        stop: result.winning_stop_index, count: result.opened_pack_total_cards,
        soundProfile: document.getElementById("chaosDraftScreen").dataset.soundProfile,
        booster: result.winning_pack.booster_name,
        setCode: result.winning_pack.set_code
      };
      publish(state, true);
      return state;
    }
  };

  async function connect(localTab, pairToken = "") {
    error.textContent = "";
    const tab = localTab && window.open("about:blank", "_blank");
    if (localTab && !tab) {
      error.textContent = "Allow pop-ups for Deckadence to open a TV display.";
      return;
    }
    if (tab) tab.opener = null;
    const buttons = dialog.querySelectorAll("[data-pair] button");
    buttons.forEach(button => button.disabled = true);
    try {
      const result = await api.send("connect", {localTab, code:pin.value, pairToken, state:current});
      if (tab) tab.location.replace(dialog.dataset.url + "#" + result.viewer);
      api.key = result.owner;
      refresh();
      dialog.close();
    } catch (e) {
      if (tab) tab.close();
      report(e);
      if (pairToken) {
        if (e.status === 403) {
          error.textContent = "That QR code is no longer active. Scan the current QR code or enter the four digits on the TV.";
        }
        if (!dialog.open) dialog.showModal();
      }
      pin.select();
    } finally {
      buttons.forEach(button => button.disabled = false);
    }
  }

  icon.addEventListener("click", () => {
    pin.value = "";
    error.textContent = "";
    dialog.querySelector("[data-already-connected]").hidden = true;
    checkConnection();
    dialog.showModal();
    if (!api.key) pin.focus();
  });
  dialog.querySelector("[data-close]").onclick = () => dialog.close();
  dialog.querySelector("form").onsubmit = e => { e.preventDefault(); connect(false); };
  dialog.querySelector("[data-open]").onclick = () => connect(true);
  dialog.querySelector("[data-stop]").onclick = async () => {
    const owner = api.key;
    try {
      await api.send("controller", {stop:true});
      if (owner !== api.key) return;
      api.key = "";
      refresh();
      dialog.close();
    } catch (e) {
      if (owner === api.key) report(e);
    }
  };

  // Resume with a heartbeat only. Publishing idle here would erase the last reveal.
  async function checkConnection() {
    const owner = api.key;
    if (!owner) return refresh();
    try {
      const data = await api.send("controller", {});
      if (api.key === owner) {
        refresh(data.online);
        error.textContent = "";
      }
    } catch (e) {
      if (api.key === owner) report(e);
    }
  }
  async function openController() {
    const scan = location.hash.match(/^#tv-pair=([A-Za-z0-9_-]{22})$/);
    if (scan) history.replaceState(history.state, "", location.pathname + location.search);
    await checkConnection();
    if (!scan) return;
    if (api.key) {
      // Leave an existing broadcast intact if the phone scans a different screen.
      dialog.querySelector("[data-already-connected]").hidden = false;
      if (!dialog.open) dialog.showModal();
      return;
    }
    await connect(false, scan[1]);
  }
  refresh();
  openController();
  window.addEventListener("hashchange", openController);
  window.addEventListener("storage", event => {
    if (!event.key || event.key === api.storageKey) checkConnection();
  });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) checkConnection();
  });
  setInterval(checkConnection, 10000);
})();
