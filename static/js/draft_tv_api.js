// A controller can return in a new tab. Each TV tab still gets its own display.
window.draftTvApi = function (base, role) {
  const storageKey = "deckadence.draft.tv." + role;
  const controller = role === "controller";
  let storage;
  let key = "";
  try {
    storage = controller ? localStorage : sessionStorage;
    key = storage.getItem(storageKey) || "";
    if (controller) {
      // Keep an existing pairing when an older controller tab is refreshed.
      const legacy = sessionStorage.getItem(storageKey);
      if (!key && legacy) {
        storage.setItem(storageKey, legacy);
        key = legacy;
      }
      if (legacy) sessionStorage.removeItem(storageKey);
    }
  } catch (_) {
    try {
      storage = sessionStorage;
      key = storage.getItem(storageKey) || "";
    } catch (_) { storage = null; }
  }
  return {
    storageKey,
    get key() {
      // Other tabs can stop or replace the broadcast while this tab is asleep.
      try { if (controller && storage) key = storage.getItem(storageKey) || ""; } catch (_) {}
      return key;
    },
    set key(value) {
      key = value;
      try {
        if (key) storage?.setItem(storageKey, key);
        else storage?.removeItem(storageKey);
      } catch (_) { storage = null; }
    },
    async send(action, body) {
      const abort = new AbortController();
      const timer = setTimeout(() => abort.abort(), 6000);
      try {
        const response = await fetch(base + "/" + action, {
          method: "POST", cache: "no-store", signal: abort.signal,
          headers: {"Content-Type":"application/json", "X-Draft-TV":this.key},
          body: JSON.stringify(body)
        });
        const data = await response.json();
        if (!response.ok) throw Object.assign(new Error(data.message), {status: response.status});
        return data;
      } finally {
        clearTimeout(timer);
      }
    }
  };
};
