// Single selection in the catalogue's Add Cards gallery, scoped to one capture.
window.DeckadenceDisplaySettings = {cardSizePercentages: JSON.parse(document.body.dataset.sizes)};
document.addEventListener("DOMContentLoaded", () => {
  const $ = id => document.getElementById("customDraft" + id);
  const bridge = window.parent.scannerPicker;
  if (!bridge) return;
  const picker = window.iMomirCardSearchModal.init({
    searchUrl: document.body.dataset.search,
    onSelectImage(card) {
      bridge.select(window, {
        uid: card.card_uuid, name: card.card_name, set: card.set_name,
        code: card.set_code, no: card.collector_number, rarity: card.rarity,
        preview: card.image_src, implicitFinish: card.implicitFinish, surge: card.surge,
        printingId: card.printingId, foilLabel: card.foilLabel
      });
    },
    onClose: () => bridge.close(window)
  });
  picker.openAddCards();
  $("SearchTitle").textContent = "Change card";
  document.querySelector(".card-search-heading-copy .page-subtitle").textContent =
    "Choose the correct card and printing for this scan. Quantity and destination stay the same.";
  $("SearchEmpty").querySelector("h3").textContent = "Find the correct card";
  // The shared single-select mode normally picks a card back. Its selection
  // label is refreshed whenever the gallery, preview or selection changes.
  const apply = $("AddSelectedButton");
  const nameAction = () => {
    if (apply.textContent !== "Use this card") apply.textContent = "Use this card";
  };
  new MutationObserver(nameAction).observe(apply, {childList:true});
  nameAction();
});
