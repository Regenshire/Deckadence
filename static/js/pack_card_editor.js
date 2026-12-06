// Shared card editing for saved packs, previews, opened packs, and the simulator.
(function () {
  function showMessage(message, isError) {
    if (window.iMomirToast) window.iMomirToast[isError ? "error" : "success"](message);
    else if (isError) window.alert(message);
  }

  function create(options) {
    const label = options.label || "pack";
    let revision = options.revision || "";
    let changed = false;
    let removing = false;
    const button = options.button || document.querySelector("[data-pack-add-cards]");
    const refresh = options.refresh || (() => window.location.reload());
    const payload = () => ({revision, ...(options.getPayload?.() || {})});
    function accept(result) {
      if (result.revision !== undefined) revision = result.revision;
      changed = true;
      options.onChange?.(result);
      document.querySelectorAll("[data-pack-card-count]").forEach(el => el.textContent = result.total_cards);
    }
    const modal = window.iMomirCardSearchModal.init({
      searchUrl: "/card-library/search",
      addUrl: options.url,
      getAddPayload: () => ({...payload(), action: "add"}),
      getAddSubtitle: () => `Choose cards and printings to add to this ${label}.`,
      showMessage,
      onAddResponse: accept,
      onClose: () => {
        if (!changed) return;
        changed = false;
        Promise.resolve(refresh()).catch(error => showMessage(error.message, true));
      },
    });
    button?.addEventListener("click", () => {
      if (options.canEdit && !options.canEdit()) return;
      modal.openAddCards();
      // Importing a collection list is not part of pack editing.
      document.getElementById("customDraftBulkImportToggleButton")?.classList.add("hidden");
    });

    async function remove(card) {
      if (removing || (options.canEdit && !options.canEdit())) return;
      removing = true;
      try {
        const cardName = card.dataset.cardName || "this card";
        const requestPayload = {...payload(), ...(options.getRemovePayload?.(card) || {}),
          action: "remove", card_id: card.dataset.packCardId};
        const quantity = Number(card.dataset.quantity) || 1;
        const message = `Remove ${quantity > 1 ? 'all ' + quantity + ' copies' : 'one copy'} of “${cardName}” from this ${label}?`;
        const confirmed = window.iMomirConfirm
          ? await window.iMomirConfirm.show({title: `Remove card from ${label}?`, message,
              confirmText: "Remove", cancelText: "Cancel", danger: true})
          : window.confirm(message);
        if (!confirmed) return;
        const response = await fetch(options.url, {method: "POST",
          headers: {"Content-Type": "application/json", Accept: "application/json"},
          body: JSON.stringify(requestPayload)});
        const result = await response.json();
        if (!response.ok || !result.ok) throw new Error(result.message || "Could not remove this card.");
        accept(result);
        changed = false;
        await refresh();
        showMessage(result.message, false);
      } finally {
        removing = false;
      }
    }

    if (!options.existingMenu) {
      window.iMomirCardContextMenu.bind({
        menu: "packCardEditorMenu",
        root: options.root || document,
        targetSelector: "[data-pack-card-id]",
        onAction: (action, card) => action === "remove-card" ? remove(card) : undefined,
        onError: error => showMessage(error.message, true),
      });
    }
    return {remove, setRevision: value => {revision = value || "";}};
  }

  window.DeckadencePackEditor = {create};
  document.addEventListener("DOMContentLoaded", () => {
    const screen = document.querySelector("[data-pack-edit-url]");
    if (!screen) return;
    window.DeckadencePackEditor.current = create({
      url: screen.dataset.packEditUrl,
      revision: screen.dataset.packEditRevision,
      label: screen.dataset.cardCollectionLabel || "pack",
      root: screen,
      existingMenu: Boolean(document.getElementById("campaignPackCardContextMenu")),
    });
  });
})();
