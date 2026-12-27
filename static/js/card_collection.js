(() => {
"use strict";
const host=document.getElementById("catalogue");
if(!host.shadowRoot){
  const tmpl=host.querySelector("template");
  host.attachShadow({mode:"open"}).append(tmpl.content);
}
const root=host.shadowRoot,$=selector=>root.querySelector(selector);
const {icon:I,escapeText:E,join:J}=window.CommanderCards;
const inv=window.CatalogueInventory;
const {lots,byID,palette,decks,finishes,statuses,used,free,available,includesUpgrades,fold,slug}=inv;
const num=n=>n.toLocaleString("en-US");
const modal=$("#popup"),zoom=$("#zoom"),hover=$("#hover"),q=$("#query");

const detailFloat=matchMedia("(max-width: 1199px)");
const library=[
 ["all","layer-group","All cards"],["upgrades","circle-up","Upgrades"],["decks","cubes","In decks"],
 ["sets","layer-group","In sets"],["unavailable","circle-minus","Not available"],
 ["owned","circle-check","Owned"],["proxy","clone","Proxy"],["wish","star","Wish list"]
];
const sorts=[["recent","Recently added"],["name","Name A–Z"],["name-desc","Name Z–A"],["setNumber","Set Code / #"],
  ["status","Status A–Z"],["status-desc","Status Z–A"],["qty","Most copies"],["qtyAsc","Fewest copies"],
  ["mana","Mana value"],["rarity","Rarity"],["type","Type"]];
// The column ID is also its first-click sort key. Keep saved sort preferences valid.
const columnSorts={
  name:{asc:"name",desc:"name-desc"},status:{asc:"status",desc:"status-desc"},
  qty:{asc:"qtyAsc",desc:"qty"},price:{asc:"priceAsc",desc:"price"},total:{asc:"totalAsc",desc:"total"}
};
function sortDirection(key){
  const {asc,desc}=columnSorts[key];
  return state.sort===asc?"asc":state.sort===desc?"desc":"";
}
function nextSort(key){
  const {asc,desc}=columnSorts[key];
  return state.sort===asc?desc:state.sort===desc?asc:key;
}
const pageSizes=[25,50,100,200,500];
const state={scope:"all",id:"",q:"",filters:{tags:[]},sort:"recent",group:"none",view:"list",page:0,size:50,
  focus:null,selected:new Map(),showTags:false};
let rows=[],summary=inv.summary(),lastCheck=null,toastTimer,queryTimer,hoverTimer;
const option=(value,label,current)=>`<option value="${E(value)}" ${String(value)===String(current)?"selected":""}>${E(label)}</option>`;
const qualities={NM:"Near Mint",LP:"Light Play",MP:"Medium Play",HP:"Heavy Play",DMG:"Damaged"};
const qualityChoices=(current="NM")=>J(Object.entries(qualities),([code,name])=>option(code,code+" – "+name,current));
const choices=(values,value)=>J(values,(name,i)=>option(i,name,value));
const choiceText=(values,value)=>J(values,name=>option(name,name,value));
const btn=(cmd,label,icon="",id="",cls="")=>`<button type="button" data-do="${cmd}" data-id="${E(id)}" class="${cls}">${icon?I(icon):""}${E(label)}</button>`;
const tiny=(cmd,label,icon,id="")=>`<button type="button" data-do="${cmd}" data-id="${E(id)}" class="plain tiny" aria-label="${E(label)}" title="${E(label)}">${I(icon)}</button>`;
const check=(key,label,on)=>`<label class="tick"><input type="checkbox" name="${key}" ${on?"checked":""}>${E(label)}</label>`;
const binderName=inv.binderPath;
const binderOptions=i=>option(-1,"Unsorted",i)+J(inv.binderTree().ordered,node=>
  option(node.id,node.path+(node.included?"":" · Excluded from upgrades"),i));
const collapsed=new Set();
function newFolderDefaults(parent){
  const {status,finish,tags}=inv.defaultsFor(parent);
  return {defaultStatus:status,defaultFinish:finish,defaultTags:tags,includeInUpgrades:includesUpgrades(parent),
    showSubfolders:!!inv.binders[parent]?.showSubfolders};
}
function parentOptions(current,editing){
  const choices=inv.binderTree().ordered.filter(n=>n.id!==editing&&!n.ancestors.includes(editing));
  return option(-1,"Top level",current)+J(choices,n=>option(n.id,n.path,current));
}
const card=l=>byID.get(l.uid);
const lot=()=>lots.get(state.focus);
const pageItems=()=>rows.slice(state.page*state.size,(state.page+1)*state.size);
const amount=l=>inv.amount(l,state.scope,state.id);
const setLabel=code=>inv.destinations[code]?inv.destinations[code][0]+" · "+code:code;
function destinationOptions(codes,value,query=""){
  const term=fold(query);
  return J(codes.filter(code=>!term||fold(setLabel(code)).includes(term)).sort((a,b)=>
    Number(!!inv.destinations[b]?.[1])-Number(!!inv.destinations[a]?.[1])||setLabel(a).localeCompare(setLabel(b))),
    code=>option(code,(inv.destinations[code]?.[1]?"Custom · ":"")+setLabel(code),value));
}
function assignedSets(){
  const codes=new Set(state.id?[state.id]:[]);
  for(const l of lots.values())for(const code of Object.keys(l.setAssign||{}))codes.add(code);
  return destinationOptions([...codes],state.id);
}
const iconSet=p=>p.icon?`<img class="emblem ${E(p.rarity)}" alt="${E(p.rarity)}" src="/static/${E(p.icon)}">`:I("diamond");
const edition=p=>`<span title="${E(p.set)} · ${E(p.rarity)}" class="edition">${iconSet(p)} ${E(p.code)} <span>#${E(p.no)}</span></span>`;
function finishName(l){
  if(l.finish!==1)return finishes[l.finish];
  const p=card(l);
  return p?.treatments?.map(t=>inv.treatmentOptions[t]).join(" / ")||(p?.surge?"Surge Foil":"Foil");
}
const badge=l=>`<span class="badge c${l.status}">${I(library[5+l.status][1])} ${statuses[l.status]}</span>`;
const tagColor=t=>[...t].reduce((s,c)=>s+c.charCodeAt(0),0)%palette.length;
const pill=t=>`<button type="button" data-do="tag" data-id="${E(t)}" class="pill" style="--t:${palette[tagColor(t)]}" title="Filter by ${E(t)}">${E(t)}</button>`;

const base=host.dataset.url;
const alternate=document.getElementById("alternateImageOverlay");
const artVersions=new Map();
const cardSizes=window.DeckadenceCardSizes;
const effects=window.DeckadenceCardEffects;
effects?.watch?.(root);
window.DeckadenceCardFinishing?.watch?.(root);
const gridSizeKey="deckadence.catalogue.gridSize";
let gridSize="auto";
try{gridSize=cardSizes.normalize(localStorage.getItem(gridSizeKey));}catch{}
function sizeGrid(){
  const grid=$(".tiles");
  if(!grid)return;
  $("#gridZoom").value=String(gridSize);
  grid.style.gridTemplateColumns=gridSize==="auto"?"":`repeat(auto-fill,minmax(0,min(100%,${cardSizes.pixels(gridSize)}px)))`;
}
const backs=new Map(),flipping=new Set();
const isBack=l=>!!l&&card(l)?.dual&&backs.get(l.id)===l.uid;
const glitter='<span class="foil-background card-effect-rainbow" aria-hidden="true"></span><span class="sim-product-sparkles" aria-hidden="true"></span>';
function faceImage(l,lazy=false){
  // Skip saved artwork on the image only. Its wrapper still handles foil and tilt.
  const p=card(l),back=isBack(l);
  return `<span class="catalogue-face" data-card-effects data-is-foil="${+!!l.finish}" data-card-surge="${+!!p.surge}" data-touch-tilt>
    <img class="cardface chaos-pack-view-image" ${l.status===1?"":'data-card-finishing="off"'} ${lazy?'loading="lazy"':""} decoding="async" data-entry="${l.id}" data-card-uuid="${E(p.uid)}" data-card-name="${E(p.card_name)}"
      data-card-flip-face="${back?"back":"front"}" src="${srcFor(p,l)}" alt="${E(p.card_name)}${back?" (back)":""}"></span>`;
}
function flipControl(l){
  if(!card(l).dual)return "";
  const label=isBack(l)?"Show front":"Show back";
  return `<button type="button" class="turn-face" data-do="flip" data-id="${l.id}" title="${label}" aria-label="${label}" aria-pressed="${!!isBack(l)}">${I("rotate")} </button>`;
}
async function flipEntry(l){
  if(!l||!card(l).dual||flipping.has(l.id))return;
  flipping.add(l.id);
  const back=!isBack(l),p=card(l),src=artUrl(p,l,back);
  try{
    const preload=new Image();
    preload.src=src;
    await preload.decode();
    if(lots.get(l.id)?.uid!==l.uid||lots.get(l.id)?.status!==l.status)return;
    if(back)backs.set(l.id,l.uid);else backs.delete(l.id);
    const label=back?"Show front":"Show back";
    for(const b of root.querySelectorAll(`[data-do="flip"][data-id="${l.id}"]`)){
      b.setAttribute("aria-label",label);
      b.setAttribute("aria-pressed",String(back));
      b.title=label;
    }
    await Promise.all(Array.from(root.querySelectorAll(`img[data-entry="${l.id}"]`),img=>{
      const swap=()=>{
        img.dataset.cardFlipFace=back?"back":"front";
        img.src=src;
        if(img.classList.contains("cardface"))img.alt=p.card_name+(back?" (back)":"");
      };
      if(effects&&img.getClientRects().length)return effects.flip(img,swap);
      swap();
    }));
  }catch{
    const message="Unable to load the "+(back?"back":"front")+" image.";
    if(zoom.open||modal.open){
      const parent=zoom.open?zoom:modal;
      let hint=parent.querySelector(".face-error");
      if(!hint){hint=document.createElement("div");hint.className="face-error";hint.role="alert";parent.append(hint);}
      hint.textContent=message;
      setTimeout(()=>hint.remove(),3000);
    }else notify(message);
  }finally{flipping.delete(l.id);}
}
function artUrl(p,entry,back){
  const url=new URL("/chaos-card-image-preview/"+encodeURIComponent(p.uid),location.href);
  if(entry){
    url.searchParams.set("image_owner_kind","catalogue");
    url.searchParams.set("image_owner_id",entry.id);
    if(artVersions.has(entry.id))url.searchParams.set("v",artVersions.get(entry.id));
  }
  // Separate real printings from cached proxy art when an entry changes status.
  if(entry?.status!==1)url.searchParams.set("original_art","1");
  if(back)url.searchParams.set("face","back");
  return url.pathname+url.search;
}
const srcFor=(p,entry)=>E(artUrl(p,entry,isBack(entry)));
const mini=(p,lazy=true,l=null)=>`<span class="art" data-preview="${E(p.uid)}"><img ${l?`data-entry="${l.id}"`:""} ${lazy?'loading="lazy"':''} decoding="async" alt="" src="${srcFor(p,l)}"></span>`;
const deckChoices=value=>J(Object.keys(decks).sort((a,b)=>decks[a].localeCompare(decks[b])),i=>option(i,decks[i],value));
function report(err){
  if(modal.open && $("#error"))$("#error").textContent=err.message;
  else notify(err.message);
  if(!modal.open)drawInspector();
}
const printing=window.iMomirCardSearchModal.init({
  searchUrl:host.dataset.search,
  originalArtwork:true,
  allowMultiplePrintings:true,
  getAddSubtitle:()=>"Choose printings and set the details for the copies you’re adding.",
  addPrintings,
  addAllResultsUrl:base+"/search/recent",
  addAllResultsText:"Add All Results",
  addAllResultsConfirmMessage:"Add the most recent matching printing of each card to your catalogue using the current settings? Matching entries will increase in quantity.",
  bulkImportUrl:base+"/import-list",
  bulkImportAddMostRecentUrl:base+"/import-list/recent",
  bulkImportAddMostRecentText:"Add Most Recent",
  bulkImportAddMostRecentConfirmMessage:"Add matching cards with quantities from the list and the selected status, finish, binder and tags?",
  showMessage:text=>text&&notify(text),
  onChangePrintingSuccess(data,ui){
    inv.switched(data);
    if(state.filters.alternate)updateArtwork();
    ui.close();
    refresh({changed:true,keep:true});
    notify("Printing updated");
  }
});
const printer=window.iMomirPrintExportModal.init({
  printUrl:host.dataset.print,exportZipUrl:host.dataset.print,
  showMessage:(text,error)=>text&&(error?window.iMomirToast?.error(text):notify(text))
});
function printEntries(ids){
  if(!ids.length)return;
  if(ids.length>10000)throw Error("Select up to 10,000 cards per print run.");
  const total=ids.reduce((n,id)=>n+lots.get(id).qty,0);
  modal.close();hideHover();
  document.getElementById("catalogueQuantityLabel").textContent=`Use catalogue quantities (${num(total)} total)`;
  printer.open({subtitle:`${num(ids.length)} selected · One copy of each. Use Settings for catalogue quantities.`,
    extraFormFields:{catalogue_ids:JSON.stringify(ids),catalogue_revision:inv.revision}});
}
function afterClose(overlay,entry){
  const watcher=new MutationObserver(()=>{
    if(!overlay.classList.contains("hidden"))return;
    watcher.disconnect();
    if(overlay===alternate){
      alternate.dataset.imageOwnerKind="";
      alternate.dataset.imageOwnerId="";
    }
    artVersions.set(entry.id,Date.now());
    if(overlay===alternate&&state.filters.alternate)updateArtwork();
    drawResults();drawInspector();
  });
  watcher.observe(overlay,{attributes:true,attributeFilter:["class","aria-hidden"]});
}
async function cardAction(cmd,l){
  modal.close();hideHover();
  const p=card(l);
  if(cmd==="reprint"){
    addFields.hidden=true;
    await printing.openChangePrinting({
      currentCardUuid:l.uid,cardName:p.card_name,
      subtitle:`Choose a printing for ${p.card_name}. This updates ${l.qty===1?"this copy":"all "+l.qty+" copies in this entry"}. Tags and assignments stay with it.`,
      updateUrl:base+"/"+l.id+"/printing?revision="+inv.revision
    });
  }else if(cmd==="alternate"){
    if(l.status!==1)return;
    alternate.dataset.imageOwnerKind="catalogue";
    alternate.dataset.imageOwnerId=l.id;
    afterClose(alternate,l);
    await window.iMomirAlternateImage.open(l.uid,p.card_name,{foilUpdateUrl:"",isFoil:l.finish?"1":"0"});
  }else{
    if(!window.iMomirUpscaleControl)throw Error("Enable card upscaling controls in Settings to use Upscale.");
    const url=new URL(host.dataset.upscale.replace("__CARD__",encodeURIComponent(l.uid)),location.href);
    url.searchParams.set("image_owner_kind","catalogue");
    url.searchParams.set("image_owner_id",l.id);
    const opening=window.iMomirUpscaleControl.openUrl(url.href);
    const overlay=document.querySelector(".imomir-image-compare-overlay");
    if(overlay)afterClose(overlay,l);
    await opening;
  }
}

const selectedName=()=>state.scope==="binder"?binderName(state.id):state.scope==="deck"?decks[state.id]:
  state.scope==="set"?setLabel(state.id):library.find(([k])=>k===state.scope)[2];
function notify(text){
  const notice=$("#notice");
  notice.textContent=text;
  notice.hidden=false;clearTimeout(toastTimer);
  toastTimer=setTimeout(()=>notice.hidden=true,3600);
}
// Values use the displayed quantity (for example only the copies in a deck).
// The inspector always shows the complete entry being edited.
const prices=window.CataloguePrices;
const pricing=prices.enabled;
const priceFinishes=["normal","foil","etched"];
const priceFor=l=>l.status===1?null:prices.get(l.uid,priceFinishes[l.finish],l.quality);
// Open directly from a lot or the current catalogue scope, even when another lot has focus.
function cardHistoryIcon(l){
  return l.status!==1 && l.binder>=0 ? tiny("cardHistory","Card price history","chart-line",l.id) : "";
}
function openHistory(cmd,id){
  const entry=lots.get(id);
  const b=cmd==="binderHistory"?+id:entry?.binder??-1;
  const binder=inv.binders[b];
  const tracked=inv.binders.filter(x=>x.priceHistory);
  const options={enabled:binder?!!binder.priceHistory:!!tracked.length,interval:binder?.historyInterval||"Week"};
  if(binder)options.configure=()=>{
    if(modal.open)modal.close();
    run("binder",String(b)).then(()=>$("#form [name=priceHistory]")?.focus()).catch(report);
  };
  let query,title,subtitle;
  if(cmd==="cardHistory"||cmd==="editionHistory"){
    if(!entry||!binder||entry.status===1)return;
    const p=card(entry);
    if(cmd==="cardHistory"){
      query={scope:"card",binder:b,uid:entry.uid,finish:entry.finish,quality:entry.quality||"NM"};
      title=p.card_name;
      subtitle=[p.code+" #"+p.no,finishName(entry),query.quality,binderName(b)].join(" · ");
      options.wish=entry.status===2;
    }else{
      query={scope:"edition",binder:b,code:p.code};
      title=p.set+" · "+p.code;
      subtitle="Owned in "+binderName(b);
    }
  }else if(cmd==="binderHistory"){
    query={scope:"binder",binder:b};
    title=binderName(b);
    subtitle="Owned cards in this binder";
  }else{
    const assigned=cmd==="setHistory";
    query=assigned?{scope:"assigned",code:id}:{scope:"all"};
    title=assigned?setLabel(id):"All tracked binders";
    subtitle=(assigned?"Assigned copies":"Owned cards")+" in "+tracked.length+" tracked binder"+(tracked.length===1?"":"s");
  }
  hideHover();
  window.CatalogueHistory.open($("#dc-history"),query,{...options,title,subtitle});
}
const priceSort=()=>sortDirection("price")||sortDirection("total");
const minimums=[2,20,100];
let candidates=[],priceTimer,backgroundTimer;
if(pricing){
  sorts.push(["price","Price high to low"],["priceAsc","Price low to high"],["total","Total high to low"],["totalAsc","Total low to high"]);
  $("#results").classList.add("priced");
  $("#context").insertAdjacentHTML("afterend",`<div id="valuation" hidden>
    <label title="Preferred price source for this tab">${I("tags")}<select aria-label="Price source" data-select="priceSource">${J(Object.entries(prices.vendors),([id,name])=>option(id,name,prices.source))}</select></label>
    <small>USD</small><span></span><b></b></div>`);
}
function valueFilters(){
  if(!pricing)return "";
  const icons=["coins","gem","crown"];
  return '<div class="caption">Card value</div>'+J(minimums,(value,i)=>
    `<button type="button" data-do="minimum" data-tier="${i+1}" data-id="${value}" class="sideitem" aria-pressed="${state.filters.minimum===value}">
      <span class="si">${I(icons[i])}</span>$${value} and up<small data-threshold="${value}"></small></button>`);
}
function priceRows(){
  const min=state.filters.minimum;
  let out=min?candidates.filter(l=>priceFor(l)?.cents>=min*100):candidates;
  const direction=priceSort();
  if(!direction)return out;
  const total=sortDirection("total"),sign=direction==="asc"?1:-1;
  const value=l=>{
    const cents=priceFor(l)?.cents;
    return cents==null?Infinity:cents*(total?amount(l):1)*sign;
  };
  return [...out].sort((a,b)=>value(a)-value(b)||b.order-a.order);
}
const groupHeadings=new Map();
function orderedRows(){
  const sorted=priceRows();
  groupHeadings.clear();
  if(state.group==="none")return sorted;
  let start=0;
  return inv.groupRows(sorted,state.group).flatMap(({label,detail,entries})=>{
    const heading={label,detail,count:entries.length};
    const end=start+entries.length;
    // Repeat the heading when a group continues on the following page.
    groupHeadings.set(start,heading);
    for(let i=start+state.size-start%state.size;i<end;i+=state.size)groupHeadings.set(i,heading);
    start=end;
    return entries;
  });
}
function groupHeading(index){
  const group=groupHeadings.get(state.page*state.size+index);
  if(!group)return "";
  const {label,detail,count}=group;
  return `<h3 class="catalogue-group"><span>${E(label)}</span>
    <small title="${num(count)} ${count===1?"entry":"entries"} in this group">${num(count)}</small>
    ${detail&&detail!==label?`<span class="group-detail">${E(detail)}</span>`:""}</h3>`;
}
function priceCells(l){
  const q=priceFor(l);
  if(!q)return "";
  const each=prices.priceText(q);
  return `<button type="button" class="plain lot-price${l.status===2?" wish-price":""}" data-do="compare" data-id="${l.id}" title="${prices.compare(q)}" aria-label="Compare prices for ${E(card(l).card_name)}">
    <span data-tier="${prices.tier(q.cents)}">${each}</span><b>${q.cents==null?each:prices.money(amount(l)*q.cents)}</b></button>`;
}
function comparison(l){
  const q=priceFor(l), tier=prices.tier(q.cents), each=prices.priceText(q);
  return `<div class="market-line"><span class="unit-history">Price per card ${cardHistoryIcon(l)}</span><b data-tier="${tier}">${each}</b></div>
    ${J(Object.entries(prices.vendors),([id,name])=>{
      const offer=q.prices?.[id];
      return `<div><span>${name} ${q.cents!=null&&name===q.vendor?I("check"):""}${offer?.stale?" · Cached":""}</span>
        <strong>${q.pending&&offer?.price==null?"…":prices.vendorPrice(offer)}</strong></div>`;
    })}
    <div class="market-line"><span>${l.qty} × ${each}</span><b>${q.cents==null?each:prices.money(q.cents*l.qty)}</b></div>
    ${window.catalogueScanner?.previewSound?`<button type="button" class="plain" data-do="sound" data-tier="${tier}" data-id="${tier}" title="Play ${prices.levels[tier]}">${I("volume-high")} ${prices.levels[tier]}</button>`:""}`;
}
function updatePrices(){
  if(!pricing)return;
  const box=$("#valuation");
  box.hidden=!lots.size||state.scope==="proxy"||state.filters.status==="Proxy"||
    (rows.length>0&&rows.every(l=>l.status===1));
  const wish=state.scope==="wish"||state.filters.status==="Wish list"||
    (rows.some(l=>l.status===2)&&!rows.some(l=>l.status===0));
  box.classList.toggle("wish-price",wish);
  const owned=rows.filter(l=>l.status===(wish?2:0));
  const total=prices.total(owned,priceFor,amount);
  const grade=owned[0]?.quality;
  box.querySelector("small").textContent=grade&&owned.every(l=>l.quality===grade)?"USD · "+qualities[grade]:"USD";
  box.querySelector("span").textContent=wish?"Wish list cost":"Owned value";
  box.querySelector("b").textContent=total.text;
  box.title=num(total.known)+" of "+num(total.count)+" cards priced · "+(wish?"Wish list":"Owned only, excluding proxies and wish list")+
    (total.known<total.count?" · Partial value":"");
  const counts=minimums.map(()=>0);
  for(const l of candidates){
    const cents=priceFor(l)?.cents;
    for(let i=0;i<minimums.length;i++)if(cents>=minimums[i]*100)counts[i]+=amount(l);
  }
  for(const el of root.querySelectorAll("[data-threshold]"))el.textContent=num(counts[minimums.indexOf(+el.dataset.threshold)]);
  for(const el of root.querySelectorAll(".lot-price")){
    const l=lots.get(el.dataset.id);
    if(!l||l.status===1)continue;
    const q=priceFor(l), each=prices.priceText(q);
    el.title=prices.compare(q);
    el.firstElementChild.textContent=each;
    el.firstElementChild.dataset.tier=prices.tier(q.cents);
    el.lastElementChild.textContent=q.cents==null?each:prices.money(amount(l)*q.cents);
  }
  if(lot()&&lot().status!==1)for(const el of root.querySelectorAll(".market-detail"))el.innerHTML=comparison(lot());
}
function requestPrices(){
  if(!pricing)return;
  // Yield between chunks even when the catalogue contains many thousands of cards.
  clearTimeout(backgroundTimer);
  let start=0;
  function enqueue(){
    const end=Math.min(start+400,candidates.length);
    for(;start<end;start++){
      const l=candidates[start];
      if(l.status!==1)prices.request(l.uid,priceFinishes[l.finish],"background",l.quality);
    }
    if(start<candidates.length)backgroundTimer=setTimeout(enqueue,40);
  }
  backgroundTimer=setTimeout(enqueue,80);
}
prices.subscribe(()=>{
  if(!pricing||priceTimer)return;
  priceTimer=setTimeout(()=>{
    priceTimer=0;
    if(prices.isScanning)return;
    if(state.filters.minimum||priceSort()){
      const next=orderedRows();
      if(next.length!==rows.length||next.some((l,i)=>l.id!==rows[i].id)){
        rows=next;
        state.page=Math.min(state.page,Math.max(0,Math.ceil(rows.length/state.size)-1));
        if(!state.focus&&rows.length){state.focus=pageItems()[0].id;drawInspector();}
        drawResults();drawContext();
      }
    }
    updatePrices();
  },100);
});

// Folder icons are either a local set code or an uploaded SVG. Render
// uploads only as images, never insert SVG markup into the page.
function binderIcon(value,standard="folder",color=""){
  const path=value?.startsWith("set:")&&inv.destinations[value.slice(4)]?.[2];
  const src=path?"/static/"+path:value?.startsWith("svg:")?"data:image/svg+xml;base64,"+value.slice(4):"";
  if(!src)return I(standard);
  if(color)return `<span class="binder-symbol tinted" style="mask-image:url(&quot;${E(src)}&quot;)"></span>`;
  return `<img class="binder-symbol${path?" set-symbol":""}" alt="" src="${E(src)}">`;
}
function iconChooser(id){
  const color=inv.binders[id]?.iconColor,standard=palette[id%palette.length];
  return `<section class="icon-chooser">
    <div><span id="iconPreview"></span><span><b>Folder icon</b><small id="iconLabel"></small></span>
      ${btn("clearIcon","Default","","","plain text")}</div>
    <div>${btn("pickSetIcon","Set symbol","layer-group")}${btn("uploadIcon","Upload SVG","upload")}
      <input id="svgFile" type="file" accept=".svg,image/svg+xml" hidden></div>
    <div class="icon-color"><label for="iconColor">Icon color</label>
      <input id="iconColor" type="color" value="${color||standard}" data-standard="${standard}" data-custom="${color?"1":"0"}">
      ${btn("resetColor","Reset color","","","plain text")}</div>
    <div id="symbolPicker" hidden>
      <input type="search" id="symbolQuery" aria-label="Search set icons" placeholder="Set code or name" autocomplete="off">
      <div id="symbols"></div>
    </div></section>`;
}
function showIcon(value){
  const panel=$(".icon-chooser");
  panel.dataset.icon=value;
  const input=$("#iconColor"),color=input.dataset.custom==="1"?input.value:"";
  $("#iconPreview").style.color=input.value;
  $("#iconPreview").innerHTML=binderIcon(value,$("#form [name=parent]").value==="-1"?"book":"folder",color);
  $('[data-do="resetColor"]').hidden=!color;
  $("#iconLabel").textContent=value.startsWith("set:")?setLabel(value.slice(4)):value?"Uploaded SVG":"Default";
  $("#symbolPicker").hidden=true;
  $('[data-do="clearIcon"]').hidden=!value;
}
function searchSymbols(){
  const term=fold($("#symbolQuery").value.trim());
  const results=Object.keys(inv.destinations).filter(code=>inv.destinations[code][2]&&fold(setLabel(code)).includes(term));
  results.sort((a,b)=>Number(fold(b)===term)-Number(fold(a)===term)||Number(fold(b).startsWith(term))-Number(fold(a).startsWith(term))||a.localeCompare(b));
  $("#symbols").innerHTML=J(results,code=>`<button type="button" class="plain" data-do="setIcon" data-id="${E(code)}">
    <img class="binder-symbol set-symbol" alt="" loading="lazy" src="/static/${E(inv.destinations[code][2])}">
    <b>${E(code)}</b><span>${E(inv.destinations[code][0])}</span></button>`)||'<p>No matching set symbols.</p>';
  $("#symbols").scrollTop=0;
}
async function loadSymbol(input){
  const file=input.files[0];
  if(!file)return;
  input.value="";
  $("#error").textContent="";
  const save=$("#form [type=submit]");
  save.disabled=true;
  try{
    const raw=await new Promise((resolve,reject)=>{
      const reader=new FileReader();
      reader.onload=()=>resolve(reader.result.split(",")[1]);
      reader.onerror=reject;
      reader.readAsDataURL(file);
    });
    const image=new Image();
    image.src="data:image/svg+xml;base64,"+raw;
    await image.decode();
    if(input.isConnected)showIcon("svg:"+raw);
  }catch{
    if(input.isConnected)report(Error("Choose a valid SVG image."));
  }finally{save.disabled=false;}
}
const binderMenu=document.createElement("div");
binderMenu.id="binderMenu";
binderMenu.popover="auto";
binderMenu.setAttribute("role","menu");
function openBinderMenu(button,x,y){
  const id=button.dataset.id, binder=inv.binders[id];
  if(!binder)return;
  if(binderMenu.matches(":popover-open"))binderMenu.hidePopover();
  (modal.open?modal:root).append(binderMenu);
  binderMenu.setAttribute("aria-label",binder.name);
  binderMenu.innerHTML=`<strong>${E(binder.name)}</strong>`+
    btn("newFolder","Add Folder","plus",id)+btn("changeIcon","Change icon","icons",id)+
    btn("binder",binder.parent>=0?"Folder settings":"Binder settings","gear",id);
  const buttons=binderMenu.querySelectorAll("button");
  for(const b of buttons)b.setAttribute("role","menuitem");
  binderMenu.showPopover({source:button});
  const rect=binderMenu.getBoundingClientRect(), bounds=button.getBoundingClientRect();
  binderMenu.style.left=Math.max(5,Math.min(x||bounds.left+18,innerWidth-rect.width-6))+"px";
  binderMenu.style.top=Math.max(5,Math.min(y||bounds.bottom,innerHeight-rect.height-6))+"px";
  buttons[0].focus({preventScroll:true});
}
root.addEventListener("contextmenu",ev=>{
  const button=ev.target.closest(".binder-row")?.querySelector(".sideitem");
  if(!button)return;
  ev.preventDefault();
  openBinderMenu(button,ev.clientX,ev.clientY);
});
binderMenu.addEventListener("click",ev=>{
  if(ev.target.closest("button"))binderMenu.hidePopover();
});
binderMenu.addEventListener("keydown",ev=>{
  if(ev.key!=="ArrowUp"&&ev.key!=="ArrowDown")return;
  ev.preventDefault();
  const buttons=[...binderMenu.querySelectorAll("button")];
  buttons[(buttons.indexOf(ev.target)+(ev.key==="ArrowDown"?1:-1)+buttons.length)%buttons.length].focus();
});
root.addEventListener("input",ev=>{
  if(ev.target.id==="symbolQuery")searchSymbols();
  if(ev.target.id==="iconColor"){
    ev.target.dataset.custom="1";
    showIcon($(".icon-chooser").dataset.icon);
  }
});

function siblingsOf(id){
  const {nodes,roots}=inv.binderTree();
  return nodes[nodes[id].parent]?.children||roots;
}
async function moveBinder(id,to,area){
  const ids=siblingsOf(id).map(node=>node.id),from=ids.indexOf(id);
  if(from===to||to<0||to>=ids.length||inv.busy)return;
  ids.splice(from,1);
  ids.splice(to,0,id);
  const list=inv.binders.slice();
  ids.forEach((key,order)=>{list[key]={...list[key],order};});
  await inv.commit([],"Binder order updated",list);
  $("#undo").hidden=false;
  $("#sidebar").innerHTML=updateSidebar();
  if(modal.open&&modal.dataset.mode==="browse")modal.querySelector(".inner").innerHTML=updateSidebar();
  const moved=area.querySelector(`.binder-row .sideitem[data-id="${id}"]`);
  moved?.focus({preventScroll:true});
  moved?.scrollIntoView({block:"nearest"});
}
root.addEventListener("keydown",ev=>{
  const item=ev.target.closest(".binder-row .sideitem");
  if(!item||!ev.altKey||!["ArrowUp","ArrowDown"].includes(ev.key))return;
  ev.preventDefault();
  const id=+item.dataset.id,from=siblingsOf(id).findIndex(n=>n.id===id);
  moveBinder(id,from+(ev.key==="ArrowUp"?-1:1),item.closest("#sidebar,.inner")).catch(report);
});
root.addEventListener("pointerdown",ev=>{
  const grip=ev.target.closest(".binder-grip");
  if(!grip||ev.button!==0||!ev.isPrimary||inv.busy)return;
  ev.preventDefault();
  const area=grip.closest("#sidebar,.inner"),row=grip.closest(".binder-row"),id=+row.dataset.binder;
  const group=[...area.querySelectorAll(`.binder-row[data-parent="${row.dataset.parent}"]`)];
  const from=group.indexOf(row),others=group.filter(r=>r!==row);
  let to=from,mark,y=ev.clientY,frame;
  grip.setPointerCapture(ev.pointerId);
  row.classList.add("moving");
  function update(){
    const box=area.getBoundingClientRect();
    const speed=y<box.top+30?-8:y>box.bottom-30?8:0;
    if(speed)area.scrollTop+=speed;
    to=others.filter(r=>{const b=r.getBoundingClientRect();return y>b.top+b.height/2;}).length;
    mark?.classList.remove("insert-before","insert-after");
    if(to!==from){
      // A parent moves as a unit, so draw the line after its last visible child.
      mark=others[to]||others.at(-1);
      if(!others[to]){
        while(mark.nextElementSibling?.matches(".binder-row")&&
          inv.binderTree().nodes[mark.nextElementSibling.dataset.binder].ancestors.includes(+others.at(-1).dataset.binder))
          mark=mark.nextElementSibling;
      }
      mark.classList.add(others[to]?"insert-before":"insert-after");
    }
    frame=speed?requestAnimationFrame(update):0;
  }
  function track(e){
    if(e.pointerId!==ev.pointerId)return;
    y=e.clientY;
    cancelAnimationFrame(frame);
    update();
  }
  function finish(e){
    if(e.pointerId!==ev.pointerId)return;
    cancelAnimationFrame(frame);
    row.classList.remove("moving");
    mark?.classList.remove("insert-before","insert-after");
    grip.removeEventListener("pointermove",track);
    grip.removeEventListener("pointerup",finish);
    grip.removeEventListener("lostpointercapture",finish);
    if(e.type==="pointerup"&&to!==from)moveBinder(id,to,area).catch(report);
  }
  grip.addEventListener("pointermove",track);
  grip.addEventListener("pointerup",finish);
  grip.addEventListener("lostpointercapture",finish);
});

function updateSidebar(){
  const {counts,tags}=summary;
  const locationCount=id=>{
    const include=state.scope==="binder"&&+state.id===id?state.filters.subfolders:inv.binders[id]?.showSubfolders;
    return (include?summary.locations:summary.directLocations).get(id)||0;
  };
  const tagList=[...tags.keys()].sort((a,b)=>tags.get(b)-tags.get(a)||a.localeCompare(b));
  const item=(k,i,name,value,id="",color="")=>`<button class="sideitem ${k}" type="button" data-do="scope" data-scope="${k}" data-id="${id}"
    aria-pressed="${state.scope===k && state.id===String(id)}" title="${E(k==="all"?"All quantities, including wanted copies":k==="owned"?"Real cards, including assigned copies":k==="upgrades"?"Unassigned owned cards and proxies in included binders":k==="binder"&&!includesUpgrades(id)?name+" · Excluded from upgrades":name)}"><span class="si" style="color:${color}">${k==="binder"&&id>=0?binderIcon(inv.binders[id].icon,i,inv.binders[id].iconColor):I(i)}</span><span>${E(name)}</span>${k==="binder"&&id>=0&&siblingsOf(id).length>1?
      `<span class="binder-grip" title="Drag to reorder · Alt + ↑ / ↓" aria-hidden="true">${I("grip-vertical")}</span>`:""}<small>${num(value)}</small></button>`;
  const title=(name,extra="")=>`<div class="caption">${name}${extra}</div>`;
  const names=library.map(([k,i,name])=>item(k,i,name,counts[k]));
  return title("Catalogue")+names.slice(0,3).join("")+
    (["decks","deck"].includes(state.scope)?`<select class="deck-switch" data-select="deck" aria-label="Filter by assigned deck">${option("","All decks",state.id)}${deckChoices(state.id)}</select>`:"")+
    names[3]+(["sets","set"].includes(state.scope)?`<select class="deck-switch" data-select="set" aria-label="Filter by assigned set">${option("","All sets",state.id)}${assignedSets()}</select>`:"")+
    names[4]+title("Status")+names.slice(5).join("")+
    title("Binders",tiny("binder","New binder","plus"))+
    J(inv.binderTree().ordered,node=>{
      if(node.ancestors.some(id=>collapsed.has(id)))return "";
      const {id,ancestors,children,included}=node,closed=collapsed.has(id),name=inv.binders[id].name;
      const toggle=children.length?`<button type="button" class="plain tree-toggle" data-do="toggleFolder" data-id="${id}" aria-expanded="${!closed}" aria-label="${closed?"Expand":"Collapse"} ${E(name)}">${I(closed?"chevron-right":"chevron-down")}</button>`:"";
      return `<div class="binder-row" data-binder="${id}" data-parent="${node.parent}" style="--depth:${Math.min(ancestors.length,6)}" title="${E(node.path)}">
        ${item("binder",included?(ancestors.length?"folder":"book"):"circle-minus",name,locationCount(id),id,inv.binders[id].iconColor||palette[id%palette.length])}${toggle}</div>`;
    })+
    item("binder","inbox","Unsorted",locationCount(-1),-1)+
    valueFilters()+title("Tags",tiny("tags","Manage tags","pen"))+
    `<div class="tagset">${J(tagList.slice(0,state.showTags?undefined:6),pill)}</div>`+
    (tagList.length>6?btn("expand",state.showTags?"Show fewer":"View all "+tagList.length+" tags",state.showTags?"chevron-up":"chevron-down","","plain text moretags"):"");
}
// Selection belongs to catalogue entries, independent of the current result page.
// Remember the scope so a deck or set export still uses its assigned quantity.
function checkLots(entries,checked){
  const source={scope:state.scope,id:state.id};
  for(const l of entries){
    if(!checked)state.selected.delete(l.id);
    else if(!state.selected.has(l.id))state.selected.set(l.id,source);
  }
}
const selectedLots=()=>Array.from(state.selected.keys(),id=>lots.get(id));
function drawContext(){
  const n=state.selected.size;
  let total=0,wanted=0,matched=0;
  for(const l of rows){
    total+=amount(l);
    if(l.status===2)wanted+=l.qty;
    if(n&&state.selected.has(l.id))matched++;
  }
  const countLabel=wanted?(wanted===total?num(total)+" wanted":num(total-wanted)+" on hand · "+num(wanted)+" wanted"):
    num(total)+(total===1?" copy":" copies");
  const hidden=n-matched;
  const selected=selectedLots();
  const filterEntries=activeFilters();
  const filterCount=filterEntries.length;
  const chip=(k,label,val="")=>`<button class="chip" data-do="clear" data-key="${k}" data-id="${E(val)}">${E(label)} ${I("xmark")}</button>`;
  $("#filterButton b").textContent=filterCount||"";
  $("#chips").innerHTML=J(filterEntries,([k,v,label])=>chip(k,label,v))+
     (filterCount&&filterPanel.hidden?btn("resetFilters","Clear filters","","","plain text"):"");
  const name=selectedName(),binder=state.scope==="binder"&&inv.binders[state.id];
  const heading=binder&&binder.parent>=0?
    `<span class="ancestors">${E(binderName(binder.parent))} / </span><span>${E(binder.name)}</span>`:E(name);
  $("#context").innerHTML=n?`<div class="bulk">
    ${tiny("uncheck","Clear selection","xmark")}<b>${num(n)} selected</b>
    ${hidden?`<small>${num(hidden)} filtered out</small>`:""}
    ${matched<rows.length?btn("all","Select all "+num(rows.length),"","","plain text"):""}
    <span class="spacer"></span>${btn("printSelected","Print","print","","primary")}${btn("bulk","Tag","tag","tags")}${btn("bulk","Move","book","move")}${btn("bulk","Edit","pen","status")}
    ${selected.some(free)?btn("bulkSet","Assign to set","layer-group")+btn("bulkHold","Mark unavailable","circle-minus"):""}
    ${selected.some(l=>l.unavailable)?btn("bulkRestore","Make available","circle-check"):""}</div>`:
    `<div class="counter"><b title="${E(name)}">${heading}</b>${binder?`<div class="binder-tools">${tiny("newFolder","New folder","folder-plus",state.id)}${tiny("binder","Binder settings","gear",state.id)}${tiny("binderHistory","Binder price history","chart-line",state.id)}</div>`:
     state.scope==="set"?tiny("setHistory","Set price history","chart-line",state.id):
     ["all","owned"].includes(state.scope)?tiny("allHistory","Collection price history","chart-line"):""}
     <span>${num(rows.length)} ${rows.length===1?"entry":"entries"} · ${countLabel}</span></div>
     <div class="result-order">
       <label class="sort group-by" title="Group By">${I("layer-group")}<span>Group By</span>
         <select data-select="group" aria-label="Group By">${J(inv.groupOptions,([id,label])=>option(id,label,state.group))}</select>
       </label>
       <label class="sort">${I(Object.values(columnSorts).some(({asc})=>asc===state.sort)?"arrow-up-wide-short":"arrow-down-wide-short")}<select data-select="sort" aria-label="Sort results">${J(sorts,([id,label])=>option(id,label,state.sort))}</select></label>
     </div>`;
  $("#updates").textContent=n?n+" entries selected":num(rows.length)+" entries in "+selectedName();
}
function emptyView(){
  const empty=(icon,title,help,action)=>`<div class="nothing">${I(icon)}<h2>${E(title)}</h2><p>${E(help)}</p>${action}</div>`;
  if(state.q||$("#chips").textContent)
    return empty("magnifying-glass","No matching cards","Try a different search or remove a filter.",btn("resetFilters","Reset filters"));
  const all=btn("home","Browse all cards","layer-group");
  const add=btn("add","Add cards","plus","","primary");
  switch(state.scope){
    case "all":return empty("book-open","Add your first card","Search the card library, choose a printing and set its quantity and status.",add);
    case "upgrades":return empty("circle-up","No upgrades available","Unassigned owned cards and proxies appear here automatically unless their binder is excluded.",lots.size?all:add);
    case "decks":case "deck":return empty("cubes","No copies assigned","Choose an owned card or proxy and use Assign to deck to reserve a copy.",lots.size?all:add);
    case "sets":case "set":return empty("layer-group","No cards assigned to sets","Use Assign to set to reserve a copy for any regular or custom set.",lots.size?all:add);
    case "unavailable":return empty("circle-minus","No cards marked unavailable","Use Mark unavailable on a card or a selection to set copies aside without choosing a deck.",lots.size?all:add);
    case "binder":
      if(!state.filters.subfolders&&summary.locations.get(+state.id))
        return empty("folder","Cards are in subfolders","Select a subfolder or turn on Show Cards in Sub Folders in Filters.",add);
      return empty("book","This binder is empty","Add a card here or select cards in All cards and choose Move.",lots.size?all:add);
    case "proxy":return empty("clone","No proxies yet","Add a proxy to customize its artwork or print a copy.",add);
    case "wish":return empty("star","Your wish list is empty","Add cards you want to find. Mark them owned when you get them.",add);
    default:return empty("circle-check","No owned cards yet","Choose a printing to start tracking the copies you own.",add);
  }
}
const minQuantity=l=>Math.max(1,used(l));
const pendingQuantities=new Map();
function quantityControl(l,inline=false){
  // Reservation views display only their portion of the inventory.
  if(inline&&["decks","deck","sets","set","unavailable"].includes(state.scope))return `<span class="qty" title="Reserved copies">${amount(l)}</span>`;
  const qty=pendingQuantities.get(l.id)??l.qty;
  const offset=inline&&state.scope==="upgrades"?used(l):0;
  const label=inline?" for "+E(card(l).card_name):"";
  return `<div class="stepper" data-quantity="${l.id}" data-offset="${offset}">
    <button type="button" data-do="delta" data-id="-1" aria-label="Decrease quantity${label}" ${qty<=minQuantity(l)?"disabled":""}>${I("minus")}</button>
    <b aria-live="polite">${qty-offset}</b>
    <button type="button" data-do="delta" data-id="1" aria-label="Increase quantity${label}" ${qty>=9999?"disabled":""}>${I("plus")}</button>
  </div>`;
}
function showQuantity(l,qty){
  for(const control of root.querySelectorAll(`[data-quantity="${l.id}"]`)){
    control.querySelector("b").textContent=qty-Number(control.dataset.offset);
    control.firstElementChild.disabled=qty<=minQuantity(l);
    control.lastElementChild.disabled=qty>=9999;
  }
}
async function adjustQuantity(button,delta){
  const id=button.closest("[data-quantity]").dataset.quantity;
  const entry=lots.get(id);
  if(!entry||inv.busy&&!pendingQuantities.size)return;
  const qty=(pendingQuantities.get(id)??entry.qty)+delta;
  if(qty<minQuantity(entry)||qty>9999)return;
  // Apply every click immediately, coalescing taps while a save is in flight.
  const saving=pendingQuantities.size>0;
  pendingQuantities.set(id,qty);
  showQuantity(entry,qty);
  if(saving)return;
  try{
    while(pendingQuantities.size){
      const changes=Array.from(pendingQuantities,([key,count])=>[key,{...lots.get(key),qty:count}]);
      await inv.commit(changes,"Quantity updated");
      for(const [key,saved] of changes){
        if(pendingQuantities.get(key)===saved.qty)pendingQuantities.delete(key);
      }
    }
  }finally{
    for(const key of pendingQuantities.keys())showQuantity(lots.get(key),lots.get(key).qty);
    pendingQuantities.clear();
    const focus=root.activeElement;
    const restore=focus?.closest("[data-quantity]");
    const panel=focus?.closest("#popup,#inspector,#results");
    refresh({changed:true,keep:true,quantitiesOnly:true});
    if(restore&&panel&&!focus.isConnected){
      panel.querySelector(`[data-quantity="${restore.dataset.quantity}"] [data-id="${focus.dataset.id}"]`)?.focus({preventScroll:true});
    }
  }
}
// Let the browser wrap tags at their actual widths. Only crowded rows need a
// count. Measure them together, then share the last visible line with +N.
const tagLayout=new ResizeObserver(([entry])=>{
  if(!entry.contentRect.width)return;
  const cells=root.querySelectorAll(".tagcol.many");
  for(const cell of cells){
    if(cell.querySelector("small"))cell.innerHTML=J(lots.get(cell.closest(".item").dataset.key).tags,pill);
  }
  const overflow=[];
  for(const cell of cells){
    if(cell.scrollHeight<=cell.clientHeight)continue;
    const tags=[...cell.children];
    const cut=tags.findIndex(t=>t.offsetTop>=cell.clientHeight);
    if(cut>0){
      const top=tags[cut-1].offsetTop;
      overflow.push({cell,tags,cut,start:tags.findIndex(t=>t.offsetTop===top)});
    }
  }
  for(const {cell,tags,cut,start} of overflow){
    const line=document.createElement("span"),more=document.createElement("small");
    more.textContent="+"+(tags.length-cut);
    more.title=tags.slice(cut).map(t=>t.textContent).join(", ");
    line.append(...tags.slice(start,cut),more);
    cell.replaceChildren(...tags.slice(0,start),line);
  }
});
function drawResults(){
  hideHover();
  const grid=state.view==="grid", page=pageItems(),n=state.selected.size;
  const selectLabel="Select all matching entries across all pages";
  const box=`<input type="checkbox" data-select-all aria-label="${selectLabel}" title="${selectLabel}">`;
  const sortable=(key,label)=>{
    const direction=sortDirection(key);
    const arrow=direction?I(direction==="asc"?"arrow-up":"arrow-down"):"";
    const next=nextSort(key)===columnSorts[key].asc?"ascending":"descending";
    return `<button type="button" class="plain" data-do="sort" data-id="${key}" title="Sort ${label} ${next}">${label}${arrow}</button>`;
  };
  const selectionCount=n?`<span class="selection-count">${num(n)}<span> selected</span></span>`:"";
  const header=grid?`<div class="gridcheck"><label>${box} Select all</label><label>Zoom <select id="gridZoom" data-select="gridZoom">${$("#cardSizes").innerHTML}</select></label></div>`:
    `<div class="tr thead">${box}<div class="card-heading">${sortable("name","Card / Set")}${selectionCount}</div><span>${sortable("status","Status")}</span><span class="tagcol">Tags</span>${sortable("qty",state.scope==="upgrades"?"Free":"Qty")}${pricing?`<div class="price-labels">${sortable("price","Each")}${sortable("total","Total")}</div>`:""}</div>`;
  const list=J(page,(l,index)=>{
    const p=card(l),name=E(p.card_name),active=l.id===state.focus;
    const select=`<input type="checkbox" data-lot="${l.id}" aria-label="Select ${name}" ${state.selected.has(l.id)?"checked":""}>`;
    const foil=l.finish?`<span class="foil" title="${finishName(l)}" aria-label="${finishName(l)}">${I("wand-magic-sparkles")}</span>`:"";
    const qty=quantityControl(l,true);
    const folder=state.scope==="binder"&&l.binder!==+state.id?
      `<span class="folder-hint" title="${E(binderName(l.binder))}">${I("folder")} ${E(inv.binders[l.binder]?.name)}</span>`:"";
    const rarity=filterOptions.rarity[p.rarity];
    const letter=rarity?`<abbr class="rarity-letter ${E(p.rarity)}" title="${E(rarity)}">${rarity[0]}</abbr>`:"";
    const identity=`<span class="idtext"><strong>${name}</strong><span class="subline">${edition(p)}${foil}${letter}${l.quality==="NM"?"":`<span title="${qualities[l.quality]}">${l.quality}</span>`}${folder}</span></span>`;
    const attrs=`data-key="${l.id}" data-card-uuid="${E(p.uid)}" data-card-name="${name}" class="${grid?"tile":"tr item"} ${l.finish?"has-foil":""} ${active?"active":""} ${state.selected.has(l.id)?"marked":""}"`;
    const section=groupHeading(index);
    if(grid)return section+`<div ${attrs}>
      <div class="grid-art chaos-pack-view-card">
        <button class="plain tilebtn" type="button" data-do="select" data-id="${l.id}" title="${name}">${faceImage(l,true)}</button>
        ${flipControl(l)}
      </div>
      <div class="tilemeta">${l.finish?glitter:""}
        <div class="tiletitle">${select}<button type="button" class="plain" data-do="select" data-id="${l.id}" title="${name}">${identity}</button>${cardHistoryIcon(l)}</div>
        ${pricing?priceCells(l):""}<div class="tilefoot">${badge(l)}${qty}</div>
      </div></div>`;
    return section+`<div ${attrs}>${l.finish?glitter:""}${select}
      <div class="history-pick"><button type="button" class="plain pick" data-do="select" data-id="${l.id}" title="${name}">
        ${mini(p,index>12,l)}${identity}
      </button>${cardHistoryIcon(l)}</div><div>${badge(l)}</div>
      <div class="tagcol${l.tags.length>3?" many":""}">${l.tags.length?J(l.tags,pill):btn("edit","Add tag","plus",l.id,"plain addtag")}</div>
      ${qty}${pricing?priceCells(l):""}</div>`;
  });
  $("#results").innerHTML=page.length?header+(grid?`<div class="tiles">${list}</div>`:list):emptyView();
  tagLayout.disconnect();
  if(!grid && page.some(l=>l.tags.length>3))tagLayout.observe($(".thead .tagcol"));
  if(grid && page.length)sizeGrid();
  if(pricing)for(const l of page)if(l.status!==1)prices.request(l.uid,priceFinishes[l.finish],"visible",l.quality);
  $("#pager").hidden=!page.length;
  if(n&&page.length){
    const selectAll=$("[data-select-all]");
    selectAll.checked=n>=rows.length&&rows.every(l=>state.selected.has(l.id));
    selectAll.indeterminate=!selectAll.checked&&rows.some(l=>state.selected.has(l.id));
  }
  const a=state.page*state.size,max=Math.max(1,Math.ceil(rows.length/state.size));
  $("#pager").innerHTML=`<span>${num(rows.length?a+1:0)}–${num(a+page.length)} of ${num(rows.length)}</span>
     <select data-select="size" aria-label="Entries per page">${J(pageSizes,n=>option(n,n+" / page",state.size))}</select>
     <div>${tiny("page","First page","angles-left",0)}${tiny("page","Previous page","chevron-left",state.page-1)}
     <form id="pageForm"><input aria-label="Page number" type="number" value="${state.page+1}" min="1" max="${max}"> / ${max}</form>
     ${tiny("page","Next page","chevron-right",state.page+1)}${tiny("page","Last page","angles-right",max-1)}</div>`;
  for(const el of root.querySelectorAll("[data-do=page]"))el.disabled=el.dataset.id<0 || +el.dataset.id>=max || +el.dataset.id===state.page;
}
function refresh({start=false,changed=false,keep=false,quantitiesOnly=false}={}){
  if(changed)summary=inv.summary();
  if(!filterPanel.hidden&&!editingFilter)renderFilterFields();
  if(start){state.page=0;lastCheck=null;$("#scroll").scrollTop=0;}
  // Keep the row controls mounted during repeated clicks unless counts can
  // change membership or sort order. Avoid sorting the entire catalogue per tap.
  const stable=quantitiesOnly&&!sortDirection("total")&&!sortDirection("qty")&&!state.filters.duplicates&&state.scope!=="upgrades";
  candidates=stable?candidates.map(l=>lots.get(l.id)):inv.results(priceSort()?{...state,sort:"recent"}:state);
  rows=orderedRows();
  if(changed)for(const id of state.selected.keys())if(!lots.has(id))state.selected.delete(id);
  state.page=Math.max(0,Math.min(state.page,Math.ceil(rows.length/state.size)-1));
  if(!keep||!pageItems().some(l=>l.id===state.focus))state.focus=pageItems()[0]?.id;
  $("#sidebar").innerHTML=updateSidebar();
  $("#undo").hidden=!inv.undo;
  drawContext();
  if(!stable)drawResults();
  drawInspector();
  updatePrices();
  requestPrices();
}
function detail(l){
  if(!l)return lots.size?`<div class="nothing">${I("layer-group")}Select a card to inspect it.</div>`:
    `<div class="first-use"><h2>Using your catalogue</h2>
      <section>${I("book")}<div><b>Organize copies</b><p>Open a binder and choose New folder to organize cards inside it. Use Binder settings to include cards from subfolders by default.</p></div></section>
      <section>${I("layer-group")}<div><b>Reserve copies</b><p>Mark cards unavailable or assign them to a deck or set. Saved lists stay unchanged.</p></div></section>
      <section>${I("image")}<div><b>Card artwork</b><p>Owned and Wish list cards show the original printing. For a proxy, use Alternate Image Settings to choose different artwork.</p></div></section>
      <section>${I("print")}<div><b>Print a selection</b><p>Check cards across pages and filters, then choose Print. For multiple copies, turn on Use catalogue quantities in Settings.</p></div></section>
    </div>`;
  const p=card(l),a=used(l);
  const entryAttrs=`data-entry="${l.id}" data-card-uuid="${E(p.uid)}" data-card-name="${E(p.card_name)}"`;
  return `<div class="hero" ${entryAttrs}>
    <div class="detail-art"><button data-do="zoom" data-id="${E(l.uid)}" class="plain zoomBtn" title="Enlarge card" aria-label="Enlarge ${E(p.card_name)}">
       ${faceImage(l)}<span class="expand-mark">${I("expand")}</span></button>${flipControl(l)}</div>
  </div>
  <div class="info" ${entryAttrs}>
    <h2>${E(p.card_name)}</h2>
    <div class="setname">${iconSet(p)} <span>${E(p.set)} · #${E(p.no)}</span>${l.binder>=0&&l.status!==1&&p.code?tiny("editionHistory","Set price history · "+p.code+" in "+binderName(l.binder),"chart-line",l.id):""}${l.finish?`<b class="foil">${I("wand-magic-sparkles")} ${finishName(l)}</b>`:""}</div>
    ${pricing&&l.status!==1?`<section class="market-detail${l.status===2?" wish-price":""}" aria-label="Card prices in USD">${comparison(l)}</section>`:""}
    <div class="statusrow">${badge(l)}
      ${quantityControl(l)}
    </div>
    <label class="card-quality">Card quality<select data-select="quality" data-id="${l.id}">${qualityChoices(l.quality)}</select></label>
    <div class="location">${I("book")} <span>${E(binderName(l.binder))}</span> ${tiny("edit","Edit binder and finish","pen",l.id)}</div>
    <div class="tagset">${J(l.tags,pill)}${btn("edit","Tag","plus",l.id,"plain addtag")}</div>
    ${l.status!==2?`<div class="availability">
      <span>${includesUpgrades(l.binder)?num(available(l))+" available for upgrades":"Binder excluded from upgrades"}</span>
      <small>${a} reserved</small>
    </div>
    ${J(Object.entries(l.assign),([k,n])=>`<div class="assignment">${I("layer-group")} <span>${E(decks[k])}</span> <b>×${n}</b>${tiny("release","Return a copy from "+decks[k],"arrow-rotate-left",k)}</div>`)}
    ${J(Object.entries(l.setAssign||{}),([code,n])=>`<div class="assignment">${I("cubes")} <span title="${E(setLabel(code))}">${E(setLabel(code))}</span> <b>×${n}</b>${tiny("returnSet","Return a copy from "+setLabel(code),"arrow-rotate-left",code)}${n>1?tiny("returnSetAll","Return all copies from "+setLabel(code),"angles-left",code):""}</div>`)}
    ${l.unavailable?`<div class="assignment">${I("circle-minus")} <span>Not available</span> <b>×${l.unavailable}</b>${tiny("restoreOne","Make one copy available","arrow-rotate-left")}${l.unavailable>1?tiny("restore","Make all held copies available","angles-left"):""}</div>`:""}
    ${free(l)?`<div class="reservation-tools">
      ${btn("assignSet","Assign to set","layer-group")}
      ${free(l)>1?`<div class="hold-options"><span>Mark unavailable</span>${btn("holdOne","1 copy")}${btn("hold","All "+num(free(l)))}</div>`:btn("hold","Mark unavailable","circle-minus")}
    </div>`:""}`:""}
    <div class="cardtools" role="group" aria-label="Printing and artwork">
      ${btn("reprint","Change Printing","clone")}
      ${l.status===1?btn("alternate","Alternate Image Settings","image"):""}
      ${btn("upscale","Upscale","up-right-and-down-left-from-center")}
      ${btn("printCard","Print","print")}
    </div>
    <details class="rules"><summary>Card details &amp; rules</summary><strong>${E(p.type_line)}</strong> ${E(p.cost)}
      <p>${E(inv.rules[p.oracle]||"No rules text.")}</p>
    </details>
  </div>
  <div class="actions detailactions">${btn("edit","Edit","pen",l.id)}
   ${l.status===2?btn("acquire","Mark owned","check",l.id,"primary"):`<button class="primary" data-do="assign" ${free(l)?"":"disabled"}>${I("layer-group")} ${free(l)?"Assign to deck":"All assigned"}</button>`}</div>`;
}
function drawInspector(){
  $("#inspector").innerHTML=detail(lot());
  if(modal.open && modal.dataset.mode==="inspect"){
    if(!lot()||modal.dataset.inspected!==lot().id)modal.close();else modal.querySelector(".inner").innerHTML=detail(lot());
  }
}
function select(id,inspect=true){
  if(!lots.has(id))return;
  state.focus=id;$("#inspector").scrollTop=0;
  for(const row of root.querySelectorAll("[data-key]"))row.classList.toggle("active",row.dataset.key===id);
  drawInspector();
  if(detailFloat.matches&&inspect){modal.dataset.inspected=id;dialog("inspect","Card details",detail(lot()));}
}
function hideHover(){clearTimeout(hoverTimer);hover.hidden=true;}
function dialog(mode,title,body,save){
  hideHover();
  modal.dataset.mode=mode;
  modal.innerHTML=`<div class="modalhead"><h2 id="modalTitle">${E(title)}</h2>${tiny("close","Close","xmark")}</div>
    <form id="form"><div class="inner">${body}</div><div id="error" role="alert"></div>${save?`<div class="modalfoot">${btn("close","Cancel")}<button class="primary" type="submit">${E(save)}</button></div>`:""}</form>`;
  if(!modal.open)modal.showModal();
  modal.scrollTop=0;
}
const pageSizeKey="deckadence.catalogue.pageSize";
const groupKey="deckadence.catalogue.group";
const sortKey="deckadence.catalogue.sort",locationKey="deckadence.catalogue.location";
function restoreBrowsing(){
  // Resolve saved folders only after the inventory and available sorts are known.
  try{
    const size=Number(localStorage.getItem(pageSizeKey));
    if(pageSizes.includes(size))state.size=size;
    const sort=localStorage.getItem(sortKey);
    if(sorts.some(([key])=>key===sort))state.sort=sort;
    const group=localStorage.getItem(groupKey);
    if(inv.groupOptions.some(([key])=>key===group))state.group=group;
    const {scope,id}=JSON.parse(localStorage.getItem(locationKey))||{};
    if(library.some(([key])=>key===scope)){
      state.scope=scope;
    }else if(typeof id==="string"){
      const valid=scope==="binder"&&(id==="-1"||inv.binderTree().ordered.some(node=>String(node.id)===id))
        ||scope==="deck"&&Object.hasOwn(decks,id)
        ||scope==="set"&&(Object.hasOwn(inv.destinations,id)||[...lots.values()].some(l=>Object.hasOwn(l.setAssign||{},id)));
      if(valid)Object.assign(state,{scope,id});
    }
  }catch{/* Missing or inaccessible browser preferences leave the defaults in place. */}
}
function setLocation(scope,id=""){
  Object.assign(state,{scope,id});
  try{localStorage.setItem(locationKey,JSON.stringify({scope,id}));}catch{}
}
function setSort(sort){
  state.sort=sort;
  try{localStorage.setItem(sortKey,sort);}catch{}
  refresh({start:true});
}
function navigate(scope,id=""){
  if(modal.open)modal.close();
  if(scope==="binder")for(const ancestor of inv.binderTree().nodes[id]?.ancestors||[])collapsed.delete(ancestor);
  setLocation(scope,id);
  Object.assign(state,{q:"",filters:defaultFilters()});
  q.value="";
  refresh({start:true});
}
function toggleTag(t){
  if(modal.open)modal.close();
  const tags=state.filters.tags;
  if(state.filters.excluded)state.filters.excluded=state.filters.excluded.filter(x=>x!==t);
  state.filters.tags=tags.includes(t)?tags.filter(x=>x!==t):[...tags,t];
  refresh({start:true});
}
async function apply(changes,label,binders,{keepSelection=false}={}){
  const refreshArt=state.filters.alternate&&changes.some(([id,next])=>next?.status===1&&lots.get(id)?.status!==1);
  await inv.commit(changes,label,binders);
  if(refreshArt)await loadArtwork();

  if(modal.open && modal.dataset.mode!=="inspect")modal.close();
  if(!keepSelection)state.selected.clear();
  lastCheck=null;
  refresh({changed:true,keep:true});
  notify(label);
}
async function change(l,props,label){
  await apply([[l.id,{...l,...props}]],label);
}
function go(page){
  state.page=page;
  $("#scroll").scrollTop=0;
  state.focus=pageItems()[0]?.id;
  drawResults();drawInspector();
}
const field=(label,name,opts,cls="")=>`<label class="field ${cls}">${label}<select name="${name}">${opts}</select></label>`;
const textField=(label,name,value="",placeholder="",required=false)=>`<label class="field">${label}<input name="${name}" maxlength="40" ${required?"required":""} value="${E(value)}" placeholder="${E(placeholder)}"></label>`;
const numberField=(qty,min=1,max=9999)=>`<label class="field">Quantity<input name="qty" type="number" required min="${min}" max="${max}" value="${qty}"></label>`;
const tagsField=(tags=[],label="Tags")=>`<label class="field">${label}<input name="tags" autocomplete="off" placeholder="Separate tags with commas" maxlength="400" value="${E(tags.join(", "))}"></label>
  <div class="suggestions">${J([...summary.tags.keys()].slice(0,18),t=>btn("suggest",t,"",t,"plain suggestion"))}</div>`;
const readTags=x=>slug(x.split(",")).map(t=>[...summary.tags.keys()].find(s=>fold(s)===fold(t))||t);
// Current Set filter layout. Keep the catalogue search and results accessible throughout.
const filterPanel=$("#catalogueFilters"),filterFields=$("#catalogueFilterFields");
const subfolderLabel="Show Cards in Sub Folders";
const defaultSubfolders=()=>state.scope==="binder"&&!!inv.binders[state.id]?.showSubfolders;
const defaultFilters=()=>({tags:[],subfolders:defaultSubfolders()});
const filterOptions={
  treatment:inv.treatmentOptions,
  rarity:{common:"Common",uncommon:"Uncommon",rare:"Rare",mythic:"Mythic",special:"Special",bonus:"Bonus"},
  color:{W:"White",U:"Blue",B:"Black",R:"Red",G:"Green",colorless:"Colorless",land:"Land",
    multi_selected:"Multi (Selected Colors Only)",multi_has_selected:"Multi (Has Selected)",multi_any:"Multi (Any)"},
  operator:{"=":"=","<=":"≤",">=":"≥","<":"<",">":">"},
  duplicates:{yes:"Duplicates Only"},
  alternate:{yes:"Yes",no:"No",yes_remove_bleed:"Yes - Remove Bleed",yes_no_bleed:"Yes - No Bleed"},
  digital:{exclude:"Exclude MTGO/Arena",only:"Digital Only"}
};
function activeFilters(){
  const f=state.filters,out=[];
  for(const [key,value] of Object.entries(f)){
    if(key==="subfolders"){
      if(value!==defaultSubfolders())out.push([key,value,value?subfolderLabel:"Hide Cards in Sub Folders"]);
      continue;
    }
    if(!value||key==="operator")continue;
    if(Array.isArray(value)){
      for(const v of value)out.push([key,v,key==="excluded"?"Exclude "+v:filterOptions[key]?.[v]||v]);
    }else{
      let label=filterOptions[key]?.[value]||value;
      if(key==="minimum")label="$"+value+" and up";
      if(key==="subtype")label="Subtype · "+value;
      if(key==="alternate")label="Alternate image · "+label;
      if(key==="mana")label="Mana "+(filterOptions.operator[f.operator]||"=")+" "+value;
      out.push([key,value,label]);
    }
  }
  return out;
}
function setFilterPanel(show){
  if(!show)filterFields.querySelector(":popover-open")?.hidePopover();
  filterPanel.hidden=!show;
  $("#filterButton").setAttribute("aria-expanded",String(show));
  if(show)renderFilterFields();
}
function renderFilterFields(){
  const f=state.filters;
  const choose=(key,label,values=filterOptions[key],empty="Any")=>
    field(label,key,option("",empty,f[key])+J(Object.entries(values),([keyValue,text])=>option(keyValue,text,f[key])));
  const pick=(key,label,values)=>choose(key,label,Object.fromEntries(values.map(v=>[v,v])));
  const multiple=(key,label)=>`<div class="field filter-${key}">
    ${key==="tags"?"":`<span>${label}</span>`}
    <button type="button" class="custom-draft-multi-select-button" data-menu="${key}" popovertarget="filterMenu-${key}"
      aria-label="${label}" aria-expanded="false">${key==="tags"?"<strong>Tags</strong>":""}<span></span>${I("caret-down")}</button>
    <div id="filterMenu-${key}" class="filter-options" popover="auto" role="group" aria-label="${label}"></div></div>`;
  filterFields.innerHTML=multiple("tags","Tags")+multiple("rarity","Rarity")+multiple("color","Color Identity")+
    choose("operator","Mana Value Rule")+
    `<label class="field">Mana Value<input type="number" name="mana" min="0" step="any" placeholder="Any" value="${E(f.mana||"")}"></label>`+
    '<div class="type-filters">'+
      pick("type","Spell Type",["Creature","Artifact","Enchantment","Instant","Sorcery","Planeswalker","Battle","Land"])+
      `<label class="field">Subtype<input name="subtype" type="text" value="${E(f.subtype||"")}" placeholder="e.g. Dragon" autocomplete="off"></label></div>`+
    choose("duplicates","Duplicates")+choose("alternate","Alternate Image")+
    `<label class="field">Set Code<input type="text" name="set" list="setOptions" autocomplete="off" value="${E(f.set||"")}" placeholder="e.g. FIN, TDM"></label>
    <datalist id="setOptions">${J(Object.keys(inv.sets).sort(),k=>option(k,inv.sets[k][0]))}</datalist>`+
    choose("digital","Digital Cards",filterOptions.digital,"Include Digital")+
    pick("finish","Finish",finishes)+multiple("treatment","Treatment")+
    (["owned","wish","proxy"].includes(state.scope)?"":pick("status","Status",statuses))+
    (state.scope==="binder"&&+state.id>=0?check("subfolders",subfolderLabel,f.subfolders):"");
  for(const button of filterFields.querySelectorAll("[data-menu]")){
    const key=button.dataset.menu,menu=button.popoverTargetElement;
    button.querySelector("span").textContent=menuSummary(key);
    menu.addEventListener("beforetoggle",event=>{
      const opening=event.newState==="open";
      button.setAttribute("aria-expanded",String(opening));
      if(!opening)return;
      const rect=button.getBoundingClientRect(),width=Math.min(innerWidth-24,key==="tags"?340:Math.max(rect.width,255));
      const above=innerHeight-rect.bottom<275&&rect.top>innerHeight-rect.bottom;
      Object.assign(menu.style,{width:width+"px",left:Math.min(rect.left,innerWidth-12-width)+"px",
        top:above?"auto":rect.bottom+5+"px",bottom:above?innerHeight-rect.top+5+"px":"auto",
        maxHeight:Math.min(340,(above?rect.top:innerHeight-rect.bottom)-15)+"px"});
      menu.innerHTML=menuOptions(key);
    });
  }
}
function menuSummary(key){
  const f=state.filters,values=f[key]||[];
  const count=values.length+(key==="tags"?f.excluded?.length||0:0);
  return !count?"Any":count===1&&key!=="tags"?filterOptions[key][values[0]]:count+" selected";
}
function menuOptions(key){
  const f=state.filters;
  if(key!=="tags")return J(Object.entries(filterOptions[key]),([v,label])=>
    `<label class="tick"><input type="checkbox" name="${key}" value="${v}" ${f[key]?.includes(v)?"checked":""}>${label}</label>`);
  const tags=[...summary.tags.keys()].sort((a,b)=>a.localeCompare(b));
  if(!tags.length)return "<p>Add tags to your cards to filter by tag.</p>";
  return `<p>Match any included tag. Hide cards with any excluded tag.</p>`+J(tags,t=>{
    const value=f.tags.includes(t)?"include":f.excluded?.includes(t)?"exclude":"";
    return `<label class="tag-rule"><span>${E(t)}</span><select aria-label="${E(t)} tag filter" data-tag="${E(t)}">
      ${option("","Any",value)+option("include","Include",value)+option("exclude","Exclude",value)}</select></label>`;
  })+btn("clearTags","Clear tag filters","","","plain text");
}
let editingFilter=false;
function filterChanged(el){
  const key=el.name,f=state.filters,tag=el.dataset.tag;
  if(tag!==undefined){
    for(const k of ["tags","excluded"])f[k]=(f[k]||[]).filter(v=>v!==tag);
    if(el.value)f[el.value==="include"?"tags":"excluded"].push(tag);
  }else if(key==="subfolders"){
    f.subfolders=el.checked;
  }else if(el.type==="checkbox"){
    f[key]=[...filterFields.querySelectorAll(`input[name="${key}"]:checked`)].map(c=>c.value);
  }else{
    f[key]=key==="subtype"?el.value.trim():el.value;
    if(key==="mana"&&!f.operator&&el.value)filterFields.querySelector("[name=operator]").value=f.operator="=";
    if(key==="operator"&&!el.value)filterFields.querySelector("[name=mana]").value=f.mana="";
  }
  const button=el.closest(".filter-options")?.previousElementSibling;
  if(button)button.querySelector("span").textContent=menuSummary(button.dataset.menu);
  if(key==="alternate"&&el.value){updateArtwork();return;}
  editingFilter=true;
  try{refresh({start:true});}finally{editingFilter=false;}
}
async function loadArtwork(){
  try{await inv.loadArtwork();}
  catch(err){delete state.filters.alternate;notify("Could not read alternate images. Try the filter again.");}
}
async function updateArtwork(){
  await loadArtwork();
  refresh({start:true});
}
filterFields.addEventListener("change",ev=>{
  if(ev.target.matches("select,input[type=checkbox]"))filterChanged(ev.target);
});
filterFields.addEventListener("input",ev=>{
  if(ev.target.matches("input[name=mana],input[name=set],input[name=subtype]"))filterChanged(ev.target);
});
filterFields.addEventListener("scroll",()=>filterFields.querySelector(":popover-open")?.hidePopover());
$("#scroll").addEventListener("wheel",ev=>{
  if(ev.deltaY>0&&!filterPanel.hidden)setFilterPanel(false);
},{passive:true});
const addFields=document.createElement("div");
addFields.id="catalogueAddFields";
addFields.hidden=true;
document.querySelector("#customDraftCardSearchOverlay .card-search-controls").append(addFields);
const addField=name=>addFields.querySelector(`[name="${name}"]`);
const scopeStatus=()=>state.scope==="wish"?2:state.scope==="proxy"?1:0;
const destination=()=>inv.defaultsFor(state.scope==="binder"?+state.id:-1,state.filters.tags,scopeStatus());
addFields.addEventListener("change",e=>{
  if(["status","finish"].includes(e.target.name))e.target.dataset.chosen="1";
  if(e.target.name==="binder"){
    const d=inv.switchDefaults(+addFields.dataset.binder,+e.target.value,
      readTags(addField("tags").value),state.filters.tags,state.scope==="proxy"?1:0);
    addFields.dataset.binder=d.binder;
    if(!addField("status").dataset.chosen && state.scope!=="wish")addField("status").value=d.status;
    if(!addField("finish").dataset.chosen)addField("finish").value=d.finish;
    addField("tags").value=d.tags.join(", ");
  }
});
function add(){
  modal.close();hideHover();
  const {status,binder,tags,finish}=destination();
  addFields.dataset.binder=binder;
  const selectField=(label,name,options)=>`<label>${label}<select class="custom-draft-filter-input" name="${name}">${options}</select></label>`;
  addFields.innerHTML=`${selectField("Status","status",choices(statuses,status))}
    <label>Quantity<input class="custom-draft-filter-input" type="number" min="1" max="9999" required name="qty" value="1"></label>
    ${selectField("Finish","finish",choices(finishes,finish))}
    ${selectField("Card quality","quality",qualityChoices())}
    ${selectField("Binder","binder",binderOptions(binder))}
    <label>Tags<input class="custom-draft-filter-input" type="text" name="tags" placeholder="Separate with commas" value="${E(tags.join(", "))}"></label>`;
  addFields.hidden=false;
  printing.openAddCards();
}
function pendingScans(n){
  $("#pendingScans").hidden=!n;
  $("#pendingScans").textContent=n?"("+n+")":"";
}
function scan(phone=false){
  hideHover();
  if(!["localhost","127.0.0.1","[::1]"].includes(location.hostname)){
    location.assign(document.getElementById("catalogueScanner").dataset.url+"/phone");
    return;
  }
  window.catalogueScanner.open({phone,
    ...destination(),filterTags:state.filters.tags,
    count:pendingScans,
    save:(entries,receipt)=>addEntries(entries,false,receipt)
  });
}
async function addPrintings(cards){
  const qty=addField("qty").valueAsNumber,status=+addField("status").value;
  if(!addField("qty").checkValidity())throw Error("Enter a whole quantity from 1 to 9,999.");
  const binder=+addField("binder").value;
  const tags=readTags(addField("tags").value),finish=+addField("finish").value,quality=addField("quality").value;
  const entries=cards.map(card=>{
    const id=inv.newId();
    return [id,{id,uid:card.card_uuid,qty:card.quantity??qty,status,binder,tags,quality,
      finish:card.is_foil?(finish||1):finish,assign:{}}];
  });
  return (await addEntries(entries)).count;
}
function addFromHelper(uid,finish,status){
  const id=inv.newId();
  const entry={...destination(),id,uid,qty:1,status,finish,quality:"NM",assign:{}};
  return addEntries([[id,entry]],true);
}
async function addEntries(entries,keepScope=false,receipt){
  const count=entries.reduce((n,[,entry])=>n+entry.qty,0);
  const targets=await inv.commit(entries,`Added ${num(count)} ${count===1?"card":"cards"}`,inv.binders,true,receipt);
  if(keepScope||state.scope==="binder"){
    // Keep the active binder, page, sort and filters in place for the next addition.
    refresh({changed:true,keep:true});
  }else{
    summary=inv.summary();
    navigate("all");
  }
  return {count,targets};
}

function edit(l,p,split=false){
  const {status,binder}=l;
  const assigned=split?0:used(l);
  dialog(split?"split":"edit",split?"Split copies":"Edit entry",`<div class="editcard">${mini(p,false,l)}<div><b>${E(p.card_name)}</b><small>${E(p.set)} · ${E(p.code)} #${E(p.no)}</small></div></div>
    ${split?`<p>Move up to ${Math.min(free(l),l.qty-1)} copies into a separate entry. Reservations stay with the original.</p>`:""}
    <div class="formgrid">
      ${field("Status","status",choices(statuses,status))}
      ${split?numberField(1,1,Math.min(free(l),l.qty-1)):numberField(l.qty,Math.max(1,assigned))}
      ${field("Finish","finish",choices(finishes,l.finish))}
      ${field("Card quality","quality",qualityChoices(l.quality))}
      ${field("Binder","binder",binderOptions(binder))}
    </div>
    ${assigned?`<p>${assigned} reserved. Return those copies before changing status or removing this entry.</p>`:""}
    ${tagsField(l.tags)}
    <p class="wishNote">Wish list entries stay separate from owned copies and deck assignments.</p>
    <div class="edit-options">${!split&&l.qty>1&&free(l)?btn("split","Split copies","code-branch",l.id,"plain text"):""}
    ${!split&&!assigned?btn("delete","Remove entry","trash-can",l.id,"plain danger"):""}</div>`,split?"Split copies":"Save changes");
  modal.dataset.lot=l.id;
  if(assigned)$("#form [name=status]").disabled=true;
  if(split)$("#form [name=status] option[value='2']").remove();
  syncForm();
}
function syncForm(){
  const mode=modal.dataset.mode;
  if(!["edit","bulk"].includes(mode))return;
  const wish=$("#form [name=status]")?.value==="2";
  if($(".wishNote"))$(".wishNote").hidden=!wish;
}
function assign(l){
  if(!Object.keys(decks).length)throw Error("Create a deck in Deck Builder first.");
  dialog("assign","Assign to deck",`<div class="editcard">${mini(card(l),true,l)}<div><b>${E(card(l).card_name)}</b><small>${free(l)} of ${l.qty} unassigned</small></div></div>
    ${field("Deck","deck",deckChoices(""))}
    ${numberField(1,1,free(l))}
    <p>Assigned copies are reserved for this deck. The saved deck list stays unchanged.</p>`,"Assign copies");
}
function assignSet(entries,bulk=false){
  const eligible=entries.filter(l=>free(l)>0);
  if(!eligible.length)throw Error("No free copies to assign.");
  const initial=card(eligible[0]).code;
  const codes=Object.keys(inv.destinations);
  const heading=bulk?`<p>${num(eligible.length)} of ${num(entries.length)} selected entries have free copies.</p>`:
    `<div class="editcard">${mini(card(entries[0]),true,entries[0])}<div><b>${E(card(entries[0]).card_name)}</b><small>${free(entries[0])} of ${entries[0].qty} available</small></div></div>`;
  dialog("assignSet","Assign to set",heading+
    textField("Find a set","findSet","","Name or set code")+
    field("Set","destination",destinationOptions(codes,initial))+
    (bulk?field("Quantity per entry","qty",option("1","One copy","1")+option("all","All free copies","")):numberField(1,1,free(entries[0])))+
    "<p>Reserves these copies in the catalogue. The set’s card list stays unchanged.</p>","Assign copies");
  modal.dataset.bulk=bulk?"1":"0";
  const target=$("#form [name=destination]"),search=$("#form [name=findSet]");
  search.oninput=()=>{
    const match=codes.find(code=>fold(code)===fold(search.value));
    target.innerHTML=destinationOptions(codes,match||target.value,search.value)||option("","No matching sets","");
  };
  search.focus();
}
async function setAvailability(entries,restore,one=false){
  const changes=[];
  let count=0;
  for(const l of entries){
    const n=restore?l.unavailable:free(l);
    if(!n)continue;
    const qty=one?1:n;
    changes.push([l.id,{...l,unavailable:(l.unavailable||0)+(restore?-qty:qty)}]);
    count+=qty;
  }
  if(changes.length)await apply(changes,num(count)+(count===1?" copy":" copies")+(restore?" made available":" marked unavailable"));
}
async function moveToBinder(single=null){
  const ids=single?[single.id]:[...state.selected.keys()];
  if(!ids.length)return;
  let description;
  if(ids.length===1){
    const entry=lots.get(ids[0]);
    description=card(entry).card_name+" · "+binderName(entry.binder);
  }else{
    const pages=new Set();
    let matched=0;
    rows.forEach((l,index)=>{
      if(state.selected.has(l.id)){matched++;pages.add(Math.floor(index/state.size));}
    });
    description=num(ids.length)+" entries selected";
    if(pages.size>1)description+=" across "+num(pages.size)+" pages";
    if(matched<ids.length)description+=" · "+num(ids.length-matched)+" filtered out";
  }
  const {openMove}=await import("./catalogue_move.js?v=1");
  openMove({dialog,modal,inv,binderIcon,description,count:ids.length,async onMove(binder){
    const changes=[];
    for(const id of ids){
      const entry=lots.get(id);
      if(entry.binder!==binder)changes.push([id,{...entry,binder}]);
    }
    if(!changes.length)throw Error(ids.length===1?"This entry is already here.":"All selected entries are already here.");
    await apply(changes,"Moved to "+binderName(binder),undefined,{keepSelection:!!single});
  }});
}
function bulk(op){
  const n=state.selected.size;
  let content=`<p>${n===1?"1 selected entry":num(n)+" selected entries across pages and filters"}</p>`;
  if(op==="tags")content+=field("Action","action",choices(["Add tags","Remove tags"],0))+tagsField();
  if(op==="status")content+=field("Status","status",option("","Keep current","")+choices(statuses,-1))+
    "<p>Assigned entries keep their status. Wish list cards are excluded from upgrades.</p>";
  dialog("bulk",{tags:"Edit tags",status:"Edit status"}[op],content,"Apply changes");
  modal.dataset.op=op;
}
async function bulkSave(f){
  const op=modal.dataset.op;
  const tags=readTags(f.tags||"");
  if(op==="tags"&&!tags.length)throw Error("Enter a tag first.");
  const changes=[];
  for(const id of state.selected.keys()){
    const l=lots.get(id),next={...l};
    if(op==="tags")next.tags=f.action==="0"?slug([...l.tags,...tags]):l.tags.filter(t=>!tags.includes(t));
    if(op==="status"){
      if(f.status!==""&&!used(l))next.status=+f.status;
    }
    if(l.status!==next.status ||
       l.tags.length!==next.tags.length || l.tags.some((tag,i)=>tag!==next.tags[i]))changes.push([id,next]);
  }
  if(!changes.length)throw Error("No eligible entries would change.");
  await apply(changes,`Updated ${num(changes.length)} of ${num(state.selected.size)} selected entries`);
}
async function submit(f){
  const mode=modal.dataset.mode;
  const l=lot();
  if(mode==="split"||mode==="edit"){
    const old=lots.get(modal.dataset.lot);
    const status=+(f.status??old.status);
    const item={...old,qty:+f.qty,status,finish:+f.finish,quality:f.quality,tags:readTags(f.tags),binder:+f.binder};
    if(mode==="split"){
      if(item.qty>free(old) || item.qty>=old.qty)throw Error("Choose a smaller quantity to split.");
      const part={...item,id:inv.newId(),splitFrom:old.id,assign:{},setAssign:{},unavailable:0,order:Date.now()};
      // A split moves physical copies. Wish list conversions are separate edits.
      if(status===2)throw Error("Use the Wish list view to add wanted cards.");
      await apply([[old.id,{...old,qty:old.qty-item.qty}],[part.id,part]],"Copies split into a separate entry");
      if(state.scope!=="binder")navigate("all");
      return;
    }
    if(used(old)&&status!==old.status)throw Error("Return assigned copies before switching status.");
    // Keep distinct entries separate even when tags match. Each can have different artwork.
    await apply([[item.id,item]],"Entry updated");
  }else if(mode==="assignSet"){
    if(!inv.destinations[f.destination])throw Error("Choose a set.");
    const entries=modal.dataset.bulk==="1"?selectedLots():[l];
    let count=0;
    const changes=[];
    for(const entry of entries){
      if(!free(entry))continue;
      const qty=f.qty==="all"?free(entry):+f.qty;
      const setAssign={...entry.setAssign,[f.destination]:(entry.setAssign?.[f.destination]||0)+qty};
      changes.push([entry.id,{...entry,setAssign}]);
      count+=qty;
    }
    if(!changes.length)throw Error("No free copies to assign.");
    await apply(changes,`Assigned ${num(count)} to ${setLabel(f.destination)}`);
  }else if(mode==="assign"){
    const qty=+f.qty;
    await change(l,{assign:{...l.assign,[f.deck]:(l.assign[f.deck]||0)+qty}},`Assigned ${qty} to ${decks[f.deck]}`);
  }else if(mode==="bulk")await bulkSave(f);
  else if(mode==="binder"){
    const list=[...inv.binders],i=modal.dataset.binder||String(list.length),name=f.name.trim();
    const parent=Number(f.parent);
    if(!fold(name)||list.some((b,k)=>k!==+i&&(b.parent??-1)===parent&&fold(b.name)===fold(name))||
       (parent===-1&&fold(name)==="unsorted"))throw Error("Choose a unique name in this folder.");
    const icon=$(".icon-chooser").dataset.icon;
    const input=$("#iconColor"),old=list[+i];
    list[+i]={name,parent,...(icon?{icon}:{}),includeInUpgrades:!!f.includeInUpgrades,
      showSubfolders:!!f.showSubfolders,priceHistory:!!f.priceHistory,historyInterval:f.historyInterval||"Week",
      ...(input.dataset.custom==="1"?{iconColor:input.value}:{}),
      ...(old?.parent===parent&&old.order!=null?{order:old.order}:{}),
      defaultStatus:+f.defaultStatus,defaultFinish:+f.defaultFinish,defaultTags:readTags(f.tags)};
    await apply([],modal.dataset.binder?"Binder settings saved":parent===-1?"Binder created":"Folder created",list);
    navigate("binder",i);

  }else if(mode==="remove"){
    await apply([[modal.dataset.lot,null]],"Entry removed");
  }else if(mode==="tags"){
    const name=f.name.trim(),before=f.old;
    if(!before||!fold(name)||name.includes(",")||name===before)throw Error("Enter a different tag name.");
    const next=[...summary.tags.keys()].find(t=>t!==before&&fold(t)===fold(name))||name;
    const changes=[...lots.values()].filter(l=>l.tags.includes(before)).map(l=>[l.id,{...l,tags:slug(l.tags.map(t=>t===before?next:t))}]);
    const binders=inv.binders.map(b=>({...b,defaultTags:slug((b.defaultTags||[]).map(t=>fold(t)===fold(before)?next:t))}));
    await apply(changes,"Renamed tag on "+num(changes.length)+" entries",binders);
    state.filters.tags=slug(state.filters.tags.map(t=>t===before?next:t));
    if(state.filters.excluded)state.filters.excluded=slug(state.filters.excluded.map(t=>t===before?next:t)).filter(t=>!state.filters.tags.includes(t));
    refresh({start:true});
  }
}
async function exportCards(){
  const {openExport}=await import("./catalogue_export.js?v=selection-1");
  openExport({dialog,modal,inv,rows,selected:state.selected,viewName:selectedName(),amount,finishName});
}
$('[data-do="export"]').title="Export cards";
async function run(cmd,id,button){
  if(cmd==="delta")return adjustQuantity(button,Number(id));
  const l=lot();
  if(inv.busy)return;
  switch(cmd){
    case "sound":window.catalogueScanner?.previewSound?.(+id);break;
    case "compare":
      select(id);
      (modal.open?modal:$("#inspector")).querySelector(".market-detail")?.scrollIntoView({block:"nearest"});
      break;
    case "minimum":
      if(modal.open)modal.close();
      if(state.filters.minimum===+id)delete state.filters.minimum;
      else state.filters.minimum=+id;
      refresh({start:true});break;
    case "reprint":case "alternate":case "upscale":return cardAction(cmd,l);
    case "printSelected":return printEntries([...state.selected.keys()]);
    case "printCard":return printEntries([l.id]);

    case "undo":{
      const wasDefault=defaultSubfolders();
      await inv.revert();summary=inv.summary();
      if(state.filters.alternate)await loadArtwork();
      if(state.scope==="binder"&&+state.id>=inv.binders.length)setLocation("all");
      if(wasDefault!==defaultSubfolders()||state.scope!=="binder")state.filters.subfolders=defaultSubfolders();
      state.filters.tags=state.filters.tags.filter(t=>summary.tags.has(t));
      state.selected.clear();refresh({keep:true});notify("Last change undone");break;
    }
    case "home":navigate("all");break;
    case "scope":navigate(button.dataset.scope,id);break;
    case "browse":dialog("browse","Browse cards",updateSidebar());updatePrices();break;
    case "expand":state.showTags=!state.showTags;
      if(modal.open)modal.querySelector(".inner").innerHTML=updateSidebar();
      else $("#sidebar").innerHTML=updateSidebar();break;
    case "tag":toggleTag(id);break;
    case "tags":
      if(!summary.tags.size)throw Error("Add your first tag by editing a card.");
      dialog("tags","Rename or merge tags",
      field("Current tag","old",choiceText([...summary.tags.keys()].sort(),""))+
      textField("New name","name","","Enter a tag name",true)+"<p>Using an existing name merges the two tags across the catalogue.</p>","Rename tag");break;
    case "toggleFolder":
      if(collapsed.has(+id))collapsed.delete(+id);else collapsed.add(+id);
      $("#sidebar").innerHTML=updateSidebar();
      if(modal.open && modal.dataset.mode==="browse")modal.querySelector(".inner").innerHTML=updateSidebar();
      break;
    case "resetColor":{
      const input=$("#iconColor");
      input.value=input.dataset.standard;input.dataset.custom="0";
      showIcon($(".icon-chooser").dataset.icon);break;
    }
    case "clearIcon":showIcon("");$("#svgFile").value="";break;
    case "uploadIcon":$("#svgFile").click();break;
    case "pickSetIcon":
      $("#symbolPicker").hidden=!$("#symbolPicker").hidden;
      if(!$("#symbolPicker").hidden){searchSymbols();$("#symbolQuery").focus();}
      break;
    case "setIcon":showIcon("set:"+id);break;
    case "changeIcon":case "binder":case "newFolder":{
      const folder=cmd==="newFolder",editing=folder||id===""?-1:+id;
      const existing=inv.binders[editing],parent=folder?+id:existing?.parent??-1;
      const seed=existing||newFolderDefaults(parent);
      dialog("binder",existing?"Binder settings":folder?"New folder":"New binder",
        textField(folder?"Folder name":"Binder name","name",existing?.name||"","e.g. Modern staples",true)+
        field("Inside","parent",parentOptions(parent,editing))+iconChooser(existing?editing:inv.binders.length)+
        '<div class="formgrid">'+
        field("Default status","defaultStatus",choices(statuses,seed?.defaultStatus??0))+
        field("Default finish","defaultFinish",choices(finishes,seed?.defaultFinish??0))+"</div>"+
        tagsField(seed?.defaultTags,"Default tags")+
        "<p>Defaults apply to new cards and scans. Existing cards stay unchanged.</p>"+
        check("includeInUpgrades","Include free copies in Upgrades",seed.includeInUpgrades!==false)+
        check("showSubfolders",subfolderLabel,!!seed.showSubfolders)+
        check("priceHistory","Enable Price History",!!seed.priceHistory)+
        `<div id="historyOptions" ${seed.priceHistory?"":"hidden"}>`+
        field("Price history interval","historyInterval",choiceText(["Day","Week","Month","Quarter","Year"],seed.historyInterval||"Week"))+
        "<p>Save the next price update after each interval. Adding or removing owned cards records the total immediately. Each folder tracks its own cards.</p></div>",
        existing?"Save changes":folder?"Create folder":"Create binder");
      modal.dataset.binder=existing?id:"";
      $("#form [name=parent]").dataset.parent=parent;
      showIcon(existing?.icon||"");
      if(cmd==="changeIcon")$('[data-do="pickSetIcon"]').focus();else $("#form input").focus();
      break;
    }
    case "view":state.view=id;for(const b of root.querySelectorAll("#views button"))b.setAttribute("aria-pressed",String(b.dataset.id===id));
      $("#scroll").scrollTop=0;drawResults();
      if(pageItems()[0]?.id!==state.focus)root.querySelector("[data-key].active")?.scrollIntoView({block:"nearest"});
      break;
    case "sort":setSort(nextSort(id));break;
    case "select":hideHover();select(id);break;
    case "page":go(+id);break;
    case "flip":await flipEntry(lots.get(id));break;
    case "zoom":
      zoom.innerHTML=`${tiny("unzoom","Close preview","xmark")}${faceImage(l)}${flipControl(l)}`;
      zoom.showModal();break;
    case "unzoom":zoom.close();break;
    case "close":modal.close();break;
    case "edit":edit(lots.get(id),card(lots.get(id)));break;
    case "split":edit(lots.get(id),card(lots.get(id)),true);break;
    case "phone-scan":scan(true);break;
    case "scan":scan();break;
    case "add":add();break;
    case "delete":dialog("remove","Remove entry",`<p>Remove ${lots.get(id).qty} × ${E(card(lots.get(id)).card_name)} from your catalogue?</p>`,"Remove entry");modal.dataset.lot=id;break;
    case "suggest":{
      const field=$("#form [name=tags]");
      const tags=readTags(field.value);
      field.value=(tags.includes(id)?tags.filter(t=>t!==id):[...tags,id]).join(", ");
      field.focus();break;
    }
    case "filters":setFilterPanel(filterPanel.hidden);drawContext();break;
    case "clearTags":
      state.filters.tags=[];delete state.filters.excluded;refresh({start:true});break;
    case "clear":{
      const key=button.dataset.key;
      if(key==="subfolders")state.filters.subfolders=defaultSubfolders();
      else if(Array.isArray(state.filters[key]))state.filters[key]=state.filters[key].filter(v=>v!==id);
      else delete state.filters[key];
      if(key==="mana")delete state.filters.operator;
      refresh({start:true});break;
    }
    case "resetFilters":state.filters=defaultFilters();state.q=q.value="";modal.close();refresh({start:true});break;
    case "all":case "uncheck":
      if(cmd==="all")checkLots(rows,true);
      else state.selected.clear();
      lastCheck=null;drawContext();drawResults();break;
    case "move":return moveToBinder(state.selected.has(id)?null:lots.get(id));
    case "bulk":return id==="move"?moveToBinder():bulk(id);
    case "assign":assign(l);break;
    case "assignSet":assignSet([l]);break;
    case "bulkSet":assignSet(selectedLots(),true);break;
    case "bulkHold":case "bulkRestore":await setAvailability(selectedLots(),cmd==="bulkRestore");break;
    case "hold":case "restore":case "holdOne":case "restoreOne":
      await setAvailability([l],cmd.startsWith("restore"),cmd.endsWith("One"));break;
    case "returnSet":case "returnSetAll":{
      const setAssign={...l.setAssign};
      if(cmd==="returnSetAll"||!--setAssign[id])delete setAssign[id];
      await change(l,{setAssign},"Returned "+(cmd==="returnSetAll"?"all copies":"one copy")+" from "+setLabel(id));break;
    }
    case "release":{
      const assign={...l.assign};if(!--assign[id])delete assign[id];
      await change(l,{assign},"Returned one copy from "+decks[id]);break;
    }
    case "acquire":await change(l,{status:0},"Moved to Owned · "+binderName(l.binder));break;
    case "cardHistory":case "editionHistory":case "binderHistory":case "setHistory":case "allHistory":
      return openHistory(cmd,id);
    case "collectionHelper":
      hideHover();
      return window.CollectionHelper.open(state.scope==="binder"?+state.id:null,addFromHelper);
    case "export":return exportCards();
  }
}
root.addEventListener("submit",ev=>{
  ev.preventDefault();
  const form=ev.target;
  if(form.id==="pageForm"){go(+form.querySelector("input").value-1);return;}
  if(inv.busy)return;
  submit(Object.fromEntries(new FormData(form))).catch(report);

});
root.addEventListener("click",ev=>{

  const elem=ev.target;
  if(elem.closest(".binder-grip"))return;
  if(elem===zoom || elem.closest("#zoom img")){zoom.close();return;}
  if(elem===modal && (ev.clientX<modal.getBoundingClientRect().left || ev.clientX>modal.getBoundingClientRect().right))modal.close();
  const b=elem.closest("[data-do]");
  if(b){run(b.dataset.do,b.dataset.id??"",b).catch(report);return;}
  if(elem.matches("[data-lot]")){
    const id=elem.dataset.lot;
    const a=rows.findIndex(l=>l.id===lastCheck),z=rows.findIndex(l=>l.id===id);
    const range=ev.shiftKey&&a>=0?rows.slice(Math.min(a,z),Math.max(a,z)+1):[lots.get(id)];
    checkLots(range,elem.checked);
    lastCheck=id;
    drawContext();drawResults();
    root.querySelector(`[data-lot="${id}"]`)?.focus({preventScroll:true});return;
  }
  if(elem.matches("[data-select-all]")){
    checkLots(rows,elem.checked);
    lastCheck=null;
    drawContext();drawResults();
    $("[data-select-all]")?.focus({preventScroll:true});return;
  }
  const row=elem.closest("[data-key]");
  if(row)select(row.dataset.key);
});
root.addEventListener("change",ev=>{
  const s=ev.target;
  if(filterPanel.contains(s))return;
  if(s.name==="priceHistory"){
    const options=$("#historyOptions");
    options.hidden=!s.checked;
    if(s.checked)options.scrollIntoView({block:"nearest"});
    return;
  }
  if(s.id==="svgFile"){loadSymbol(s);return;}
  if(s.name==="parent"&&$(".icon-chooser")){
    if(!modal.dataset.binder){
      // Changing Inside on a new folder updates only defaults the user left alone.
      const fields=s.form.elements;
      const prev=newFolderDefaults(+s.dataset.parent),next=newFolderDefaults(+s.value);
      for(const key of ["defaultStatus","defaultFinish"]){
        if(+fields[key].value===prev[key])fields[key].value=next[key];
      }
      if(fields.tags.value===prev.defaultTags.join(", "))fields.tags.value=next.defaultTags.join(", ");
      for(const key of ["includeInUpgrades","showSubfolders"]){
        if(fields[key].checked===prev[key])fields[key].checked=next[key];
      }
      s.dataset.parent=s.value;
    }
    showIcon($(".icon-chooser").dataset.icon);
  }
  if(s.name==="status")syncForm();
  const k=s.dataset.select;
  if(k==="gridZoom"){
    gridSize=cardSizes.normalize(s.value);
    try{localStorage.setItem(gridSizeKey,String(gridSize));}catch{}
    sizeGrid();
  }
  if(k==="quality"){
    const entry=lots.get(s.dataset.id);
    if(entry&&s.value!==entry.quality){
      s.disabled=true;
      change(entry,{quality:s.value},"Card quality updated").catch(err=>{
        s.value=entry.quality;s.disabled=false;report(err);
      });
    }
    return;
  }
  if(k==="priceSource"){prices.source=s.value;refresh({start:true});}
  if(k==="set")navigate(s.value?"set":"sets",s.value);
  if(k==="deck")navigate(s.value?"deck":"decks",s.value);
  if(k==="group"){
    state.group=s.value;
    try{localStorage.setItem(groupKey,state.group);}catch{}
    refresh({start:true});
  }
  if(k==="sort")setSort(s.value);
  if(k==="size" && pageSizes.includes(+s.value)){
    state.size=+s.value;
    try{localStorage.setItem(pageSizeKey,String(state.size));}catch{}
    refresh({start:true});
  }
});
q.addEventListener("input",()=>{
  clearTimeout(queryTimer);
  queryTimer=setTimeout(()=>{state.q=q.value;refresh({start:true});},90);
});
root.addEventListener("pointerover",ev=>{
  const preview=ev.target.closest("[data-preview]");
  if(!preview||modal.open||ev.pointerType!=="mouse"||preview.contains(ev.relatedTarget))return;
  hideHover();
  const rect=preview.getBoundingClientRect();
  hoverTimer=setTimeout(()=>{
    const p=byID.get(preview.dataset.preview),w=Math.min(340,innerWidth*.52,innerHeight*.61);
    if(!p)return;
    const entry=lots.get(preview.closest("[data-key]")?.dataset.key);
    if(!entry||!preview.isConnected)return;
    hover.innerHTML=faceImage(entry);
    hover.style.width=w+"px";
    hover.style.top=Math.max(8,Math.min(rect.top-68,innerHeight-w*1.4-16))+"px";
    hover.style.left=(rect.right+w+18<=innerWidth?rect.right+12:rect.left-w-12)+"px";
    hover.hidden=false;
    effects?.track(hover.firstElementChild,ev,preview);
  },285);
});
root.addEventListener("pointermove",ev=>{
  const preview=!hover.hidden&&ev.target.closest("[data-preview]");
  if(preview)effects?.track(hover.firstElementChild,ev,preview);
});
root.addEventListener("pointerout",ev=>{if(ev.target.closest("[data-preview]"))hideHover();});
$("#scroll").addEventListener("scroll",hideHover);
// The shared document listener sees the catalogue host, so bind inside its shadow root.
const cardTargets=".item[data-key], .tile[data-key], .hero[data-entry], .info[data-entry], #zoom img[data-entry]";
const entryFor=target=>lots.get(target.dataset.key||target.dataset.entry);
// The shared menu lives outside the catalogue shadow root.
const assignItem=document.querySelector("#catalogueCardContextMenu [data-card-context-action=assign]");
const moveItem=assignItem.cloneNode(false);
moveItem.dataset.cardContextAction="move";
assignItem.before(moveItem);
const contextMenu=window.iMomirCardContextMenu.bind({
  menu:"catalogueCardContextMenu",root,targetSelector:cardTargets,
  canOpen:(target,event)=>!event.target.closest("input,textarea,select")&&!!entryFor(target),
  getSelectedCards(target){
    if(state.selected.size<2||!state.selected.has(entryFor(target)?.id))return [];
    return selectedLots().map(l=>({dataset:{cardUuid:l.uid,cardName:card(l).card_name}}));
  },
  prepare(target,menu){
    hideHover();
    if(zoom.open)zoom.close();
    menu.scrollTop=0;
    const l=entryFor(target);
    if(modal.open&&modal.dataset.mode==="inspect")modal.close();
    if(state.focus!==l.id)select(l.id,false);
    const show=(action,visible)=>menu.querySelector(`[data-card-context-action="${action}"]`).classList.toggle("hidden",!visible);
    show("assign",free(l)>0);
    show("assignSet",free(l)>0);
    show("hold",free(l)>0);
    show("restore",!!l.unavailable);
    show("alternate",l.status===1);
    show("acquire",l.status===2);
    show("split",l.status!==2&&l.qty>1&&free(l)>0);
    show("delete",!used(l));
    const multi=state.selected.size>1&&state.selected.has(l.id);
    moveItem.textContent=multi?`Move ${num(state.selected.size)} Selected to Binder`:"Move to Binder";
    show("printSelected",multi);
    menu.querySelector(".foil-context-choices").hidden=true;
    menu.querySelector("[data-foil-expand]").setAttribute("aria-expanded","false");
  },
  async onAction(action,target,button){
    const l=entryFor(target);
    if(!l||inv.busy)return;
    if(state.focus!==l.id)select(l.id,false);
    const finish=["regular","foil","etched"].indexOf(action);
    if(finish!==-1){
      if(l.finish!==finish)await change(l,{finish},"Finish updated");
      return;
    }
    await run(action,l.id,button);
  },
  onError:report
});
$("#scroll").addEventListener("scroll",()=>contextMenu.close());
root.addEventListener("keydown",ev=>{
  if(ev.target.id==="symbolQuery"&&ev.key==="Enter"){
    ev.preventDefault();$("#symbols button")?.click();return;
  }
  if(ev.key!=="ContextMenu"&&!(ev.shiftKey&&ev.key==="F10"))return;
  const binder=ev.target.closest(".binder-row .sideitem");
  if(binder){ev.preventDefault();openBinderMenu(binder);return;}
  const target=ev.target.closest(cardTargets);
  if(!target||ev.target.matches("input,textarea,select"))return;
  ev.preventDefault();
  const box=ev.target.getBoundingClientRect();
  target.dispatchEvent(new MouseEvent("contextmenu",{bubbles:true,cancelable:true,clientX:box.left+16,clientY:box.top+16}));
});
document.addEventListener("keydown",ev=>{
  if(ev.key==="Escape"){hideHover();}
  if(ev.defaultPrevented||contextMenu.getActiveTarget())return;
  if(binderMenu.matches(":popover-open")||filterFields.querySelector(":popover-open"))return;
  if(!host.shadowRoot.activeElement && document.activeElement!==document.body)return;
  if(document.querySelector('#printExportModal:not(.hidden), #customDraftCardSearchOverlay:not(.hidden), #alternateImageOverlay:not(.hidden), .imomir-image-compare-overlay:not(.hidden)'))return;
  if(document.getElementById("collectionHelper")?.hasAttribute("open"))return;
  if(document.getElementById("catalogueScanner")?.shadowRoot?.querySelector("dialog[open]"))return;
  if($("#dc-history").open||modal.open||zoom.open||root.activeElement?.matches("input,select,textarea")||ev.metaKey||ev.ctrlKey||ev.altKey)return;
  if(ev.key==="/"){ev.preventDefault();q.focus();}
  if(ev.key==="Escape"&&!ev.defaultPrevented){
    if(!filterPanel.hidden){setFilterPanel(false);drawContext();$("#filterButton").focus();}
    else if(host.hasAttribute("data-maximized"))setMaximized(false);
    else if(state.selected.size)run("uncheck");
  }
  if(["ArrowDown","ArrowUp"].includes(ev.key)&&rows.length){
    ev.preventDefault();
    const index=Math.max(0,Math.min(rows.length-1,rows.findIndex(l=>l.id===state.focus)+(ev.key==="ArrowDown"?1:-1)));
    if(state.page!==Math.floor(index/state.size))go(Math.floor(index/state.size));
    select(rows[index].id,false);
    root.querySelector("[data-key].active")?.scrollIntoView({block:"nearest"});
  }
});
function layout(){
  host.style.setProperty("--top",Math.ceil(host.getBoundingClientRect().top+scrollY+20)+"px");
}
const tabs=document.querySelector(".app-tabs");
const navDisplay=tabs?.style.display||"";
const sizeSetting="deckadence.catalogue.maximized";
const sizeButton=document.createElement("button");
sizeButton.type="button";
sizeButton.id="catalogueSize";
sizeButton.setAttribute("aria-controls","workspace");
$(".topbuttons").append(sizeButton);

function setMaximized(expanded,remember=true){
  hideHover();
  // Keep the first visible row in view when the grid changes column count.
  const scroller=$("#scroll"),top=scroller.getBoundingClientRect().top;
  const anchor=scroller.scrollTop>0 && [...scroller.querySelectorAll("[data-key]")]
    .find(row=>row.getBoundingClientRect().bottom>top);
  const offset=anchor && anchor.getBoundingClientRect().top-top;
  host.toggleAttribute("data-maximized",expanded);
  if(tabs)tabs.style.display=expanded?"none":navDisplay;
  const action=expanded?"Restore":"Maximize";
  sizeButton.title=action+" catalogue";
  sizeButton.setAttribute("aria-label",sizeButton.title);
  sizeButton.setAttribute("aria-pressed",String(expanded));
  sizeButton.innerHTML=I(expanded?"compress":"expand")+"<span>"+action+"</span>";
  layout();
  if(anchor)scroller.scrollTop+=anchor.getBoundingClientRect().top-scroller.getBoundingClientRect().top-offset;
  if(remember){
    try{localStorage.setItem(sizeSetting,expanded?"1":"0");}catch{/* Storage is optional. */}
  }
}
sizeButton.addEventListener("click",()=>setMaximized(!host.hasAttribute("data-maximized")));
let savedSize=false;
try{savedSize=localStorage.getItem(sizeSetting)==="1";}catch{/* Use the standard layout. */}
setMaximized(savedSize,false);
if(tabs)new ResizeObserver(layout).observe(tabs);
window.addEventListener("resize",layout);
inv.load().then(()=>{
  window.catalogueScanner?.restore(pendingScans);
  restoreBrowsing();
  state.filters=defaultFilters();
  refresh({changed:true});
  if(state.scope==="binder")$("#sidebar .binder[aria-pressed=true]")?.scrollIntoView({block:"nearest"});
  $("#shell").inert=false;
}).catch(err=>{
  $("#results").innerHTML='<div class="nothing"><h2>Unable to load catalogue</h2><p>'+E(err.message)+'</p><a href="">Retry</a></div>';
  $("#shell").inert=false;
  for(const control of root.querySelectorAll("input,button,select"))control.disabled=control!==sizeButton;
});
})();
