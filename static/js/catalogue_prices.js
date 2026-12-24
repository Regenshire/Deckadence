// One quote per printing, finish and quality, shared by the catalogue and both cameras.
// The scanner only reads memory. Network activity starts on a later turn.
(() => {
  "use strict";
  const vendors = {manapool:"Mana Pool", cardkingdom:"Card Kingdom"};
  const defaultSource = document.querySelector("script[data-default-price-source]")?.dataset.defaultPriceSource || "none";
  let source = defaultSource, scanning = false, busy = false, timer;
  const cache = new Map(), listeners = new Set();
  const urgent = new Map(), visible = new Map(), background = new Map(), active = new Set();
  const key = (uid, finish, quality = "NM") => uid + ":" + finish + ":" + quality;
  const usd = new Intl.NumberFormat("en-US", {style:"currency",currency:"USD"});
  const money = cents => cents == null ? "—" : usd.format(cents / 100);
  const vendorPrice = offer => money(Number.isFinite(offer?.price) ? Math.round(offer.price * 100) : null);
  const tier = cents => cents >= 10000 ? 3 : cents >= 2000 ? 2 : cents >= 200 ? 1 : 0;
  const levels = ["Scan", "Bonus", "Big win", "Jackpot"];
  function select(item) {
    const quote = window.DeckadencePrices.select(item.prices, source);
    item.vendor = vendors[quote.provider];
    item.stale = !!quote.stale;
    item.cents = quote.price == null ? null : Math.round(quote.price * 100);
    return item;
  }
  const empty = select({pending:true});
  const get = (uid, finish, quality) => cache.get(key(uid, finish, quality)) || empty;
  const priceText = item => item.pending && item.cents == null ? "…" : money(item.cents);
  function compare(item) {
    return Object.entries(vendors).map(([id, label]) =>
      label + " " + vendorPrice(item.prices?.[id])).join(" · ") +
      " · USD" + (item.stale ? " · Cached" : "");
  }
  function total(items, quoteFor, quantity) {
    let cents = 0, known = 0, count = 0, pending = false;
    for (const item of items) {
      const q = quoteFor(item), n = quantity(item);
      count += n;
      if (q?.cents != null) { cents += q.cents * n; known += n; }
      else if (q?.pending) pending = true;
    }
    return {count, known, cents, pending, text: !count ? "$0.00" : !known ? (pending ? "…" : "—") :
      money(cents) + (known < count ? " + ?" : "")};
  }
  function schedule(delay = 0) {
    if (busy || (!urgent.size && (scanning || (!visible.size && !background.size)))) return;
    clearTimeout(timer);
    timer = setTimeout(flush, delay);
  }
  function request(uid, finish, priority = "visible", quality = "NM", attempt = 0) {
    if (!uid || source === "none") return;
    const id = key(uid, finish, quality);
    if (active.has(id) || urgent.has(id) || (!attempt && cache.get(id)?.until > Date.now())) return;
    if (priority === "background" && visible.has(id)) return;
    const queue = priority === "scan" ? urgent : priority === "background" ? background : visible;
    if (queue !== background) background.delete(id);
    if (queue === urgent) visible.delete(id);
    if (queue.has(id)) return;
    queue.set(id, {card_uuid:uid, finish, priority, quality, attempt});
    if (queue.size === 1) schedule();
  }
  async function flush() {
    const queue = urgent.size ? urgent : scanning ? null : visible.size ? visible : background;
    if (busy || !queue?.size) return;
    busy = true;
    const cards = [];
    for (const [id, card] of queue) {
      queue.delete(id);
      active.add(id);
      cards.push(card);
      if (cards.length >= 150) break;
    }
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 3500);
    const results = new Map();
    try {
      const response = await fetch("/api/card-prices", {
        method:"POST", headers:{"Content-Type":"application/json"}, priority:"low", signal:controller.signal,
        body:JSON.stringify({cards:cards.map(({card_uuid, finish, quality}) => ({card_uuid, finish, quality}))})
      });
      if (response.ok) {
        const data = await response.json();
        if (data.ok) for (const card of data.cards) results.set(key(card.card_uuid, card.finish, card.quality), card.prices);
      }
    } catch { /* Valuation is optional, including when offline. */ }
    finally {
      clearTimeout(timeout);
      active.clear();
      busy = false;
    }
    const changed = new Set();
    for (const {card_uuid, finish, priority, quality, attempt} of cards) {
      const id = key(card_uuid, finish, quality), prices = results.get(id);
      const pending = attempt < 8 && (prices ? Object.values(prices).some(q => q?.refreshing || q?.status === "loading") : attempt < 1);
      const item = select({prices:prices || cache.get(id)?.prices, pending, until:Date.now() + (prices ? 120000 : 10000)});
      cache.set(id, item);
      changed.add(id);
      if (pending) setTimeout(() => {
        if (cache.get(id) === item) request(card_uuid, finish, priority, quality, attempt + 1);
      }, Math.min(5000, 600 * (attempt + 1)));
    }
    schedule(urgent.size ? 0 : 45);
    for (const fn of listeners) fn(changed);
  }
  window.CataloguePrices = {
    enabled: defaultSource !== "none", vendors, levels, money, vendorPrice, tier, key, priceText, get, request, total, compare,
    subscribe(fn) { listeners.add(fn); },
    get isScanning() { return scanning; },
    scanning(on) {
      scanning = on;
      schedule();
      if (!on) for (const fn of listeners) fn();
    },
    get source() { return source; },
    set source(id) {
      if (defaultSource === "none" || !Object.hasOwn(vendors, id)) return;
      source = id;
      select(empty);
      for (const item of cache.values()) select(item);
    }
  };
})();
