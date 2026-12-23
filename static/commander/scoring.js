(() => {
  "use strict";
  const available = JSON.parse(document.currentScript?.dataset.scorers || "{}");
  const names = {local:"Deckadence", ...available};
  const storageKey = "commander.scorer";
  const channel = window.BroadcastChannel ? new BroadcastChannel("commander.keyStatus") : null;
  function onKeyChange(callback) {
    channel?.addEventListener("message",event=>{
      if (!["","vault"].includes(event.data)) return;
      setAvailable(Boolean(event.data));
      callback(event.data);
    });
  }
  function setAvailable(ready) {
    if (ready) names.scrycheck = "ScryCheck";
    else {
      delete names.scrycheck;
      try {
        if (localStorage.getItem(storageKey)==="scrycheck") localStorage.removeItem(storageKey);
        for (const key of Object.keys(sessionStorage)) {
          if (key.startsWith(storageKey+".") && sessionStorage.getItem(key)==="scrycheck") sessionStorage.removeItem(key);
        }
      } catch {}
    }
  }
  function allow(id) {
    return Object.hasOwn(names,id) && (id!=="scrycheck" ||
      window.confirm("ScryCheck can publish submitted decklists. Allow automatic scoring of complete decks, including future imports and edits, with ScryCheck?"));
  }
  // Carry a list's active scorer into its Builder tab without changing other lists.
  function read(scope="") {
    try {
      const id = scope ? sessionStorage.getItem(storageKey+"."+scope) : localStorage.getItem(storageKey);
      if (Object.hasOwn(names, id)) return id;
    } catch {}
    return scope ? read() : "local";
  }
  function save(id,scope="") {
    try {
      if (scope) sessionStorage.setItem(storageKey+"."+scope,id);
      else localStorage.setItem(storageKey, id);
    } catch {}
  }
  // Keys are submitted only to the local credential endpoint. The input has no
  // name so it is excluded from the general Settings form and its exports.
  function bindKey(panel, changed=()=>{}) {
    const input = panel.querySelector("input");
    if (!input) return;
    const saveButton = panel.querySelector("[data-save-key]");
    const removeButton = panel.querySelector("[data-remove-key]");
    const status = panel.querySelector("[role=status]");
    function render() {
      const saved = panel.dataset.source === "vault";
      saveButton.textContent = saved ? "Replace key" : "Save key";
      removeButton.hidden = !saved;
      status.textContent = saved ? "Key saved. ScryCheck is available for scoring." : "";
    }
    async function update(action) {
      if (input.disabled) return;
      if (action==="remove" && !window.confirm("Remove the key and clear ScryCheck as the default for any lists using it? Saved reports will be kept.")) return;
      const payload = {action};
      if (action==="save") {
        payload.key=input.value.trim();
        if (!payload.key) {
          status.textContent="Paste your ScryCheck API key first.";
          input.focus();
          return;
        }
      }
      input.disabled = saveButton.disabled = removeButton.disabled = true;
      status.textContent="Updating…";
      try {
        const response = await fetch(panel.dataset.url, {
          method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(payload)
        });
        const result = await response.json();
        if (!response.ok) {
          status.textContent=result.error || "Could not update the key.";
          return;
        }
        input.value="";
        panel.dataset.source=result.keySource;
        setAvailable(Boolean(result.keySource));
        render();
        if (action==="remove") status.textContent="Key removed. ScryCheck is hidden.";
        channel?.postMessage(result.keySource);
        changed(result.keySource);
      } catch {
        status.textContent="Could not confirm the change. Reopen Settings and try again.";
      } finally {
        input.disabled = saveButton.disabled = removeButton.disabled = false;
      }
    }
    render();
    saveButton.onclick=()=>update("save");
    removeButton.onclick=()=>update("remove");
    input.onkeydown=event=>{
      if (event.key==="Enter") { event.preventDefault(); update("save"); }
    };
  }
  window.CommanderScoring = {names, read, save, allow, setAvailable, bindKey, onKeyChange};
  const settings=document.querySelector("#section_commander_scoring .scoring-key");
  if (settings?.querySelector("input")) {
    bindKey(settings);
    window.addEventListener("pagehide",()=>{settings.querySelector("input").value="";});
    onKeyChange(source=>{
      settings.dataset.source=source;
      bindKey(settings);
    });
  }
})();
