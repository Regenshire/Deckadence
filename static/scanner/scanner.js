(() => {
"use strict";
const host = document.getElementById("catalogueScanner");
if (!host.shadowRoot) host.attachShadow({mode:"open"}).append(host.querySelector("template").content);
const root = host.shadowRoot, $ = s => root.querySelector(s);
const {icon:I,escapeText:E,join:J} = window.CommanderCards;
const {finishes,statuses,slug} = window.CatalogueInventory;
const base=host.dataset.url, cam=window.scannerCamera;
const imagePath = card => card?.preview || "";
const sounds=window.createScanSounds?.(host);
function scanSound(r) {
  if (!sounds || r.skipped || !r.card || !modal.open || r.state!=="ready") return;
  const uid=r.card.uid, finish=finishOf(r);
  sounds.accepted(r.status==="Proxy"?null:uid, priceFinish(r),
    ()=>modal.open && head()===r && r.card?.uid===uid && finishOf(r)===finish && !r.edited);
}
const prices=window.CataloguePrices;
const pricing=prices.enabled;
const priceFinish=r=>({Regular:"normal",Foil:"foil",Etched:"etched"})[finishOf(r)];
const priced=r=>pricing&&r?.card&&r.status!=="Proxy";
const quoteFor=r=>priced(r)?prices.get(r.card.uid,priceFinish(r)):null;
let batchValue="",wishValue="";
function scanPricing(r) {
  const q=quoteFor(r);
  if(!q)return "";
  const tier=prices.tier(q.cents);
  const sample=sounds?.master?`<button type="button" class="price-sample" data-act="playTier" data-level="${tier}" title="Play ${prices.levels[tier]}">${I("volume-high")}${prices.levels[tier]}</button>`:"";
  return `<span title="${prices.compare(q)}">${q.vendor} · Each<b data-tier="${tier}">${prices.priceText(q)}</b></span>
    ${sample}<span>Card value<b>${q.cents==null?prices.priceText(q):prices.money(q.cents*r.qty)}</b></span>`;
}
function updateScanPrices() {
  if(!pricing || !modal.open) return;
  const r=head(), price=$("#scanPrice");
  if(price) {
    price.classList.toggle("wish-price",r.status==="Wish list");
    price.dataset.tier=prices.tier(quoteFor(r)?.cents);
    price.innerHTML=scanPricing(r);
  }
  function subtotal(status,box){
    const ready=batch.filter(item=>!item.skipped&&item.state==="ready"&&item.status===status);
    const total=prices.total(ready,quoteFor,item=>item.qty);
    box.hidden=!total.count;
    box.title=total.known+" of "+total.count+" ready cards priced · USD, near mint";
    box.querySelector("b").textContent=total.text;
    return total.count?total.text:"";
  }
  batchValue=subtotal("Owned",$("#batchValue"));
  wishValue=subtotal("Wish list",$("#wishValue"));
  const entries=root.querySelectorAll(".entry [data-line-price]");
  if(!entries.length) return;
  const byLine=new Map(batch.map(item=>[item.id,item]));
  for(const el of entries) {
    const item=byLine.get(+el.dataset.linePrice), q=quoteFor(item);
    if(!q) continue;
    el.classList.toggle("wish-price",item.status==="Wish list");
    el.textContent=q.cents==null?prices.priceText(q):prices.money(item.qty*q.cents);
    el.title=prices.compare(q);
  }
}
prices.subscribe(updateScanPrices);
const picker=$("#picker");
// Upgrade the toolbar even for a cached catalogue shell.
$("#take")?.remove();
$("#pause").setAttribute("role","switch");
$("#pause").setAttribute("aria-label","Auto scan");
if(!$("#scanStatus")) $("#batch").insertAdjacentHTML("afterbegin",'<section id="scanStatus" aria-live="polite" aria-atomic="true"></section>');
const modal = $("#popup"), sheet = $("#sheet"), zoom = $("#zoom");
const setIcon = p => p?.icon ? `<img class="emblem ${E(p.rarity)}" alt="${E(p.rarity)}" src="/static/${E(p.icon)}">` : "";
const mini = (src, button=false) => {
  const tag = button ? 'button' : 'span';
  return `<${tag} class="art" ${button?'data-act="zoom" title="Enlarge capture" aria-label="Enlarge capture"':''}>${src?`<img alt="" src="${E(src)}">`:I("image")}</${tag}>`;
};
const btn = (action, label, icon="", cls="") => `<button type="button" data-act="${action}" class="${cls}">${icon?I(icon):""}${E(label)}</button>`;
const option = (v,label,selected) => `<option value="${E(v)}" ${v===selected?"selected":""}>${E(label)}</option>`;
const opts = (arr,selected) => J(arr,v => option(v,v,selected));
const plural = (n,one,many=one+"s") => n+" "+(n===1?one:many);
const cardCount = n => plural(n,"card");
const sum = rows => rows.reduce((n,r)=>n+r.qty,0);
// Two faces can have different local UUIDs but share one printing ID.
const printingKey=card=>card?.printingId||card?.uid;
const unique = rows => new Set(rows.map(r=>printingKey(r.card)).filter(Boolean)).size;
const foilLabel=card=>card?.foilLabel||(card?.surge?"Surge Foil":"Foil");
const inv=window.CatalogueInventory;
const binderOptions=id=>option(-1,"Unsorted",id)+
  J(inv.binderTree().ordered,node=>option(node.id,node.path,id));
let wishScope=false, filterTags=[], defaults, serial=0, saving=false, revision=0;
let toastTimer, sheetMode, editing, returnTo, tab="All", onSave, onCount;
const batch=[];
let readerState="Preparing local AI…";
let retryTimer, retryDelay=2000, readerCheck=0, offline=false;
const head=()=>batch.find(r=>!r.skipped && r.state!=="empty");
const byId=id=>batch.find(r=>r.id===Number(id));
const reviewCount=()=>batch.filter(r=>!r.skipped && r.state==="review").length;
const sources=new Map();
const dest = r => r.status+" / "+inv.binderPath(r.binder);
function makeRow(crop) {
  return {...defaults,id:++serial,crop,state:"working",card:null,candidates:[],reason:"",edited:false};
}
function finishOf(r) {
  if((r.finish==="Regular"||r.finish==="Auto")&&r.card?.implicitFinish)return finishes[r.card.implicitFinish];
  return finishes.includes(r.finish)?r.finish:finishes[inv.binders[r.binder]?.defaultFinish]||"Regular";
}
function status(r,compact=false) {
  const [icon,label,color] = ({
    ready:["circle-check","Ready","ready"], review:["circle-question",r.retryPhoto?"Waiting for reader":"Choose card","needs"],
    working:["spinner fa-spin","Identifying","working"]
  })[r.state];
  return `<span class="row-status ${color}" title="${label}" aria-label="${label}">${I(icon)}${compact?"":`<span>${label}</span>`}</span>`;
}
function subline(r) {
  if (!r.card) return r.state==="working"?"Checking the printing…":"Choose a printing";
  const finish = !finishes.includes(r.finish) ? "" : `<span>·</span> <span class="${r.finish==="Foil"?"foil":""}">${E(r.finish==="Foil"?foilLabel(r.card):r.finish)}</span>`;
  return `${setIcon(r.card)} ${E(r.card.code)} <span>#${E(r.card.no)}</span> ${finish}`;
}
const title = r => r.card?.name || (r.evidence==="title_only" && r.candidates[0]?.name) ||
  (r.state==="working"?"Identifying…":"Select a card");
function entry(r,compact=true,badge="",cls="") {
  const item=`<button class="entry ${cls}" data-act="edit" data-id="${r.id}" title="${E(r.reason||dest(r))}">
    ${badge}${mini((r.edited || !r.crop) && imagePath(r.card) || r.crop)}<span class="idtext"><strong>${E(title(r))}</strong><span class="edition">${subline(r)}</span></span>
    ${r.skipped?`<span class="needs">Skipped ${I("clone")}</span>`:`${!badge||r.qty!==1?`<span class="qty">×${r.qty}</span>`:""}${priced(r)?`<b data-line-price="${r.id}"></b>`:""}${status(r,compact)}${badge?"":I("chevron-right")}`}</button>`;
  return item;
}
function quantity(r) {
  return `<div class="stepper">
    <button data-act="minus" aria-label="Decrease quantity" ${r.qty<=1?"disabled":""}>${I("minus")}</button>
    <b aria-live="polite">${r.qty}</b>
    <button data-act="plus" aria-label="Increase quantity" ${r.qty>=9999?"disabled":""}>${I("plus")}</button>
  </div>`;
}
function last(r,pending) {
  if (!r) return '<h3>Last capture</h3><div class="empty-msg">Your photo and card details will appear here.</div>';
  const p = r.card;
  const choice = `<select id="finishChoice" aria-label="Card finish">${J(finishes,v=>option(v,v==="Foil"?foilLabel(p):v,finishOf(r)))}</select>`;
  return `<div class="capline"><h3>Last capture</h3>${status(r)}</div>
    <div class="identity">${mini(r.crop || imagePath(r.card),!!r.crop)}
      <div>
        <div class="name-line"><button class="plain" data-act="edit" title="Edit capture">${E(title(r))}</button></div>
        <div class="edition-line">${setIcon(p)}<span class="cut">${E(p?.set || (r.state==="working"?"Reading the card…":"Printing unknown"))}</span></div>
        <span class="edition">${p?E(p.code+" · #"+p.no+(r.finish==="Foil"&&foilLabel(p)!=="Foil"?" · "+foilLabel(p):"")):r.state==="working"?pending+" still processing":"Choose the correct card"}${r.edited?" · Edited":r.evidence==="learned"?" · Saved correction":r.evidence==="title_only"?" · Name only":r.evidence?" · AI match":""}</span>
      </div>
    </div>
    ${p && r.finishWarning?`<div class="scan-warning">${E(r.finishWarning)}</div>`:""}
    ${priced(r)?'<div id="scanPrice"></div>':""}
    <div class="edit-line">
      ${quantity(r)+choice}
    </div>
    <div class="edit-line corrections">
      ${btn("replace","Change card","magnifying-glass")}
      ${btn("edit",p?"Printings":"Edit details","repeat")}
    </div>`;
}
const draft=window.createScanDraft({inv,base,toast});
let resumedMode=null;
function saveDraft(){
  draft.save(batch,defaults,{binderMode:resumedMode??cam.binder,one:binderScan.one,compareArt,wishScope,filterTags});
}
function restore(count){
  onCount=count;
  if(modal.open || saving) return;
  const saved=draft.load();
  if(!saved) return;
  batch.length=0;
  for(const row of saved.rows) {
    batch.push(row);
    serial=Math.max(serial,row.id);
  }
  if(batch.length) {
    defaults=saved.defaults;
    compareArt=saved.compareArt;
    wishScope=saved.wishScope;
    filterTags=saved.filterTags;
    resumedMode=saved.binderMode;
  } else resumedMode=null;
  binderScan.restore(saved);
  onCount?.(binderScan.counted().length);
  saveDraft();
}
function draw() {
  for(const item of batch) if(item.card)item.finish=finishOf(item);
  binderScan.markDuplicates();
  if(modal.open) saveDraft();
  const all=binderScan.counted(), r=head(), reviews=reviewCount(), pending=all.filter(x=>x.state==="working").length;
  $("#destination").innerHTML=`${I(defaults.status==="Wish list"?"star":"book")}<span class="cut">${E(dest(defaults))}</span>${I("chevron-down")}`;
  $("#last").innerHTML=cam.binder?"":last(r,pending);
  $("#recent").innerHTML=cam.binder?"":J(all.slice(1,21),x=>entry(x)) || '<p class="empty-msg">No earlier scans</p>';
  $("#history [data-act=all]").disabled=!all.length;
  const ready=binderScan.ready();
  $("#counts").innerHTML=`${I("layer-group")}<b>${cardCount(sum(ready))}</b><span class="sep">·</span><span>${plural(unique(ready),"printing")}</span>`;
  $("#review").hidden=!reviews;
  $("#review").innerHTML=I("triangle-exclamation")+"Review ("+reviews+")";
  $("#finish").disabled=saving || binderScan.cutting || !ready.length || !!pending;
  $("#finish").title=pending?"Identifying cards…":ready.length?"Add "+cardCount(sum(ready))+" to the catalogue":"No ready cards yet";
  $("#finish").innerHTML=(ready.length?"Add "+cardCount(sum(ready)):"Finish batch")+" "+I("arrow-right");
  onCount?.(all.length);
  binderScan.render();
  controls();
  if (!saving && sheet.open && ["all","finish","review"].includes(sheetMode)) list(sheetMode,false);
  if(pricing) {
    for(const row of all) if(priced(row)) prices.request(row.card.uid,priceFinish(row),"scan");
    updateScanPrices();
  }
}
function controls() {
  $("#source").innerHTML=`<span class="dot"></span><span class="cut">${E(cam.name)}</span>${I("chevron-down")}`;
  $("#source").classList.toggle("live",!!cam.active);
  $("#rotate").hidden=$("#align").hidden=$("#quality").hidden=$("#magnification").hidden=!cam.active || cam.adjusting;
  if(cam.binder) $("#align").hidden=true;
  const toggle=$("#pause");
  toggle.setAttribute("aria-checked",String(cam.automatic));
  toggle.innerHTML='<span class="switch-track"></span>Auto scan';
  toggle.disabled=!cam.active || cam.adjusting;
  $("#undoLast").disabled=!batch.length || binderScan.cutting;
  $("#undoLast").innerHTML=I("rotate-left")+(batch[0]?.page?" Undo page":" Undo last");
  const next=$("#next");
  next.className="primary";
  next.innerHTML=I("camera")+cam.actionLabel();
  next.disabled=cam.adjusting || binderScan.busy() || (cam.connected && !cam.active);
  next.title=cam.active?(cam.binder?"Scan this page now (Space)":"Scan this card now (Space)"):"";
}
function cue(tone,icon,what,hint="") {
  $("#view").dataset.tone=tone;
  $("#cue").innerHTML=`${I(icon)}<strong>${E(what)}</strong>`;
  $("#scanStatus").dataset.tone=tone;
  $("#scanStatus").innerHTML=`<div>Scanner status</div><strong>${I(icon)}${E(what)}</strong>${hint?`<span>${E(hint)}</span>`:""}`;
}
function toast(message) {
  clearTimeout(toastTimer);
  $("#toast").textContent=message;
  $("#toast").hidden=false;
  toastTimer=setTimeout(()=>$("#toast").hidden=true,2500);
}
function setPause(value) {
  cam.pause(value);
  controls();
}
// One-shot matching stays inside this tab. Only manual corrections teach
// the reader. A suggested repeat never teaches another scan.
let compareArt=true;
function artSimilarity(source,scan) {
  let best=0;
  for(const a of source.slice(0,4)) for(const b of scan) {
    let dot=0;
    for(let i=0;i<a.length;i++) dot+=a[i]*b[i];
    best=Math.max(best,dot);
  }
  return best/(127*127);
}
function suggestRepeat(r,confirmed) {
  if(!r.appearance || r.edited || (!r.repeat && (r.state!=="review" || r.card))) return;
  if(r.repeat) {
    r.card=null;r.candidates=[];r.evidence=null;
    r.reason=r.repeat;r.repeat=null;r.state="review";
  }
  if(!compareArt) return;
  const matches=new Map();
  for(const example of confirmed) {
    const score=artSimilarity(example.appearance,r.appearance);
    const uid=example.card.uid;
    if(score>(matches.get(uid)?.score || 0)) matches.set(uid,{score,card:example.card});
  }
  const [best,second]=[...matches.values()].sort((a,b)=>b.score-a.score);
  if(!best || best.score<.90 || best.score-(second?.score||0)<.06) return;
  r.repeat=r.reason;
  r.card=best.card;r.candidates=[best.card];r.evidence="repeat";
  r.state="ready";r.finish=finishOf(r);
  r.reason="Matched artwork from a card you corrected in this batch.";
}
function confirmedArt() {
  // Explicitly selecting a † variant applies to that scan only.
  return batch.filter(x=>x.edited && x.state==="ready" && x.card && x.appearance &&
    !String(x.card.no).includes("†"));
}
function refreshRepeats() {
  const confirmed=confirmedArt();
  for(const r of batch) suggestRepeat(r,confirmed);
}
function discard(row) {
  const index=batch.indexOf(row);
  if(index<0) return;
  batch.splice(index,1);
  releasePhoto(row);
  if(row.edited) refreshRepeats();
}

// Keep the original row ID while the reader adds newer captures above it.
const scanMenu=document.createElement("div");
scanMenu.id="scanMenu";
scanMenu.setAttribute("role","menu");
scanMenu.setAttribute("aria-label","Scan actions");
scanMenu.popover="auto";
scanMenu.innerHTML='<button role="menuitem" type="button">'+I("trash-can")+'Remove</button>';
root.addEventListener("contextmenu",event=>{
  const item=event.target.closest('.entries .entry[data-act="edit"][data-id]');
  if(!item || saving || !byId(item.dataset.id)) return;
  event.preventDefault();
  if(scanMenu.matches(":popover-open")) scanMenu.hidePopover();
  scanMenu.dataset.id=item.dataset.id;
  item.closest("dialog").append(scanMenu);
  scanMenu.showPopover();
  const rect=item.getBoundingClientRect();
  const x=event.clientX || rect.left+20, y=event.clientY || rect.top+rect.height/2;
  scanMenu.style.left=Math.max(6,Math.min(x,innerWidth-scanMenu.offsetWidth-6))+"px";
  scanMenu.style.top=Math.max(6,Math.min(y,innerHeight-scanMenu.offsetHeight-6))+"px";
  scanMenu.firstElementChild.focus({preventScroll:true});
});
scanMenu.firstElementChild.onclick=()=>{
  const row=byId(scanMenu.dataset.id);
  scanMenu.hidePopover();
  if(!row || saving) return;
  const label=title(row);
  discard(row);
  draw();
  toast("Removed "+label);
};
root.addEventListener("scroll",()=>{
  if(scanMenu.matches(":popover-open")) scanMenu.hidePopover();
},true);
function undo() {
  if(batch[0]?.page) return binderScan.undoPage(batch[0].page);
  if(!head()) return;
  const item=head();
  discard(item);
  draw();
  toast("Undid "+title(item));
}

function openSheet(kind,label,body,foot="",reset=true) {
  const scroller=sheet.querySelector(".entries"), top=scroller?.scrollTop;
  const focus=sheet.open && root.activeElement?.dataset.act;
  sheetMode=kind;
  sheet.innerHTML=`<header class="modalhead"><h2 id="sheetTitle">${E(label)}</h2>
    <button data-act="dismiss" class="plain tiny" aria-label="Close">${I("xmark")}</button></header>
    ${body}${foot?`<footer class="modalfoot">${foot}</footer>`:""}`;
  if(!sheet.open) sheet.showModal();
  if(reset) sheet.scrollTop=0;
  else {
    if(top && $("#sheet .entries")) $("#sheet .entries").scrollTop=top;
    if(focus) sheet.querySelector('[data-act="'+focus+'"]')?.focus({preventScroll:true});
  }
}
const cancel=btn("dismiss","Cancel");
function fields(d,settings) {
  return `<div class="formgrid">
    <label class="field">Status<select name="status">${opts(statuses,d.status)}</select></label>
    <label class="field">Binder<select name="binder">${binderOptions(d.binder)}</select></label>
    <label class="field">Quantity<input name="qty" type="number" min="1" max="9999" value="${d.qty}" required></label>
    <label class="field">Finish<select name="finish" required>
      ${settings?option("Auto","Auto",d.finish):""}${opts(finishes,settings?d.finish:finishOf(d))}
    </select></label>
    <label class="field wide">Tags<input name="tags" value="${E(d.tags.join(", "))}" placeholder="Separate tags with commas" maxlength="400"></label>
  </div>`;
}
function properties(form) {
  const d=Object.fromEntries(new FormData(form));
  return {status:d.status,binder:Number(d.binder),qty:Number(d.qty),finish:d.finish,tags:slug(d.tags.split(","))};
}
function soundFields() {
  if(!sounds) return "";
  if(!sounds.master) return '<hr><h3>Scan sounds</h3><p class="hint">Sound is turned off in Config.</p>';
  return `<hr><h3>Scan sounds</h3>
    <label class="tick"><input type="checkbox" name="scanSound" ${sounds.enabled?"checked":""}> Play on successful scan</label>
    <label class="scan-volume">Volume <input type="range" name="scanVolume" value="${sounds.volume}" min="0" max="100"></label>
    <div class="sound-samples">${["Under $2","$2+","$20+","$100+"].map((label,i)=>
      `<button type="button" data-act="sample" data-level="${i}" title="Play sample · ${label}">${I("volume-high")}${label}</button>`).join("")}</div>
    <p class="hint">Uses the price of one card in the selected finish. Missing or disabled prices use the standard sound. Paired scans play on this computer.</p>`;
}
function settings() {
  openSheet("settings","Scan settings",`<form id="config" class="inner" data-binder="${defaults.binder}">
    <h3>New captures</h3><p>Existing scans keep their current settings.</p>
    ${fields(defaults,true)}
    <p class="hint">Auto reads the printed star or dot. If the mark is unclear, it uses the binder’s default finish.</p>
    <label class="tick"><input type="checkbox" name="multiple" ${cam.multiple?"checked":""}> Multiple Cards in a Row</label>
    <p class="hint">With Auto scan on, slide the next card over the last and pause briefly. Works with the webcam and live phone camera.</p>
    <label class="tick"><input type="checkbox" name="compareArt" ${compareArt?"checked":""}> Match corrections within this batch</label>
    <p class="hint">Matches are ready to add. You can change any card before finishing.</p>
    <p id="readerState" class="hint" role="status">${E(readerState)}</p>
    ${soundFields()}
    <hr>
    <h3>Camera</h3>
    <label class="field">Resolution<select name="resolution">${cam.lens.options()}</select></label>
    <p class="hint">${E(cam.details())}</p>
    ${cam.active?btn("focusControls","Adjust focus in live view","sliders","plain text"):""}
    <p class="hint">Closing the scanner clears photos. Unfinished batches resume automatically in this browser.</p>
  </form>`,cancel+'<button class="primary" form="config">Apply settings</button>');
}
function list(kind,reset=true) {
  const finishing=kind==="finish", all=binderScan.counted(), ready=all.filter(r=>r.state==="ready"), pending=all.filter(r=>r.state==="working");
  const summary=`<div class="summary"><b>${cardCount(sum(all))} · ${plural(unique(all),"printing")}</b>
    ${finishing?`<p>${cardCount(sum(ready))} ready. ${reviewCount()?plural(reviewCount(),"scan")+" to review.":""} ${pending.length?pending.length+" still processing.":""}</p>
      <p class="hint">Only ready cards will be added to your catalogue. Scans in review stay in the batch.</p><p class="save-error" role="alert"></p>`:""}</div>`;
  const filters=["All","Ready","Review",...(pending.length?["Identifying"]:[])];
  if(!filters.includes(tab)) tab="All";
  const filtered=t=>all.filter(r=>t==="All"||r.state===({Ready:"ready",Review:"review",Identifying:"working"})[t]);
  const matches=filtered(tab);
  const tabs=J(filters,t=>`<button data-act="tab" data-tab="${t}" aria-pressed="${t===tab}">${t} (${filtered(t).length})</button>`);
  openSheet(kind,finishing?"Finish batch":"Scan history",summary+
    `<div class="tabs"><div class="scorers">${tabs}</div></div>
    <div class="entries">${J(matches,r=>entry(r,false))||'<p class="empty-msg">No scans in this view</p>'}</div>`,
    finishing?btn("back","Back to scanner")+`<button data-act="commit" class="primary" ${!ready.length||pending.length?"disabled":""}>Add ${cardCount(sum(ready))}</button>`:
    btn("dismiss","Back to scanner"),reset);
  updateScanPrices();
}
let selected, timer;
function candidates(cards) {
  const node=$("#suggestions");
  if(!node) return;
  for(const p of cards) sources.set(p.uid,p);
  node.innerHTML=J(cards,p=>`<button class="entry" data-act="choose" type="button" data-uid="${E(p.uid)}" aria-pressed="${p.uid===selected?.uid}">
      ${mini(imagePath(p))}<span class="idtext"><strong>${E(p.name)}</strong>
      <span class="edition">${setIcon(p)}${E(p.code)} #${E(p.no)} <span class="cut">${E(p.set)}</span></span></span>
      ${p.uid===selected?.uid?I("check"):""}</button>`) || '<p>No matching printings.</p>';
}
async function search(text) {
  const id=++revision;
  if(!text) return candidates(editing.candidates);
  try {
    const response=await fetch(base+"/search?q="+encodeURIComponent(text));
    if(!response.ok) throw Error();
    const cards=await response.json();
    if(id===revision && $("#suggestions")) candidates(cards);
  } catch {
    if(id===revision) {
      candidates([]);
      if($("#suggestions")) $("#suggestions").insertAdjacentHTML("afterbegin","<p>Library unavailable. Try again.</p>");
    }
  }
}
function selectCard(p) {
  selected=p;
  const finish=$("#editor [name=finish]");
  if(finish){
    finish.querySelector('option[value="Foil"]').textContent=foilLabel(p);
    if(p?.implicitFinish && finish.value==="Regular")finish.value=finishes[p.implicitFinish];
  }
  $("#choice").textContent=p?p.name+" · "+p.code+" #"+p.no:"Select a printing";
  $("#save").disabled=!p;
  sheet.querySelectorAll("[data-uid]").forEach(b=>{
    b.setAttribute("aria-pressed",b.dataset.uid===p?.uid);
    b.querySelector(".fa-check")?.remove();
    if(b.dataset.uid===p?.uid) b.insertAdjacentHTML("beforeend",I("check"));
  });
}
function edit(r) {
  if(!r) return;
  returnTo=sheet.open?sheetMode:null;
  editing=r;
  const suggested=r.candidates;
  const note=r.reason || (r.state==="working"?"The reader is still working. Your manual choice takes priority.":"");
  openSheet("edit",r.state==="review"?"Review capture":"Edit capture",
    `<form class="inner" id="editor">
      ${r.page?`<p class="pocket-info">Page ${r.page.number} · Card ${r.slot}
        ${r.duplicate && binderScan.one?` · Also on ${E(r.duplicate)} <button type="button" class="plain text" data-act="includeCopy">${r.skipped?"Count this copy":"Skip this copy"}</button>`:""}</p>`:""}
      ${note?`<p class="reason">${E(note)}</p>`:""}
      <div class="edit-grid">
        ${r.crop?`<button class="photo plain" type="button" data-act="zoom" title="Enlarge capture">
          <img src="${E(r.crop)}" alt="Enlarge scanned card">
          <span class="footer-detail"><img src="${E(r.crop)}" alt=""></span>
          <span class="zoom-label">${I("magnifying-glass-plus")} Enlarge</span>
        </button>`:`<div class="photo cleared">${imagePath(r.card)?`<img src="${E(imagePath(r.card))}" alt="Catalogue artwork">`:""}<span class="hint">Scan photo cleared</span></div>`}
        <div><h3 id="choice"></h3>${btn("replace","Change card","magnifying-glass","plain text")}
          <label class="field">Change printing
            <input type="search" autocomplete="off" id="query" placeholder="Search card, set or number" maxlength="100">
          </label>
          <div class="select-list" id="suggestions"></div>
        </div>
      </div>${fields(r,false)}
      <p class="hint">Changes apply to this capture only.</p>
    </form>`,
    btn("remove","Remove","trash-can","plain danger")+cancel+
    `<button id="save" form="editor" class="primary">Save changes</button>`);
  candidates(suggested);
  selectCard(r.card);
  alignPhoto(r);
}
function alignPhoto(r) {
  if(!r.crop) return;
  const angle=r.rotation===180?"rotate(180deg)":"";
  $("#editor .photo > img").style.transform=angle;
  const detail=$("#editor .footer-detail img");
  const [x,y,width]=r.regions?.footer || [.16,.95,.32];
  const fraction=Math.min(1,width*1.22);
  // Keep the detail inside the photo, including for a very close crop.
  const cx=Math.min(1-fraction/2,Math.max(fraction/2,x));
  const halfHeight=fraction/3.05*.718/2;
  const cy=Math.min(1-halfHeight,Math.max(halfHeight,y));
  detail.style.width=100/fraction+"%";
  detail.style.transform="translate("+(-100*cx)+"%,"+(-100*cy)+"%) "+angle;
}
function leaveEditor() {
  revision++;
  clearTimeout(timer);
  editing=null;
  if(returnTo) list(returnTo); else sheet.close();
}
function dismiss() {
  if(sheetMode==="edit") leaveEditor(); else sheet.close();
}
async function rememberCorrections(rows) {
  const items=rows.filter(r=>r.learning && r.corrected && r.appearance && r.card.uid!==r.originalUid)
    .map(r=>({entry:r.entryId,uid:r.card.uid,features:r.appearance.slice(0,4).map(v=>Array.from(v))}));
  for(let i=0;i<items.length;i+=64) {
    const reply=await fetch(base+"/corrections",{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify(items.slice(i,i+64))});
    if(!reply.ok) throw Error("Could not save corrections.");
  }
}
async function commit() {
  const added=binderScan.ready();
  if(saving || binderScan.cutting || !added.length || batch.some(r=>r.state==="working")) return;
  saving=true;
  let correctionError=false;
  sheet.inert=true;
  const button=sheet.open?sheet.querySelector('[data-act="commit"]'):$("#finish");
  modal.inert=true;
  button.disabled=true;
  button.textContent="Adding…";
  try {
    const entries=added.map(r=>{
      const id=r.entryId ||= inv.newId();
      const binder=r.binder;
      if(binder!==-1 && !inv.binders[binder]) throw Error("Choose a current binder in the scan editor.");
      return [id,{id,uid:r.card.uid,qty:r.qty,status:statuses.indexOf(r.status),
        finish:finishes.indexOf(r.finish),binder,tags:r.tags,assign:{}}];
    });
    const receipt=draft.receipt(batch);
    saveDraft();
    const saved=await onSave(entries.reverse(),receipt);
    for(const r of added)r.entryId=saved?.targets?.[r.entryId]||r.entryId;
    // A correction failure must never retry a committed catalogue transaction.
    try { await rememberCorrections(added); }
    catch { correctionError=true; }
  } catch(error) {
    button.disabled=false;
    button.textContent="Add "+cardCount(sum(added));
    if(sheet.open) sheet.querySelector(".save-error").textContent=error.message;
    else {cue("warn","triangle-exclamation","Cards not added",error.message);toast(error.message);}
    return;
  } finally {
    modal.inert=sheet.inert=false;
    saving=false;
    if(cleanupPending) queueMicrotask(close);
  }
  const sent=new Set(added);
  for(const r of added) releasePhoto(r);
  const remaining=batch.filter(r=>!sent.has(r) && binderScan.included(r));
  for(const row of batch) if(!binderScan.included(row)) releasePhoto(row);
  batch.length=0;
  batch.push(...remaining);
  draft.complete();
  binderScan.complete();
  refreshRepeats();
  sheet.close();draw();
  const left=batch.length?" · "+plural(batch.length,"scan")+" left for review":"";
  toast(correctionError?"Cards added. Couldn’t remember corrections.":cardCount(sum(added))+" added to the catalogue"+left);
}
function source() {
  openSheet("source","Camera source",`<div class="inner">
    ${cam.devices.length?J(cam.devices,d=>`<button class="choice" data-act="device" data-device="${E(d.deviceId)}">${I("video")}<span>${E(d.label)}</span>${d.deviceId===cam.device?I("check"):""}</button>`):
    `<button class="choice" data-act="connect">${I("video")}<span>Use camera · Prefer MX Brio</span></button>`}
    <p class="hint">Video only. Your camera images are processed on this computer. Closing the scanner releases the camera.</p>
  </div>`,btn("dismiss","Back"));
}
function connect(device) {
  sheet.close();
  cam.stop();
  cam.start(device);
  draw();
}
// Keep capture independent of the serial local reader. Start each timeout when
// that card reaches the front of the queue, including after a slow first load.
let reading=Promise.resolve(), currentRead, cleanupPending=false;
function capture(crop,photo) {
  const r=makeRow(crop);
  batch.unshift(r);
  draw();
  queuePhoto(r,photo);
}
function queuePhoto(r,photo) {
  reading=reading.then(()=>identify(r,photo)).catch(()=>toast("Could not update this capture."));
}
function recognize(blob,token) {
  const r=makeRow("");
  const task=reading.then(()=>token.valid()?identify(r,blob,token):{});
  reading=task.catch(()=>{});
  return task;
}
function applyRead(r,read) {
  // An overlapping view can settle a name-only binder read. Keep the
  // shortlist editable without adding an arbitrary edition to the batch.
  const nameOnly=r.page && read.evidence==="title_only";
  r.card=nameOnly || ["unknown","unresolved","unavailable"].includes(read.status)?null:read.cards[0]||null;
  r.candidates=read.cards;
  r.evidence=read.evidence;
  r.originalUid=r.card?.uid;
  r.learning=!!read.learning;
  if((compareArt || r.learning) && read.appearance) r.appearance=read.appearance.map(v=>Int8Array.from(v));
  r.regions=read.regions;
  r.rotation=read.rotation;
  const actual=({nonfoil:"Regular",foil:"Foil",etched:"Etched"})[read.finish?.finish];
  if(r.page) {
    r.autoFinish=r.finish==="Auto";
    r.detectedFinish=read.finish?.reason==="camera_separator"?actual:null;
    // Only retain response fields needed to reuse a crop.
    const {status,cards,evidence,finish,rotation,regions,mark}=read;
    r.reading={status,cards,evidence,finish,rotation,regions,mark};
  }
  if(r.finish==="Auto" && actual) r.finish=actual;
  const choices=read.finish?.allowed || [];
  const sole=choices.length===1?({foil:1,etched:2})[choices[0]]:0;
  if(r.card && sole && r.card.implicitFinish==null)r.card.implicitFinish=sole;
  if(r.card)r.finish=finishOf(r);
  if(r.page && r.card) r.initialFinish=r.finish;
  const metadataConflict=choices.length && finishes.includes(r.finish) &&
    !choices.includes(({Regular:"nonfoil",Foil:"foil",Etched:"etched"})[r.finish]);
  const conflict=metadataConflict || read.finish?.status==="review" || (actual && r.finish!==actual);
  r.finishWarning=r.card && conflict && !(r.card.implicitFinish && finishes[r.card.implicitFinish]===r.finish)?(actual && r.finish!==actual?
    "The reader suggests "+actual+". Change the finish if needed.":
    metadataConflict?"This finish is not listed for the printing. Check this card.":
    "The finish marking is unclear."):"";
  // The batch is editable. Only a photo with no identity needs a decision.
  r.state=r.card?"ready":"review";
  if(nameOnly) r.reason="Name recognized. Show the card again to read its set and number, or choose the printing below.";
  else if(!r.card) r.reason=read.status==="unavailable"?"Reader offline. Choose a card manually.":"The printing could not be read. Search for it by name or set.";
  else if(r.finishWarning) r.reason=r.finishWarning;
  else if(read.evidence==="title_only") r.reason="Name recognized. Check the set and card number under Printings.";
  else if(read.evidence==="standard_printing") r.reason="Standard printing selected. The † variant is available under Printings.";
  else if(read.evidence==="learned") r.reason="Matched a saved correction on this computer.";
  else if(read.mark) r.reason="A possible stamp was detected. Use Stamp to inspect it.";
  else if(read.status==="provisional") r.reason="Similar printings found. The lower-priced one is selected.";
  else if(read.status!=="matched") r.reason="Best available match. You can choose another printing below.";
}
async function identify(r,blob,token) {
  if(!token && (!r.crop || !batch.includes(r) || r.edited)) return;
  const controller=currentRead=new AbortController();
  const timeout=setTimeout(()=>controller.abort(),25000);
  let transient=true;
  try {
    if(offline) throw Error();
    const response=await fetch(base+"/identify",{signal:controller.signal,method:"POST",headers:{"Content-Type":"image/jpeg","X-Compare-Art":compareArt?"1":"0"},body:blob});
    transient=response.status>=500;
    if(!response.ok) throw Error();
    const read=await response.json();
    if(controller!==currentRead || (token ? !token.valid() : (!batch.includes(r) || r.edited))) return {};
    if(token && read.evidence==="empty") return {empty:true};
    if(token && read.evidence==="title_only") return {retryPrinting:true};
    applyRead(r,read);
    if(r.page && !r.card && (read.evidence==="empty" || (!read.cards.length &&
       r.points.some(([x,y])=>Math.min(x,y,1-x,1-y)<.007)))) {
      r.state="empty";r.reason="No complete card detected. Move the camera to include the whole card.";
    }
  } catch {
    if(controller!==currentRead || (token ? !token.valid() : (r.edited || !batch.includes(r)))) return {};
    if(transient) readerUnavailable();
    if(token) return {error:true};
    r.state="review";
    if(transient) r.retryPhoto=blob;
    r.reason=transient?"Reader offline. This photo will be checked again when it reconnects.":"The photo could not be read. Scan again or use Change card.";
  } finally {
    clearTimeout(timeout);
    if(currentRead===controller) currentRead=null;
  }
  if(r.state!=="empty" && r.appearance && !r.card) suggestRepeat(r,confirmedArt());
  if(token) {
    if(!r.card || !token.valid()) return {};
    const last=byId(token.lastRowId);
    if(last && printingKey(last.card)===printingKey(r.card))
      return {name:r.card.name,rowId:last.id,duplicate:true};
    r.crop=URL.createObjectURL(blob);
    batch.unshift(r);
  } else if(!r.page && head()===r && modal.open) {
    if(r.card) cue("good","circle-check","Scanned",r.card.name);
    else if(r.retryPhoto) cue("warn","triangle-exclamation","Photo saved","Reader offline. Retrying automatically…");
    else cue("warn","triangle-exclamation","No match","Photo saved. Use Change card or scan again.");
  }
  if(sheet.open && sheetMode==="edit" && editing===r) {
    const note=$("#editor .reason");
    if(note) note.textContent=r.reason||"Check the printing and finish.";
    if(!selected && !$("#query").value.trim()) {
      candidates(r.candidates);
      selectCard(r.card);
    }
    alignPhoto(r);
  }
  draw();
  scanSound(r);
  return {name:r.card?.name,rowId:r.id};
}
function releasePhoto(row) {
  if(row.crop.startsWith("blob:")) URL.revokeObjectURL(row.crop);
  row.crop="";
  delete row.retryPhoto;
  delete row.appearance;
  delete row.regions;
  delete row.rotation;
  if(!row.card && row.state!=="empty") {
    row.state="review";
    row.reason="Scan photo cleared. Choose the card manually or remove this entry and rescan.";
  }
}

// A settings tab can be in a different browser or use another loopback hostname.
// Check the server only while the scanner is open. Never store images in this signal.
let cleanupMonitor;
function monitorCleanup() {
  let version, checking=false;
  const check=async()=>{
    if(checking) return;
    checking=true;
    try {
      const response=await fetch(base+"/cleanup",{cache:"no-store",signal:AbortSignal.timeout(5000)});
      if(!response.ok) return;
      const next=(await response.json()).version;
      if(cleanupMonitor!==monitor) return;
      if(version!==undefined && next!==version) close();
      version=next;
    } catch { /* Try again when the local server is reachable. */ }
    finally {checking=false;}
  };
  const monitor=cleanupMonitor=setInterval(check,3000);
  check();
}
function close() {
  if(!modal.open) return;
  if(saving) {cleanupPending=true;return;}
  cleanupPending=false;
  if(scanMenu.matches(":popover-open")) scanMenu.hidePopover();
  prices.scanning(false);
  sounds?.close();
  clearInterval(cleanupMonitor);
  cleanupMonitor=null;
  currentRead?.abort();
  currentRead=null;
  reading=Promise.resolve();
  if(picker.open) picker.close();
  if(zoom.open) zoom.close();
  if(sheet.open) sheet.close();
  clearTimeout(timer);
  revision++;
  editing=null;
  clearTimeout(retryTimer);
  retryTimer=null;
  readerCheck++;
  phoneHost.stop();
  cam.stop();
  binderScan.clear();
  for(const row of batch) releasePhoto(row);
  inspecting=selected=correction=null;
  sources.clear();
  for(const container of [sheet,zoom,picker,$("#last"),$("#recent")]) container.replaceChildren();
  clearTimeout(toastTimer);
  $("#toast").hidden=true;
  modal.close();
}
function readerUnavailable() {
  offline=true;
  readerState="Reader offline. Retrying automatically…";
  if($("#readerState")) $("#readerState").textContent=readerState;
  cam.setReaderOnline(false);
  if(!modal.open || retryTimer) return;
  retryTimer=setTimeout(prepareReader,retryDelay);
  retryDelay=Math.min(15000,2*retryDelay);
}
async function prepareReader() {
  const check=++readerCheck;
  clearTimeout(retryTimer);
  retryTimer=null;
  try {
    const response=await fetch(base+"/prepare",{method:"POST",signal:AbortSignal.timeout(25000)});
    if(!response.ok) throw Error();
    const {titles,illustrations}=await response.json();
    if(check!==readerCheck || !modal.open) return;
    readerState=titles && illustrations?
      "Local AI ready · "+titles.toLocaleString()+" titles · "+illustrations.toLocaleString()+" images":
      "Visual index incomplete. Some scans may need manual selection.";
  } catch {
    if(check===readerCheck) readerUnavailable();
    return;
  }
  clearTimeout(retryTimer);
  retryTimer=null;
  offline=false;
  retryDelay=2000;
  cam.setReaderOnline(true);
  if($("#readerState")) $("#readerState").textContent=readerState;
  // Recheck the original photo in its row. Never add a second copy or
  // replace an explicit correction made while the reader was offline.
  let resumed=false;
  for(const r of [...batch].reverse()) {
    if(!r.retryPhoto) continue;
    const photo=r.retryPhoto;
    delete r.retryPhoto;
    if(r.edited || r.card) continue;
    r.state="working";
    r.reason="";
    queuePhoto(r,photo);
    resumed=true;
  }
  if(resumed) {
    draw();
    if(cam.active) cue("wait","spinner fa-spin","Checking saved photos…");
  }
}
function open({status,binder,tags,filterTags:filters=[],save,count,phone=false}) {
  if(modal.open) return;
  onSave=save;
  restore(count);
  if(!defaults || !batch.length) {
    defaults={status:statuses[status],binder,
      tags:[...tags],finish:"Auto",qty:1};
    wishScope=status===2 && binder===-1;
    filterTags=[...filters];
  }
  modal.showModal();
  if(resumedMode!==null){
    const binder=resumedMode;
    resumedMode=null;
    binderScan.mode(binder);
    toast("Resumed "+plural(binderScan.counted().length,"scan"));
  }
  monitorCleanup();
  prices.scanning(true);
  sounds?.open();
  // Build the index while the user is positioning their first card.
  prepareReader();
  if(phone) startPhone(); else connect();
}
let inspecting;
function showZoom() {
  const r=sheet.open?editing:head();
  if(!r?.crop) return;
  inspecting=r;
  const card=sheet.open?selected:r.card;
  const label=card?card.name+" · "+card.code+" #"+card.no:"Capture "+r.id;
  zoom.innerHTML=`<div class="detail-bar"><span id="pixels"></span>
    <button data-act="less" aria-label="Zoom out of capture">${I("minus")}</button>
    <button data-act="fit" title="Fit to window">Fit</button>
    <button data-act="actual" title="Actual pixels">100%</button>
    <button data-act="more" aria-label="Zoom into capture">${I("plus")}</button>
    <button data-dismiss aria-label="Close preview">${I("xmark")}</button></div>
    <div class="detail-scroll"><img alt="${E(title(r))}"></div>
    <div class="detail-bar shortcuts">
      <strong class="cut">${E(label)}</strong>
      <button data-act="area" data-area="title">Title</button>
      <button data-act="area" data-area="symbol">Set symbol</button>
      <button data-act="area" data-area="footer">Collector no.</button>
      ${r.regions?.mark?'<button data-act="area" data-area="mark">Stamp</button>':""}
    </div>`;
  const image=$("#zoom img");
  if(r.rotation===180) image.style.transform="rotate(180deg)";
  image.onload=()=>resizeDetail(0);
  zoom.showModal();
  image.src=r.crop;
}
function focusRegion(key) {
  const image=$("#zoom img"), box=$("#zoom .detail-scroll");
  const areas={title:[.49,.075,.92],symbol:[.87,.59,.21],footer:[.16,.95,.32]};
  const [x,y,width]=inspecting?.regions?.[key] || areas[key];
  resizeDetail(box.clientWidth/(width*image.naturalWidth),[x,y],key);
}
function resizeDetail(size,point,key) {
  const image=$("#zoom img"), box=$("#zoom .detail-scroll");
  if(!image?.naturalWidth) return;
  const fit=Math.min(box.clientWidth/image.naturalWidth,box.clientHeight/image.naturalHeight);
  const ratio=Math.max(.05,Math.min(5,size||fit));
  const x=point?.[0]??(box.scrollLeft+box.clientWidth/2)/Math.max(box.scrollWidth,1);
  const y=point?.[1]??(box.scrollTop+box.clientHeight/2)/Math.max(box.scrollHeight,1);
  for(const b of zoom.querySelectorAll("[data-area]"))
    b.setAttribute("aria-pressed",String(key===b.dataset.area));
  image.style.width=Math.floor(image.naturalWidth*ratio)+"px";
  $("#pixels").textContent=image.naturalWidth+" × "+image.naturalHeight+" · "+Math.round(ratio*100)+"%";
  box.scrollTo(x*box.scrollWidth-box.clientWidth/2,y*box.scrollHeight-box.clientHeight/2);
}
let correction=null;
function changeCard() {
  const r=sheet.open?editing:head();
  if(!r) return;

  correction={row:r,fromEditor:sheet.open};
  picker.innerHTML=`<iframe title="Change card" src="${E(base)}/picker"></iframe>`;
  picker.showModal();
}
picker.addEventListener("close",()=>{picker.replaceChildren();correction=null;});
window.scannerPicker={
  select(child,card) {
    if(!correction || !picker.open || child!==$("#picker iframe").contentWindow) return;
    const {row,fromEditor}=correction;
    if(!batch.includes(row)) throw Error("That scan was removed.");
    sources.set(card.uid,card);
    if(fromEditor) {
      clearTimeout(timer);revision++;
      $("#query").value="";
      candidates([card,...row.candidates.filter(p=>p.uid!==card.uid)]);
      selectCard(card);
      return;
    }
    Object.assign(row,{card,edited:true,corrected:true,candidates:[card,...row.candidates.filter(p=>p.uid!==card.uid)],
      state:"ready",finish:finishOf(row),reason:"",finishWarning:"",retryPhoto:null});
    refreshRepeats();draw();
    toast("Changed to "+card.name);
  },
  close(child) {
    if(child===$("#picker iframe")?.contentWindow) picker.close();
  }

}
const actions={
  close,source,settings,undo,commit,dismiss,closeAll:close,zoom:showZoom,
  playTier:b=>sounds?.preview(+b.dataset.level),
  sample:b=>sounds?.preview(+b.dataset.level,b.form.elements.scanVolume.valueAsNumber),
  phone(){if(!phoneHost.active) startPhone();else toast("Use the phone controls in the camera panel.");},
  size(){
    const on=modal.classList.toggle("maxed"), b=$("#size");
    b.innerHTML=I(on?"compress":"expand");
    b.setAttribute("aria-label",b.title=on?"Restore":"Maximize");
  },
  replace:changeCard,
  lens:()=>cam.lens.toggle(),
  focusControls(){sheet.close();if($("#lens").hidden) cam.lens.toggle();},
  closer:()=>cam.lens.zoom(1),wider:()=>cam.lens.zoom(-1),
  one:()=>cam.lens.zoom(0),
  area:b=>focusRegion(b.dataset.area),
  fit:()=>resizeDetail(0),actual:()=>resizeDetail(1),
  less:()=>resizeDetail($("#zoom img").width/$("#zoom img").naturalWidth/1.4),
  more:()=>resizeDetail($("#zoom img").width/$("#zoom img").naturalWidth*1.4),
  pause:b=>cam.setAutomatic(!cam.automatic),
  next:()=>cam.action(),
  align:()=>cam.align(true),
  center:()=>cam.center(),
  aligned:()=>cam.align(false),
  rotate:()=>cam.rotate(),
  connect:()=>connect(),
  device:b=>connect(b.dataset.device),
  edit:b=>edit(b.dataset.id?byId(b.dataset.id):head()),
  minus:()=>delta(-1),plus:()=>delta(1),
  includeCopy(){
    if(!editing?.card) return;
    editing.includeUid=editing.skipped?printingKey(editing.card):null;
    leaveEditor();draw();
  },
  remove(){
    discard(editing);
    leaveEditor();draw();
  },
  choose:b=>selectCard(sources.get(b.dataset.uid)),
  all(){tab="All";list("finish");},
  review(){tab="Review";list("review");},
  tab(b){tab=b.dataset.tab;list(sheetMode);},
  finish:commit,
  back(){sheet.close();},
  restart(){sheet.close();setPause(false);}
};
function delta(n) {
  const r=head();
  if(!r) return;
  r.qty=Math.max(1,Math.min(9999,r.qty+n));
  draw();
  $("#last [data-act="+(n>0?"plus":"minus")+"]").focus({preventScroll:true});
}
root.addEventListener("click",e=>{
  const b=e.target.closest("[data-act]");
  if(saving || !b || b.disabled || b.closest("[inert]")) return;
  actions[b.dataset.act]?.(b);
  if(e.detail && b.id==="pause") b.blur();
});
root.addEventListener("error",e=>{
  const img=e.target;
  if(img.tagName!=="IMG") return;
  if(img.closest(".art,.photo")) img.parentElement.innerHTML=I("image");
  else img.hidden=true;
},true);
root.addEventListener("change",e=>{
  const el=e.target;
  if(el.name==="status" && el.form?.id==="config") el.dataset.chosen="1";
  if(el.name==="binder" && el.form.id==="config"){
    const f=el.form.elements;
    const d=inv.switchDefaults(+el.form.dataset.binder,Number(el.value),
      slug(f.tags.value.split(",")),filterTags);
    el.form.dataset.binder=d.binder;
    if(!f.status.dataset.chosen && !wishScope) f.status.value=statuses[d.status];
    f.tags.value=d.tags.join(", ");
  }
  if(el.id==="finishChoice" && head()) {
    const r=head();
    r.finish=el.value;r.manualFinish=true;
    if(r.card) {
      if(r.finishWarning) {r.finishWarning="";r.reason="";}
      draw();
    }
  }
});
sheet.addEventListener("keydown",e=>{
  if(e.target.id==="query" && e.key==="Enter") {
    e.preventDefault();
    clearTimeout(timer);
    search(e.target.value.trim());
  }
});
sheet.addEventListener("input",e=>{
  if(e.target.id==="query") {
    clearTimeout(timer);
    revision++;
    const text=e.target.value.trim();
    timer=setTimeout(()=>search(text),200);
  }
});
sheet.addEventListener("submit",e=>{
  e.preventDefault();
  const form=e.target;
  if(form.id==="config") {
    Object.assign(defaults,properties(form));
    compareArt=form.elements.compareArt.checked;
    cam.setMultiple(form.elements.multiple.checked);
    if(form.elements.scanSound) sounds.configure(form.elements.scanSound.checked,form.elements.scanVolume.valueAsNumber);
    refreshRepeats();
    if(!compareArt) for(const row of batch) if(!row.learning) delete row.appearance;
    cam.lens.requestResolution(form.elements.resolution.value);
    sheet.close();draw();toast("Settings applied to new scans");
  } else if(form.id==="editor" && selected && batch.includes(editing)) {
    if(editing.card?.uid!==selected.uid) editing.corrected=true;
    Object.assign(editing,properties(form),{card:selected,reason:"",finishWarning:"",edited:true,state:"ready",retryPhoto:null});
    if(!editing.candidates.some(c=>c.uid===selected.uid)) editing.candidates.unshift(selected);
    refreshRepeats();
    leaveEditor();draw();
  }
});
zoom.addEventListener("close",()=>{inspecting=null;zoom.replaceChildren();});
zoom.addEventListener("click",e=>{if(e.target===zoom || e.target.closest("[data-dismiss]")) zoom.close();});
modal.addEventListener("cancel",e=>{e.preventDefault();close();});
sheet.addEventListener("cancel",e=>{e.preventDefault();if(!saving) dismiss();});
document.addEventListener("keydown",e=>{
  if(!modal.open || saving || sheet.open || zoom.open || picker.open || e.repeat || root.activeElement?.matches("input,select")) return;
  if(!phoneHost.active && e.code==="Space" && !root.activeElement?.matches("button:focus-visible:not(#next)")) {
    e.preventDefault();
    if(!$("#next").disabled) actions.next();
  }
  if(e.key.toLowerCase()==="z" && (e.ctrlKey||e.metaKey)) {e.preventDefault();undo();}
});
window.addEventListener("pagehide",close);
if(window.BroadcastChannel) {
  const cleanupChannel=new BroadcastChannel("deckadence.scanner.cleanup");
  cleanupChannel.onmessage=event=>{if(event.data==="clear") close();};
}
document.addEventListener("visibilitychange",()=>{
  if(modal.open) setPause(document.hidden);
});
window.addEventListener("beforeunload",e=>{
  if(draft.failed && binderScan.counted().length) {e.preventDefault();e.returnValue=true;}
});
const canScan=()=>!phoneHost.active && modal.open && !document.hidden && !sheet.open && !picker.open && !zoom.open && !saving;
const binderScan=window.createBinderScan({$,base,cam,batch,printingKey,makeRow,releasePhoto,queuePhoto,applyRead,draw,entry,edit,
  cue,toast,controls,active:()=>modal.open});
cam.init({$,cue,controls,capture,recognize,canScan,toast,source,
  canWatch:()=>!cam.binder || !binderScan.busy(),readPage:binderScan.capture});
let phoneBatch=0;
function startPhone() {
  phoneBatch++;
  phoneHost.begin();
}
function phoneLatest() {
  const page=cam.binder && binderScan.latest();
  const mobilePage=page?.phoneBatch===phoneBatch?page:null;
  const top=head(), r=!cam.binder && top?.phoneBatch===phoneBatch?top:null;
  const q=pricing&&quoteFor(r);
  return {batchValue,wishValue,wanted:r?.status==="Wish list",each:q?prices.priceText(q):"",vendor:q?.vendor||"",tier:q?prices.tier(q.cents):0,
    binder:cam.binder,multiple:cam.multiple,reading:binderScan.busy(),one:binderScan.one,visible:!!page && binderScan.visiblePage===page,
    issue:cam.binder && binderScan.pageIssue?.phoneBatch===phoneBatch?binderScan.pageIssue:null,
    page:mobilePage?{number:page.number,...binderScan.summary(page),marks:binderScan.marks(page),
      pockets:binderScan.rowsFor(page).map(row=>({slot:row.slot,name:(row.card||row.evidence==="title_only")?title(row):"",code:row.card?.code||"",
        no:row.card?.no||"",finish:finishOf(row),foilLabel:foilLabel(row.card),duplicate:!!row.duplicate,skipped:row.skipped}))}:null,
    seq:mobilePage?.phoneSeq||r?.phoneSeq||0,name:r?.card?.name||"",code:r?.card?.code||"",no:r?.card?.no||"",
    finish:r?finishOf(r):defaults?.finish,foilLabel:foilLabel(r?.card),qty:sum(binderScan.ready()),ready:r?.state==="ready",
    paused:!modal.open || saving || sheet.open || picker.open || zoom.open};
}
async function phoneDelivery(event,blob) {
  if(event.kind==="mode") {binderScan.mode(event.binder);return;}
  if(event.kind==="unique") {if(binderScan.one!==event.one) $("#uniquePrinting").click();return;}
  if(event.kind==="page") {
    if(!cam.binder) binderScan.mode(true);
    await binderScan.capture(blob,event.auto,{phoneBatch,phoneSeq:event.seq});
    return;
  }
  if(event.kind==="card") {
    const r=makeRow(URL.createObjectURL(blob));
    applyRead(r,event.result);
    r.phoneBatch=phoneBatch;r.phoneSeq=event.seq;
    batch.unshift(r);
    draw();
    scanSound(r);
    if(r.card) cue("good","circle-check","Scanned",r.card.name+" · Ready");
    else cue("warn","camera","Photo received","Use Change card to identify it.");
    return;
  }
  const page=binderScan.latest();
  const match=page?.phoneBatch===phoneBatch && page.phoneSeq===event.target;
  if(match && event.kind==="undo") return binderScan.undoPage(page);
  const r=match?binderScan.rowsFor(page).find(row=>row.slot===event.slot):head();
  if(!r || (!match && (r.phoneBatch!==phoneBatch || r.phoneSeq!==event.target))) return;
  if(event.kind==="undo") return undo();
  if(event.kind==="include" && match && r.card) {
    r.includeUid=event.include?printingKey(r.card):null;draw();return;
  }
  if(event.kind==="replace") {
    const card=event.card;
    Object.assign(r,{card,edited:true,corrected:true,state:"ready",finish:finishOf(r),reason:"",finishWarning:"",
      candidates:[card,...r.candidates.filter(c=>c.uid!==card.uid)]});
    refreshRepeats();draw();if(!match) cue("good","circle-check","Card changed",card.name);
  }
  if(event.kind==="finish" && r.card && finishes.includes(event.finish)) {
    r.finish=event.finish;r.manualFinish=true;r.finishWarning="";r.reason="";draw();
  }
}
const phoneHost=window.createPhoneHost?.({$,base,cam,cue,draw,latest:phoneLatest,deliver:phoneDelivery,connect,toast}) || {active:false,stop(){}};
window.addEventListener("storage",e=>{
  if(e.key===draft.key && onCount && !modal.open) restore(onCount);
});
window.addEventListener("pageshow",e=>{if(e.persisted && onCount) restore(onCount);});
window.catalogueScanner={open,restore,previewSound:sounds?.master?level=>sounds.preview(level):null};
})();
