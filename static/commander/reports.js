(() => {
"use strict";
const assetBase = new URL("../", document.currentScript.src).href;
const colors = { W:"White", U:"Blue", B:"Black", R:"Red", G:"Green", C:"Colorless" };
const brackets = ["Unrated", "Exhibition", "Battlecruiser", "Clash", "High-Power", "Unlimited"];

const escapeText = value => String(value ?? "").replace(/[&<>"']/g, c => ({
  "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"
})[c]);
const icon = name => `<i class="fa-solid fa-${name}" aria-hidden="true"></i>`;
const join = (items, fn) => items.map(fn).join("");
const number = value => value == null ? "—" : value.toFixed(2);
const source = d => d.provider==="local" ? "Deckadence" : d.provider==="arcmind" ? "ArcMind" : d.provider==="scrycheck" ? "ScryCheck" : "EDHPowerLevel";
function metrics(deck) {
  const s=deck.scores;
  const arc=deck.provider==="arcmind"||deck.provider==="local", sc=deck.provider==="scrycheck";
  const columns=arc ? [
    ["gauge-high","Speed",s.speed],["bullseye","Consistency",s.consistency],["hand-sparkles","Interaction",s.interaction],
    ["shield-halved","Resilience",s.resilience],["trophy","Win con",s.winCondition]
  ] : sc ? [
    ["gauge-high","Velocity",s.velocity],["bullseye","Consistency",s.consistency],["hand-sparkles","Interaction",s.interaction],
    ["gears","Efficiency",s.efficiency],["skull","Lethality",s.lethality]
  ] : [
    ["gauge-high","Efficiency",number(s.efficiency)],["bullseye","Score",s.score],
    ["scale-balanced","Tipping Point",s.tipping],["hand-sparkles","Playable",s.playable==null?null:s.playable.toFixed(1)+"%"]
  ];
  return `<div class="metrics ${arc||sc?"five":""}">${join(columns,([symbol,label,value])=>
    `<div>${icon(symbol)}<small>${label}</small><b>${value==null?"—":arc?value.toFixed(1):value}</b></div>`)}</div>`;
}
const mana = identity => `<span class="mana">${join([...identity], key =>
  `<img alt="${colors[key]}" title="${colors[key]}" src="${assetBase}img/symbols/${key}.svg">`)}</span>`;
function portrait(deck, includeBleed=false) {
  const file=deck.art;
  const src=deck.image || (file ? document.getElementById("commander-studio").dataset.url+"/art/"+file : "");
  const image=attrs=>`<img src="${escapeText(src)}" ${attrs} referrerpolicy="no-referrer" onerror="this.remove()">`;
  return `<span class="portrait placeholder custom">${icon("crown")}
    ${src && includeBleed ? `<span class="art-bleed" aria-hidden="true">${image('alt=""')}</span>` : ""}
    ${src ? image(`alt="${escapeText(deck.commander)}"`) : ""}</span>`;
}

const frame = `<svg class="frame" viewBox="0 0 400 560" preserveAspectRatio="none" aria-hidden="true">
  <path d="M30 9H370L391 30V530L370 551H30L9 530V30Z" fill="none" stroke="currentColor" stroke-width="1.2"/>
  ${join(["","translate(400,0) scale(-1,1)","translate(0,560) scale(1,-1)","translate(400,560) scale(-1,-1)"], transform =>
    `<g transform="${transform}" fill="currentColor">
      <path d="M6 50V6H50L26 12L12 26Z" fill="#151619" stroke="currentColor"/>
      <path d="M10 10L22 11L15 15L11 22Z M9 43L12 48L9 57L6 48Z M43 9L48 6L57 9L48 12Z M19 19L37 14L26 20L20 26L14 37Z"/>
    </g>`)}
</svg>`;

function card(deck, compact=false) {
  const s = deck.scores;
  const titleSize = deck.name.length > 60 ? 4.1 : deck.name.length > 30 ? 5 : deck.name.length > 20 ? 6.2 : 8.2;
  const date = deck.updatedOn ? `${icon("diamond")} <time title="Deck last updated">${escapeText(deck.updatedOn)}</time>` : "";
  const override = deck.bracketOverride ? `${icon("diamond")} <span class="override">Override</span>` : "";
  return `<article class="report ${compact ? "mini" : ""}" aria-label="${escapeText(deck.name)} report card">
    <div class="face">
      <div class="painting">${portrait(deck,true)}</div>
      ${deck.tag ? `<span class="report-tag" dir="auto">${escapeText(deck.tag)}</span>` : ""}
      <div class="card-mana">${mana(deck.identity)}</div>
      <div class="legend">
        <div class="deck-title" style="font-size:${titleSize}cqw">${escapeText(deck.name)}</div>
        <div class="commander" style="font-size:${deck.commander.length>38 ? 3.55 : 4.55}cqw">${escapeText(deck.commander)}</div>
      </div>
      <div class="ornament">${icon("crown")}</div>
      <div class="headline">
        <div><small>${icon("bolt")} ${source(deck)}${deck.provider && deck.provider!=="edh"?" Power":""}</small><b>${number(s.power)}</b><em> / 10</em></div>
        <div><small>${icon("shield-halved")} Bracket</small><b>${deck.bracket ?? "—"}</b><em> ${brackets[deck.bracket || 0]}</em></div>
      </div>
      <div class="tactic">
        <strong>${escapeText(deck.type || "Strategy")}</strong>
        ${compact ? "" : `<p style="font-size:${deck.plan.length > 146 ? 3.45 : 3.86}cqw">${escapeText(deck.plan)}</p>`}
      </div>
      ${compact ? "" : metrics(deck)}
      <div class="imprint">Deckadence ${date}${override}</div>
      ${frame}
    </div>
  </article>`;
}

const layouts = {
  report:["Report Cards","63 × 88 mm","id-card",9],
  roster:["Deck Roster","9 decks per page","list-ul",9],
  draw:["Draw Cards","63 × 88 mm","clone",9],
  back:["Matching Backs","63 × 88 mm","layer-group",9]
};
function roster(decks, page, total) {
  return `<div class="roster">
    <header><div><small>DECKADENCE &nbsp; / &nbsp; GAME NIGHT</small><h2>Commander Decks</h2></div>
      <strong>${total} decks</strong></header>
    <div class="roster-head"><span>Deck / Commander</span><span>Colors</span><span>Strategy</span><span>Bracket</span><span>Power</span></div>
    ${join(decks,d=>`<div class="roster-row">
      <div class="who">${portrait(d)}<div><b>${escapeText(d.name)}</b><span>${escapeText(d.commander)}</span></div></div>
      ${mana(d.identity)}<span>${escapeText(d.type)}</span>
      <div><b>${d.bracket ?? "—"}</b><small>${brackets[d.bracket || 0]}</small>${d.bracketOverride?"<small>Override</small>":""}</div>
      <strong>${number(d.scores.power)}</strong>
    </div>`)}
    <footer>Deckadence · ${source(decks[0])} power out of 10 <span>${page} / ${Math.ceil(total/9)}</span></footer>
  </div>`;
}
function face(d,layout) {
  return layout === "back" ? `<article class="report back"><div class="face">${frame}${icon("crown")}<b>Commander</b><span>Deckadence</span></div></article>` : card(d,layout==="draw");
}
function sheets(decks, settings, template) {
  const {layout,size} = settings;
  const isRoster = layout==="roster";
  const per = isRoster ? 9 : template.slots.length;
  const pages = [];
  const width = isRoster ? (size==="a4" ? 210 : 215.9) : template.width;
  const height = isRoster ? (size==="a4" ? 297 : 279.4) : template.height;
  for (let i=0;i<decks.length;i+=per) {
    const subset = decks.slice(i,i+per);
    const inside = isRoster ? roster(subset,pages.length+1,decks.length) :
      subset.map((d,index)=>{
        const slot = template.slots[index];
        const x = slot.x_mm + slot.width_mm/2;
        const y = slot.y_mm + slot.height_mm/2;
        return `<div class="slot" style="left:${100*x/width}%;bottom:${100*y/height}%;width:${100*template.trim[0]/width}%;transform:translate(-50%,50%) rotate(${-slot.rotation_degrees}deg)">${face(d,layout)}</div>`;
      }).join("");
    pages.push(`<div class="page" style="--w:${width};--h:${height}">${inside}</div>`);
  }
  return pages;
}

window.CommanderCards = {escapeText,icon,join,number,card,portrait,mana,brackets,colors,layouts,sheets,face};
})();
