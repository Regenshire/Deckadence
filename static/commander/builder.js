(() => {
  const report = document.getElementById("commanderReportLink");
  const print = document.getElementById("commanderPrintLink");
  const format = document.getElementById("deckbuilderDeckTypeSelect");
  if (!report || !format) return;
  const scorer = document.getElementById("commanderScorer");
  const scoring = window.CommanderScoring;
  scoring.setAvailable(scorer.dataset.keyReady === "1");
  const list = new URLSearchParams(location.search).get("commanderList");
  const scope = list ? list+"."+new URL(report.href).searchParams.get("deck") : "";
  if (list) {
    for (const link of [report,print]) {
      const url=new URL(link.href);
      url.searchParams.set("list",list);
      link.href=url.href;
    }
  }
  let provider = scoring.read(scope);
  function options() {
    scorer.replaceChildren(...Object.entries(scoring.names).map(([id,name])=>new Option(name,id)));
    scorer.value = provider;
  }
  options();
  scoring.onKeyChange(()=>{
    if (!Object.hasOwn(scoring.names,provider)) {
      provider=scoring.read(scope);
      schedule();
    }
    options();
  });
  scorer.onchange = () => {
    if (!scoring.allow(scorer.value)) {
      scorer.value = provider;
      return;
    }
    provider = scorer.value;
    scoring.save(provider,scope);
    schedule();
  };
  const label = report.querySelector("span");
  const pull = document.getElementById("commanderSyncDeck");
  if (pull) pull.addEventListener("click", async () => {
    if (pull.disabled) return;
    pull.disabled = true;
    pull.firstElementChild.classList.add("fa-spin");
    try {
      const response = await fetch(pull.dataset.url, {
        method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({provider})
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Could not sync from Moxfield.");
      if (result.status === "updated") {
        location.reload();
        return;
      }
      const notice = "No changes on Moxfield.";
      if (window.iMomirToast) window.iMomirToast.success(notice);
      else window.alert(notice);
    } catch (err) {
      if (window.iMomirToast?.error) window.iMomirToast.error(err.message);
      else window.alert(err.message);
    } finally {
      pull.disabled = false;
      pull.firstElementChild.classList.remove("fa-spin");
    }
  });
  let timer, generation = 0;
  async function sync(refresh, token) {
    if (token !== generation) return;
    const shown = format.value === "Commander";
    scorer.style.display = report.style.display = print.style.display = shown ? "" : "none";
    if (pull) pull.style.display = shown ? "" : "none";
    if (!shown) return;
    try {
      const response = await fetch(report.dataset.reportUrl, {
        method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({refresh,provider})
      });
      const {deck} = await response.json();
      if (token !== generation || !deck) return;
      const power = deck.pending ? "Scoring…" : deck.scores.checked ?
        `Report · ${deck.scores.power.toFixed(2)}` : "Report Card";
      label.textContent = power + (deck.bracket ? ` · B${deck.bracket}${deck.bracketOverride?"*":""}` : "");
      report.title = deck.error || (deck.eligible ? scoring.names[provider]+" · "+label.textContent :
        `${deck.count} / 100 cards · Set a commander and complete the deck for automatic scoring.`);
      if (deck.bracketOverride) report.title += ` · Bracket ${deck.bracketOverride} override`;
      if (deck.pending) timer = setTimeout(() => sync(false, token), 2500);
    } catch {
      if (token === generation) label.textContent = "Report Card";
    }
  }
  function schedule() {
    clearTimeout(timer);
    label.textContent = "Report Card";
    const token = ++generation;
    timer = setTimeout(() => sync(true, token), 650);
  }
  document.addEventListener("deckbuilder:saved", schedule);
  function restore() {
    provider = scorer.value = scoring.read(scope);
    schedule();
  }
  window.addEventListener("pageshow", restore);
})();
