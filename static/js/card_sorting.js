// Shared card ordering for pack contents, draft packs and print packages.
(() => {
  "use strict";
  const numeric = value => value === null || value === undefined || value === "" || typeof value === "boolean"
    ? null : Number.isFinite(Number(value)) ? Number(value) : null;
  const numberOrder = (a, b, descending = false) => {
    a = numeric(a); b = numeric(b);
    if (a === null || b === null) return a === b ? 0 : a === null ? 1 : -1;
    return descending ? b - a : a - b;
  };
  const textOrder = (a, b) => String(a || "").localeCompare(String(b || ""), undefined, {numeric: true, sensitivity: "base"});
  const rarities = {mythic: 0, "mythic rare": 0, rare: 1, uncommon: 2, common: 3, special: 4, bonus: 4, basic: 5};
  function colorRank(value) {
    if (typeof value === "string") { try { value = JSON.parse(value); } catch (_) { return null; } }
    if (!Array.isArray(value)) return null;
    const colors = [...new Set(value.filter(c => ["W", "U", "B", "R", "G"].includes(c)))];
    return colors.length > 1 ? 5 : colors.length ? "WUBRG".indexOf(colors[0]) : 6;
  }
  const isPrice = mode => mode === "price" || mode === "price-asc";
  function compare(mode, a, b) {
    if (isPrice(mode)) return numberOrder(a.price, b.price, mode === "price");
    if (mode === "mana" || mode === "mana-desc") return numberOrder(a.mana_value, b.mana_value, mode === "mana-desc");
    if (mode === "rarity" || mode === "rarity-asc")
      return numberOrder(rarities[String(a.rarity || "").toLowerCase()], rarities[String(b.rarity || "").toLowerCase()], mode === "rarity-asc");
    if (mode === "name" || mode === "name-desc") return textOrder(a.card_name, b.card_name) * (mode === "name-desc" ? -1 : 1);
    if (mode === "color") return numberOrder(colorRank(a.color_identity_json ?? a.colors), colorRank(b.color_identity_json ?? b.colors));
    if (mode === "type") return textOrder(a.type_line, b.type_line);
    return 0;
  }
  function read(element) {
    const d = element.dataset, host = element.querySelector("[data-card-prices]");
    let quotes = host?._deckadencePrices;
    if (!quotes && host?.dataset.priceQuotes) { try { quotes = JSON.parse(host.dataset.priceQuotes); } catch (_) {} }
    return {card_name: d.cardName, rarity: d.cardRarity, mana_value: d.cardManaValue,
      color_identity_json: d.cardColorIdentity, type_line: d.cardTypeLine,
      price: host ? window.DeckadencePrices?.select(quotes, host.dataset.priceSource).price : null};
  }
  function bindGrid({select, grid, selector, preferenceKey, isBusy = () => false, onSort}) {
    if (!select || !grid) return null;
    const original = new WeakMap();
    let nextOrder = 0, frame = 0;
    try {
      const saved = localStorage.getItem(preferenceKey);
      if ([...select.options].some(o => o.value === saved)) select.value = saved;
    } catch (_) {}
    function apply() {
      if (isBusy()) return;
      const cards = [...grid.querySelectorAll(selector)];
      for (const card of cards) if (!original.has(card)) {
        const order = numeric(card.dataset.packOrder) ?? nextOrder;
        original.set(card, order);
        nextOrder = Math.max(nextOrder, order + 1);
      }
      const data = new Map(cards.map(card => [card, read(card)]));
      const sorted = [...cards].sort((a, b) => compare(select.value, data.get(a), data.get(b)) || original.get(a) - original.get(b));
      // Avoid moving nodes when nothing changed: price observers also watch DOM additions.
      if (sorted.some((card, index) => card !== cards[index])) sorted.forEach(card => grid.appendChild(card));
    }
    function schedule() {
      if (frame) return;
      frame = requestAnimationFrame(() => { frame = 0; apply(); onSort?.(); });
    }
    select.addEventListener("change", () => {
      try { if (preferenceKey) localStorage.setItem(preferenceKey, select.value); } catch (_) {}
      apply(); onSort?.();
    });
    grid.addEventListener("deckadence:prices", () => { if (isPrice(select.value)) schedule(); });
    apply();
    return {apply};
  }
  window.DeckadenceCardSorting = {compare, read, bindGrid, isPrice};
  document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll("[data-card-sort-grid]").forEach(select => bindGrid({select,
      grid: document.querySelector(select.dataset.cardSortGrid), selector: ".chaos-pack-view-card",
      preferenceKey: select.dataset.sortPreference}));
  }, {once: true});
})();
