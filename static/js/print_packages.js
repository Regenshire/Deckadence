(function () {
  const showError = error => window.iMomirToast ? window.iMomirToast.error(error.message) : window.alert(error.message);
  async function post(url, data) {
    const form = data instanceof FormData;
    const response = await fetch(url, {method:"POST", headers:form ? {Accept:"application/json"} :
      {Accept:"application/json", "Content-Type":"application/json"}, body:form ? data : JSON.stringify(data)});
    let result;
    try {result = await response.json();} catch (_) {throw new Error("The request could not be completed. Please try again.");}
    if (!response.ok || !result.ok) throw new Error(result.message || "Could not save the custom print run.");
    return result;
  }
  document.querySelectorAll('[data-package-quantity-url]').forEach(control => {
    const card = control.closest('.chaos-pack-view-card');
    const input = control.querySelector('input');
    const buttons = [...control.querySelectorAll('button')];
    let busy = false;
    function sync() {
      const quantity = Number(card.dataset.quantity) || 1;
      input.value = quantity;
      input.disabled = busy;
      buttons.forEach(button => button.disabled = busy ||
        (Number(button.dataset.quantityStep) < 0 ? quantity <= 1 : quantity >= 10000));
      control.setAttribute('aria-busy', String(busy));
    }
    async function save(quantity) {
      if (busy) return;
      if (!Number.isInteger(quantity) || quantity < 1 || quantity > 10000) {
        sync(); showError(new Error('Quantity must be a whole number from 1 to 10,000.')); return;
      }
      if (quantity === Number(card.dataset.quantity)) return;
      busy = true; sync();
      try {
        const result = await post(control.dataset.packageQuantityUrl, {quantity});
        card.dataset.quantity = String(result.quantity);
        document.querySelectorAll('[data-pack-card-count]').forEach(el => el.textContent = result.total_cards);
      } catch (error) {showError(error);} finally {busy = false; sync();}
    }
    input.addEventListener('change', () => save(Number(input.value)));
    control.addEventListener('click', event => {
      const button = event.target.closest('[data-quantity-step]');
      if (button) save(Number(card.dataset.quantity) + Number(button.dataset.quantityStep));
    });
    control.addEventListener('contextmenu', event => event.stopPropagation());
  });
  // Changing the finish can combine this printing with an existing quantity group.
  document.addEventListener('imomir:card-image-refreshed', event => {
    if (event.detail?.foilUpdateUrl?.includes('/print-packages/') &&
        event.detail.foilUpdateUrl.includes('all_copies=1')) window.location.reload();
  });
  document.querySelectorAll("[data-package-create], [data-package-rename]").forEach(form => {
    form.addEventListener("submit", async event => {
      event.preventDefault();
      const button = form.querySelector('[type="submit"]');
      if (button.disabled) return;
      button.disabled = true;
      const dialog = form.closest('dialog');
      if (dialog) dialog.dataset.busy = 'true';
      const status = form.querySelector(".print-package-status");
      status.textContent = "Saving…";
      status.dataset.error = "false";
      try {
        const result = await post(form.action, {name:new FormData(form).get("name")});
        if (result.view_url) window.location.assign(result.view_url);
        else window.location.reload();
      } catch (error) {
        status.textContent = error.message; status.dataset.error = "true"; button.disabled = false;
        if (dialog) dialog.dataset.busy = 'false';
      }
    });
  });
  document.querySelectorAll("[data-package-dialog]").forEach(button => button.addEventListener("click", () => {
    document.getElementById(button.dataset.packageDialog)?.showModal();
  }));
  document.querySelectorAll("[data-package-close]").forEach(button => button.addEventListener("click", () => {
    const dialog = button.closest("dialog");
    if (dialog.dataset.busy !== "true") dialog.close();
  }));
  document.querySelectorAll(".print-package-dialog").forEach(dialog => dialog.addEventListener("cancel", event => {
    if (dialog.dataset.busy === "true") event.preventDefault();
  }));
  document.querySelectorAll("[data-package-copy], [data-package-delete]").forEach(button => button.addEventListener("click", async () => {
    if (button.disabled) return;
    const controls = [...button.parentElement.querySelectorAll('button')];
    controls.forEach(control => control.disabled = true);
    const original = button.innerHTML;
    const copying = Boolean(button.dataset.packageCopy);
    try {
      if (!copying) {
        const name = button.dataset.packageDeleteName;
        const confirmed = await window.iMomirConfirm.show({title:"Delete print run?",
          message:name ? `Delete “${name}” and its saved card list? This cannot be undone.` :
            "Delete this saved print run and its card list? This cannot be undone.",
          confirmText:"Delete", cancelText:"Cancel", danger:true});
        if (!confirmed) return;
      }
      button.textContent = copying ? 'Copying…' : 'Deleting…';
      button.setAttribute('aria-busy', 'true');
      const result = await post(button.dataset.packageCopy || button.dataset.packageDelete, {});
      window.location.assign(result.view_url);
    } catch (error) {showError(error);} finally {
      controls.forEach(control => control.disabled = false);
      button.innerHTML = original;
      button.removeAttribute('aria-busy');
    }
  }));
  document.getElementById("packageFilter")?.addEventListener("input", event => {
    const term = event.target.value.trim().toLocaleLowerCase();
    let visible = 0;
    document.querySelectorAll("[data-package-name]").forEach(tile => {
      tile.hidden = !tile.dataset.packageName.toLocaleLowerCase().includes(term);
      if (!tile.hidden) visible++;
    });
    document.getElementById("packageNoMatches").hidden = visible > 0;
  });
  document.querySelectorAll(".print-package-history time").forEach(time => {
    const date = new Date(time.dateTime);
    if (!Number.isNaN(date.getTime())) time.textContent = date.toLocaleString();
  });
  document.querySelectorAll("time[data-package-date]").forEach(time => {
    const date = new Date(time.dateTime);
    if (!Number.isNaN(date.getTime())) time.textContent = date.toLocaleDateString(undefined, {year:"numeric",month:"short",day:"numeric"});
  });

  const form = document.getElementById("packageImportForm");
  if (!form) return;
  const dialog = form.closest("dialog");
  const results = document.getElementById("packageImportResults");
  const add = document.getElementById("packageImportAdd");
  const status = form.querySelector(".print-package-status");
  let previewReady = false;
  function invalidate() {
    previewReady = false; add.disabled = true; results.hidden = true; status.textContent = "";
  }
  form.querySelector("textarea").addEventListener("input", invalidate);
  form.querySelector('[type="file"]').addEventListener("change", invalidate);
  function row(text) {const li = document.createElement("li");li.textContent = text;return li;}
  async function importList(action) {
    if (dialog.dataset.busy === "true" || (action === "add" && !previewReady)) return;
    const data = new FormData(form);
    data.set("action", action);
    if (action === "preview") previewReady = false;
    dialog.dataset.busy = "true";
    const controls = [...form.querySelectorAll("button,input,textarea")];
    controls.forEach(el => el.disabled = true);
    status.dataset.error = "false";
    status.textContent = action === "add" ? "Adding cards…" : "Checking the card list…";
    try {
      const result = await post(form.action, data);
      if (action === "add") {window.location.reload();return;}
      results.replaceChildren();
      const summary = document.createElement("p");
      summary.textContent = `${result.card_count} cards ready to add.`;
      results.append(summary);
      const matches = document.createElement("ul");
      result.matches.forEach(card => matches.append(row(`${card.quantity} × ${card.card_name} (${card.set_code}) ${card.collector_number}`)));
      results.append(matches);
      if (result.unmatched.length) {
        const warning = document.createElement("p");
        warning.textContent = "These entries could not be matched and will not be added:";
        results.append(warning);
        const missing = document.createElement("ul");
        result.unmatched.forEach(card => missing.append(row(`${card.quantity} × ${card.card_name}`)));
        results.append(missing);
      }
      results.hidden = false;
      previewReady = result.card_count > 0;
      add.textContent = `Add ${result.card_count} ${result.unmatched.length ? "matched " : ""}cards`;
      status.textContent = previewReady ? "Review the printings, then add them to this print run." : "Correct the list and preview it again.";
    } catch (error) {status.textContent = error.message;status.dataset.error = "true";}
    finally {dialog.dataset.busy = "false";controls.forEach(el => el.disabled = false);add.disabled = !previewReady;}
  }
  form.addEventListener("submit", event => {event.preventDefault();importList("preview");});
  add.addEventListener("click", () => importList("add"));
})();
