// Server lifetime is independent of browser tabs. Only a local user can stop it.
(() => {
  "use strict";
  const guards = new Set();
  window.DeckadenceLifecycle = {
    registerLeaveGuard(guard) { guards.add(guard); return () => guards.delete(guard); },
  };
  document.addEventListener("DOMContentLoaded", () => {
    const button = document.getElementById("appPowerOffButton");
    const dialog = document.getElementById("appPowerDialog");
    if (!dialog) return;
    const title = dialog.querySelector("h2"), message = dialog.querySelector("[data-power-message]");
    const confirm = dialog.querySelector("[data-power-confirm]"), cancel = dialog.querySelector("[data-power-cancel]");
    const token = document.querySelector('meta[name="deckadence-power-token"]')?.content;
    const runId = dialog.dataset.runId;
    const dirty = new Set();
    let pending = false, stopping = false, observed = false, polling = false;
    const base = "/maintenance/lifecycle";
    document.addEventListener("input", event => {
      const field = event.target;
      if (field.matches?.("input:not([type=search]),textarea,select") && !dialog.contains(field)) dirty.add(field);
    });
    document.addEventListener("change", event => {
      const field = event.target;
      if (field.matches?.("input,textarea,select") && !dialog.contains(field)) dirty.add(field);
    });
    function show(heading, text, view = "confirm") {
      const changed = dialog.dataset.view !== view;
      dialog.dataset.view = view;
      if (title.textContent !== heading) title.textContent = heading;
      if (message.textContent !== text) message.textContent = text;
      if (!dialog.open) dialog.showModal();
      if (changed && view !== "confirm") title.focus({preventScroll: true});
    }
    function showStopping() {
      show("Turning off…", "Just a moment.", "stopping");
    }
    function showStopped() {
      show("Deckadence is off", "You can close this tab.", "off");
    }
    function controls() {
      confirm.hidden = stopping || !token || !button || button.disabled;
      confirm.disabled = pending;
      cancel.hidden = stopping;
      cancel.disabled = pending;
    }
    async function readHealth() {
      const response = await fetch(base + "/health", {cache: "no-store", signal: AbortSignal.timeout(4000)});
      if (!response.ok) throw new Error("No status response");
      const state = await response.json();
      if (state.application !== "deckadence") throw new Error("Different application");
      return state;
    }
    async function poll() {
      if (polling || (document.hidden && !stopping)) return;
      polling = true;
      try {
        const state = await readHealth();
        if (state.run_id !== runId) {
          stopping = true;
          show("Deckadence restarted", "Reload this page to reconnect before making further changes.");
        } else if (["stopping", "stopped"].includes(state.state)) {
          stopping = true; observed = true;
          if (state.state === "stopped") showStopped();
          else showStopping();
        } else if (stopping && observed && state.state === "running") {
          stopping = false; pending = false; observed = false;
          show("Deckadence is still running", state.message);
        }
      } catch (_) {
        if (stopping && observed) {
          showStopped();
        }
      } finally { polling = false; controls(); }
    }
    button?.addEventListener("click", () => {
      if (pending || stopping) return;
      show("Power off Deckadence?", "This will turn off Deckadence.");
      controls(); cancel.focus();
    });
    cancel.addEventListener("click", () => dialog.close());
    dialog.addEventListener("cancel", event => { if (pending || stopping) event.preventDefault(); });
    confirm.addEventListener("click", async () => {
      if (pending || stopping) return;
      pending = true; controls();
      try {
        // Existing editors keep ownership of their Save/Discard/Cancel flow.
        if (document.querySelector('dialog[open]:not(#appPowerDialog)')) {
          throw new Error("Finish saving or close the open editor, then try Power Off again.");
        }
        for (const guard of guards) {
          if (await guard() === false) throw new Error("Power Off cancelled. Finish your current edits first.");
        }
        if ([...dirty].some(field => field.isConnected) && !window.confirm("This tab has edited fields. Any unsaved changes will be discarded. Power off anyway?")) {
          dialog.close(); return;
        }
        const response = await fetch(base + "/power-off", {method: "POST", cache: "no-store",
          headers: {"X-Deckadence-Power-Token": token}, signal: AbortSignal.timeout(10000)});
        const result = await response.json();
        if (!response.ok || !result.ok) throw new Error(result.message || "Power Off was not accepted.");
        stopping = true; observed = true;
        showStopping();
        void poll();
      } catch (error) {
        if (["TypeError", "AbortError", "TimeoutError"].includes(error.name)) {
          show("Shutdown status uncertain", "No confirmation was received. Check the application console; the server may already be stopping.");
          void poll();
        } else show("Deckadence is still running", error.message);
      } finally { pending = false; controls(); }
    });
    setInterval(poll, 2000);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) void poll(); });
  });
})();
