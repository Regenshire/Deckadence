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
 ["owned","circle-check","Owned"],["proxy","clone","Proxy"],["wish","star","Wish list"]
];
const sorts=[["recent","Recently added"],["name","Name A–Z"],["name-desc","Name Z–A"],["qty","Most copies"],["mana","Mana value"],["rarity","Rarity"],["type","Type"]];
const state={scope:"all",id:"",q:"",filters:{tags:[]},sort:"recent",view:"list",page:0,size:50,
  focus:null,selected:new Set(),showTags:false};
let rows=[],summary=inv.summary(),lastCheck=null,toastTimer,queryTimer,hoverTimer;
const option=(value,label,current)=>`<option value="${E(value)}" ${String(value)===String(current)?"selected":""}>${E(label)}</option>`;
const choices=(values,value)=>J(values,(name,i)=>option(i,name,value));
const choiceText=(values,value)=>J(values,name=>option(name,name,value));
const btn=(cmd,label,icon="",id="",cls="")=>`<button type="button" data-do="${cmd}" data-id="${E(id)}" class="${cls}">${icon?I(icon):""}${E(label)}</button>`;
const tiny=(cmd,label,icon,id="")=>`<button type="button" data-do="${cmd}" data-id="${E(id)}" class="plain tiny" aria-label="${E(label)}" title="${E(label)}">${I(icon)}</button>`;
const check=(key,label,on)=>`<label class="tick"><input type="checkbox" name="${key}" ${on?"checked":""}>${E(label)}</label>`;
const binderName=i=>inv.binders[i]?.name||"Unsorted";
const binderOptions=i=>option(-1,"Unsorted",i)+J(inv.binders,(b,k)=>option(k,b.name+(includesUpgrades(k)?"":" · Excluded from upgrades"),i));
const card=l=>byID.get(l.uid);
const lot=()=>lots.get(state.focus);
const pageItems=()=>rows.slice(state.page*state.size,(state.page+1)*state.size);
const amount=l=>state.scope==="upgrades"?available(l):state.scope==="decks"?used(l):state.scope==="deck"?l.assign[state.id]:l.qty;
const iconSet=p=>p.icon?`<img class="emblem ${E(p.rarity)}" alt="${E(p.rarity)}" src="/static/${E(p.icon)}">`:I("diamond");
const edition=p=>`<span title="${E(p.set)} · ${E(p.rarity)}" class="edition">${iconSet(p)} ${E(p.code)} <span>#${E(p.no)}</span></span>`;
const badge=l=>`<span class="badge c${l.status}">${I(library[3+l.status][1])} ${statuses[l.status]}</span>`;
const tagColor=t=>[...t].reduce((s,c)=>s+c.charCodeAt(0),0)%palette.length;
const pill=t=>`<button type="button" data-do="tag" data-id="${E(t)}" class="pill" style="--t:${palette[tagColor(t)]}" title="Filter by ${E(t)}">${E(t)}</button>`;

const base=host.dataset.url;
const alternate=document.getElementById("alternateImageOverlay");
const artVersions=new Map();
function srcFor(p,entry){
  const url=new URL("/chaos-card-image-preview/"+encodeURIComponent(p.uid),location.href);
  if(entry){
    url.searchParams.set("image_owner_kind","catalogue");
    url.searchParams.set("image_owner_id",entry.id);
    if(artVersions.has(entry.id))url.searchParams.set("v",artVersions.get(entry.id));
  }
  return E(url.pathname+url.search);
}
const mini=(p,lazy=true,l=null)=>`<span class="art" data-preview="${E(p.uid)}"><img ${lazy?'loading="lazy"':''} decoding="async" alt="" src="${srcFor(p,l)}"></span>`;
const deckChoices=value=>J(Object.keys(decks).sort((a,b)=>decks[a].localeCompare(decks[b])),i=>option(i,decks[i],value));
function report(err){
  if(modal.open && $("#error"))$("#error").textContent=err.message;
  else notify(err.message);
  if(!modal.open)drawInspector();
}
const printing=window.iMomirCardSearchModal.init({
  searchUrl:host.dataset.search,
  allowMultiplePrintings:true,
  getAddSubtitle:()=>"Choose printings and set the details for the copies you’re adding.",
  addPrintings,
  addAllResultsUrl:base+"/search/recent",
  addAllResultsText:"Add All Results",
  addAllResultsConfirmMessage:"Add the most recent matching printing of each card to your catalogue using the current settings? Existing copies will stay separate.",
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
  library.find(([k])=>k===state.scope)[2];
function notify(text){
  const notice=$("#notice");
  notice.textContent=text;
  notice.hidden=false;clearTimeout(toastTimer);
  toastTimer=setTimeout(()=>notice.hidden=true,3600);
}
function updateSidebar(){
  const {counts,locations,tags}=summary;
  const tagList=[...tags.keys()].sort((a,b)=>tags.get(b)-tags.get(a)||a.localeCompare(b));
  const item=(k,i,name,value,id="",color="")=>`<button class="sideitem ${k}" type="button" data-do="scope" data-scope="${k}" data-id="${id}"
    aria-pressed="${state.scope===k && state.id===String(id)}" title="${E(k==="all"?"All quantities, including wanted copies":k==="owned"?"Real cards, including assigned copies":k==="upgrades"?"Unassigned owned cards and proxies in included binders":k==="binder"&&!includesUpgrades(id)?name+" · Excluded from upgrades":name)}"><span class="si" style="color:${color}">${I(i)}</span><span>${E(name)}</span><small>${num(value)}</small></button>`;
  const title=(name,extra="")=>`<div class="caption">${name}${extra}</div>`;
  const names=library.map(([k,i,name])=>item(k,i,name,counts[k]));
  return title("Catalogue",tiny("about","About catalogue counts","circle-info"))+names.slice(0,3).join("")+
    (["decks","deck"].includes(state.scope)?`<select class="deck-switch" data-select="deck" aria-label="Filter by assigned deck">${option("","All decks",state.id)}${deckChoices(state.id)}</select>`:"")+
    title("Status")+names.slice(3).join("")+
    title("Binders",tiny("binder","New binder","plus"))+
    J(inv.binders,(b,i)=>item("binder",includesUpgrades(i)?"book":"circle-minus",b.name,locations.get(i)||0,i,palette[i%palette.length]))+
    item("binder","inbox","Unsorted",locations.get(-1)||0,-1)+
    title("Tags",tiny("tags","Manage tags","pen"))+
    `<div class="tagset">${J(tagList.slice(0,state.showTags?undefined:6),pill)}</div>`+
    (tagList.length>6?btn("expand",state.showTags?"Show fewer":"View all "+tagList.length+" tags",state.showTags?"chevron-up":"chevron-down","","plain text moretags"):"");
}
function drawContext(){
  const n=state.selected.size,total=rows.reduce((n,l)=>n+amount(l),0);
  const wanted=rows.reduce((n,l)=>l.status===2?n+l.qty:n,0);
  const countLabel=wanted?(wanted===total?num(total)+" wanted":num(total-wanted)+" on hand · "+num(wanted)+" wanted"):
    num(total)+(total===1?" copy":" copies");
  const more=rows.length>n;
  const filterEntries=activeFilters();
  const filterCount=filterEntries.length;
  const chip=(k,label,val="")=>`<button class="chip" data-do="clear" data-key="${k}" data-id="${E(val)}">${E(label)} ${I("xmark")}</button>`;
  $("#filterButton b").textContent=filterCount||"";
  $("#chips").innerHTML=J(filterEntries,([k,v,label])=>chip(k,label,v))+
     (filterCount&&filterPanel.hidden?btn("resetFilters","Clear filters","","","plain text"):"");
  $("#context").innerHTML=n?`<div class="bulk">
    ${tiny("uncheck","Clear selection","xmark")}<b>${num(n)} selected</b>
    ${more?btn("all","Select all "+num(rows.length),"","","plain text"):""}
    <span class="spacer"></span>${btn("printSelected","Print","print","","primary")}${btn("bulk","Tag","tag","tags")}${btn("bulk","Move","book","move")}${btn("bulk","Edit","pen","status")}</div>`:
    `<div class="counter"><b>${E(selectedName())}</b>${state.scope==="binder"&&state.id!=="-1"?tiny("binder","Binder settings","gear",state.id):""}
     <span>${num(rows.length)} ${rows.length===1?"entry":"entries"} · ${countLabel}</span></div>
     <label class="sort">${I("arrow-down-wide-short")}<select data-select="sort" aria-label="Sort results">${J(sorts,([id,label])=>option(id,label,state.sort))}</select></label>`;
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
    case "binder":return empty("book","This binder is empty","Add a card here or select cards in All cards and choose Move.",lots.size?all:add);
    case "proxy":return empty("clone","No proxies yet","Add a proxy to customize its artwork or print a copy.",add);
    case "wish":return empty("star","Your wish list is empty","Add cards you want to find. Mark them owned when you get them.",add);
    default:return empty("circle-check","No owned cards yet","Choose a printing to start tracking the copies you own.",add);
  }
}
const minQuantity=l=>Math.max(1,used(l));
const pendingQuantities=new Map();
function quantityControl(l,inline=false){
  // Deck views count reservations. Only inventory counts are editable here.
  if(inline&&(state.scope==="decks"||state.scope==="deck"))return `<span class="qty" title="Assigned copies">${amount(l)}</span>`;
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
function drawResults(){
  hideHover();
  const grid=state.view==="grid", page=pageItems(),n=state.selected.size;
  const box=`<input type="checkbox" data-page aria-label="Select page" ${page.length&&page.every(l=>state.selected.has(l.id))?"checked":""}>`;
  const sortable=(k,label)=>`<button class="plain" data-do="sort" data-id="${k}">${label}${state.sort===k?I("arrow-down"):""}</button>`;
  const header=grid?`<label class="gridcheck">${box} Select page</label>`:
    `<div class="tr thead">${box}${sortable("name","Card / Set")}<span>Status</span><span class="tagcol">Tags</span>${sortable("qty",state.scope==="upgrades"?"Free":"Qty")}</div>`;
  const list=J(page,(l,index)=>{
    const p=card(l),name=E(p.card_name),active=l.id===state.focus;
    const select=`<input type="checkbox" data-lot="${l.id}" aria-label="Select ${name}" ${state.selected.has(l.id)?"checked":""}>`;
    const foil=l.finish?`<span class="foil" title="${finishes[l.finish]}" aria-label="${finishes[l.finish]}">${I("wand-magic-sparkles")}</span>`:"";
    const qty=quantityControl(l,true);
    const identity=`<span class="idtext"><strong>${name}</strong><span class="subline">${edition(p)}${foil}</span></span>`;
    const attrs=`data-key="${l.id}" data-card-uuid="${E(p.uid)}" data-card-name="${name}" class="${grid?"tile":"tr item"} ${active?"active":""} ${state.selected.has(l.id)?"marked":""}"`;
    if(grid)return `<div ${attrs}>${select}<button class="plain tilebtn" data-do="select" data-id="${l.id}">
      <img class="cardface" loading="lazy" decoding="async" alt="${name}" src="${srcFor(p,l)}">${identity}
      </button><div class="tilefoot">${badge(l)}${qty}</div></div>`;
    return `<div ${attrs}>${select}
      <button type="button" class="plain pick" data-do="select" data-id="${l.id}" title="${name}">
        ${mini(p,index>12,l)}${identity}
      </button><div>${badge(l)}</div>
      <div class="tagcol">${l.tags.length?pill(l.tags[0])+(l.tags.length>1?`<small title="${E(l.tags.slice(1).join(", "))}">+${l.tags.length-1}</small>`:""):btn("edit","Add tag","plus",l.id,"plain addtag")}</div>
      ${qty}</div>`;
  });
  $("#results").innerHTML=page.length?header+(grid?`<div class="tiles">${list}</div>`:list):emptyView();
  $("#pager").hidden=!page.length;
  if(n && page.some(l=>state.selected.has(l.id)) && !$("[data-page]").checked)$("[data-page]").indeterminate=true;
  const a=state.page*state.size,max=Math.max(1,Math.ceil(rows.length/state.size));
  $("#pager").innerHTML=`<span>${num(rows.length?a+1:0)}–${num(a+page.length)} of ${num(rows.length)}</span>
     <select data-select="size" aria-label="Entries per page">${J([25,50,100],n=>option(n,n+" / page",state.size))}</select>
     <div>${tiny("page","First page","angles-left",0)}${tiny("page","Previous page","chevron-left",state.page-1)}
     <form id="pageForm"><input aria-label="Page number" type="number" value="${state.page+1}" min="1" max="${max}"> / ${max}</form>
     ${tiny("page","Next page","chevron-right",state.page+1)}${tiny("page","Last page","angles-right",max-1)}</div>`;
  for(const el of root.querySelectorAll("[data-do=page]"))el.disabled=el.dataset.id<0 || +el.dataset.id>=max || +el.dataset.id===state.page;
}
function refresh({start=false,changed=false,keep=false,quantitiesOnly=false}={}){
  if(changed)summary=inv.summary();
  if(!filterPanel.hidden&&!editingFilter)renderFilterFields();
  if(start){state.page=0;state.selected.clear();lastCheck=null;$("#scroll").scrollTop=0;}
  // Keep the row controls mounted during repeated clicks unless counts can
  // change membership or sort order. Avoid sorting the entire catalogue per tap.
  const stable=quantitiesOnly&&state.sort!=="qty"&&!state.filters.duplicates&&state.scope!=="upgrades";
  rows=stable?rows.map(l=>lots.get(l.id)):inv.results(state);
  if(quantitiesOnly&&!stable&&state.selected.size){
    const visible=new Set(rows.map(l=>l.id));
    for(const id of state.selected)if(!visible.has(id))state.selected.delete(id);
  }
  state.page=Math.max(0,Math.min(state.page,Math.ceil(rows.length/state.size)-1));
  if(!keep||!pageItems().some(l=>l.id===state.focus))state.focus=pageItems()[0]?.id;
  $("#sidebar").innerHTML=updateSidebar();
  $("#undo").hidden=!inv.undo;
  drawContext();
  if(!stable)drawResults();
  drawInspector();
}
function detail(l){
  if(!l)return lots.size?`<div class="nothing">${I("layer-group")}Select a card to inspect it.</div>`:
    `<div class="first-use"><h2>Using your catalogue</h2>
      <section>${I("book")}<div><b>Organize copies</b><p>Group cards by binder and tag. Unassigned copies appear in Upgrades unless you exclude their binder.</p></div></section>
      <section>${I("layer-group")}<div><b>Reserve cards for decks</b><p>Assign copies to a saved deck while keeping its deck list unchanged.</p></div></section>
      <section>${I("image")}<div><b>Customize a copy</b><p>Change the printing, choose alternate artwork or upscale the image. Use Edit → Split copies to give one copy different artwork.</p></div></section>
      <section>${I("print")}<div><b>Print a selection</b><p>Check cards across pages and choose Print. For multiple copies, turn on Use catalogue quantities in Settings.</p></div></section>
    </div>`;
  const p=card(l),a=used(l);
  const entryAttrs=`data-entry="${l.id}" data-card-uuid="${E(p.uid)}" data-card-name="${E(p.card_name)}"`;
  return `<div class="hero" ${entryAttrs}>
    <button data-do="zoom" data-id="${E(l.uid)}" class="plain zoomBtn" title="Enlarge card" aria-label="Enlarge ${E(p.card_name)}">
       <img src="${srcFor(p,l)}" alt="${E(p.card_name)}" class="cardface"><span>${I("expand")}</span></button>
  </div>
  <div class="info" ${entryAttrs}>
    <h2>${E(p.card_name)}</h2>
    <div class="setname">${iconSet(p)} <span>${E(p.set)} · #${E(p.no)}</span>${l.finish?`<b class="foil">${I("wand-magic-sparkles")} ${finishes[l.finish]}</b>`:""}</div>
    <div class="statusrow">${badge(l)}
      ${quantityControl(l)}
    </div>
    ${l.status!==2?`<div class="location">${I("book")} <span>${E(binderName(l.binder))}</span> ${tiny("edit","Edit binder and finish","pen",l.id)}</div>`:""}
    <div class="tagset">${J(l.tags,pill)}${btn("edit","Tag","plus",l.id,"plain addtag")}</div>
    ${l.status!==2?`<div class="availability">
      <span>${includesUpgrades(l.binder)?num(available(l))+" available for upgrades":"Binder excluded from upgrades"}</span>
      <small>${a} assigned</small>
    </div>
    ${J(Object.entries(l.assign),([k,n])=>`<div class="assignment">${I("layer-group")} <span>${E(decks[k])}</span> <b>×${n}</b>${tiny("release","Return a copy from "+decks[k],"arrow-rotate-left",k)}</div>`)}`:""}
    <div class="cardtools" role="group" aria-label="Printing and artwork">
      ${btn("reprint","Change Printing","clone")}
      ${btn("alternate","Alternate Image Settings","image")}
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
function navigate(scope,id=""){
  if(modal.open)modal.close();
  Object.assign(state,{scope,id,q:"",filters:{tags:[]}});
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
async function apply(changes,label,binders){
  await inv.commit(changes,label,binders);

  if(modal.open && modal.dataset.mode!=="inspect")modal.close();
  state.selected.clear();lastCheck=null;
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
const tagsField=(tags=[])=>`<label class="field">Tags<input name="tags" autocomplete="off" placeholder="Separate tags with commas" maxlength="400" value="${E(tags.join(", "))}"></label>
  <div class="suggestions">${J([...summary.tags.keys()].slice(0,18),t=>btn("suggest",t,"",t,"plain suggestion"))}</div>`;
const readTags=x=>slug(x.split(",")).map(t=>[...summary.tags.keys()].find(s=>fold(s)===fold(t))||t);
// Current Set filter layout. Keep the catalogue search and results accessible throughout.
const filterPanel=$("#catalogueFilters"),filterFields=$("#catalogueFilterFields");
const filterOptions={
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
    if(!value||key==="operator")continue;
    if(Array.isArray(value)){
      for(const v of value)out.push([key,v,key==="excluded"?"Exclude "+v:filterOptions[key]?.[v]||v]);
    }else{
      let label=filterOptions[key]?.[value]||value;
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
    pick("type","Spell Type",["Creature","Artifact","Enchantment","Instant","Sorcery","Planeswalker","Battle","Land"])+
    choose("duplicates","Duplicates")+choose("alternate","Alternate Image")+
    `<label class="field">Set Code<input type="text" name="set" list="setOptions" autocomplete="off" value="${E(f.set||"")}" placeholder="e.g. FIN, TDM"></label>
    <datalist id="setOptions">${J(Object.keys(inv.sets).sort(),k=>option(k,inv.sets[k][0]))}</datalist>`+
    choose("digital","Digital Cards",filterOptions.digital,"Include Digital")+
    pick("finish","Finish",finishes)+
    (["owned","wish","proxy"].includes(state.scope)?"":pick("status","Status",statuses));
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
  }else if(el.type==="checkbox"){
    f[key]=[...filterFields.querySelectorAll(`input[name="${key}"]:checked`)].map(c=>c.value);
  }else{
    f[key]=el.value;
    if(key==="mana"&&!f.operator&&el.value)filterFields.querySelector("[name=operator]").value=f.operator="=";
    if(key==="operator"&&!el.value)filterFields.querySelector("[name=mana]").value=f.mana="";
  }
  const button=el.closest(".filter-options")?.previousElementSibling;
  if(button)button.querySelector("span").textContent=menuSummary(button.dataset.menu);
  if(key==="alternate"&&el.value){updateArtwork();return;}
  editingFilter=true;
  try{refresh({start:true});}finally{editingFilter=false;}
}
async function updateArtwork(){
  try{await inv.loadArtwork();}
  catch(err){delete state.filters.alternate;notify("Could not read alternate images. Try the filter again.");}
  refresh({start:true});
}
filterFields.addEventListener("change",ev=>{
  if(ev.target.matches("select,input[type=checkbox]"))filterChanged(ev.target);
});
filterFields.addEventListener("input",ev=>{
  if(ev.target.matches("input[name=mana],input[name=set]"))filterChanged(ev.target);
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
function syncAddFields(){
  addField("binder").disabled=addField("status").value==="2";
}
addFields.addEventListener("change",syncAddFields);
function add(){
  modal.close();hideHover();
  const status=state.scope==="wish"?2:state.scope==="proxy"?1:0;
  const binder=state.scope==="binder"?state.id:-1;
  const selectField=(label,name,options)=>`<label>${label}<select class="custom-draft-filter-input" name="${name}">${options}</select></label>`;
  addFields.innerHTML=`${selectField("Status","status",choices(statuses,status))}
    <label>Quantity<input class="custom-draft-filter-input" type="number" min="1" max="9999" required name="qty" value="1"></label>
    ${selectField("Finish","finish",choices(finishes,0))}
    ${selectField("Binder","binder",binderOptions(binder))}
    <label>Tags<input class="custom-draft-filter-input" type="text" name="tags" placeholder="Separate with commas" value="${E(state.filters.tags.join(", "))}"></label>`;
  syncAddFields();
  addFields.hidden=false;
  printing.openAddCards();
}
function scan(phone=false){
  hideHover();
  if(!["localhost","127.0.0.1","[::1]"].includes(location.hostname)){
    location.assign(document.getElementById("catalogueScanner").dataset.url+"/phone");
    return;
  }
  window.catalogueScanner.open({phone,
    status:state.scope==="wish"?2:state.scope==="proxy"?1:0,
    binder:state.scope==="binder"?+state.id:-1,
    tags:state.filters.tags,
    count(n){
      $("#pendingScans").hidden=!n;
      $("#pendingScans").textContent=n?"("+n+")":"";
    },
    save:addEntries
  });
}
async function addPrintings(cards){
  const qty=addField("qty").valueAsNumber,status=+addField("status").value;
  if(!addField("qty").checkValidity())throw Error("Enter a whole quantity from 1 to 9,999.");
  const binder=status===2?-1:+addField("binder").value;
  const tags=readTags(addField("tags").value),finish=+addField("finish").value;
  const entries=cards.map(card=>{
    const id=inv.newId();
    return [id,{id,uid:card.card_uuid,qty:card.quantity??qty,status,binder,tags,
      finish:card.is_foil?(finish||1):finish,assign:{}}];
  });
  return addEntries(entries);
}
async function addEntries(entries){
  const count=entries.reduce((n,[,entry])=>n+entry.qty,0);
  await inv.commit(entries,`Added ${num(count)} ${count===1?"card":"cards"}`);
  summary=inv.summary();
  state.sort="recent";
  navigate("all");
  return count;
}

function edit(l,p,split=false){
  const {status,binder}=l;
  const assigned=split?0:used(l);
  dialog(split?"split":"edit",split?"Split copies":"Edit entry",`<div class="editcard">${mini(p,false,l)}<div><b>${E(p.card_name)}</b><small>${E(p.set)} · ${E(p.code)} #${E(p.no)}</small></div></div>
    ${split?`<p>Move up to ${Math.min(free(l),l.qty-1)} copies into a separate entry. Deck assignments stay with the original.</p>`:""}
    <div class="formgrid">
      ${field("Status","status",choices(statuses,status))}
      ${split?numberField(1,1,Math.min(free(l),l.qty-1)):numberField(l.qty,Math.max(1,assigned))}
      ${field("Finish","finish",choices(finishes,l.finish))}
      ${field("Binder","binder",binderOptions(binder),"physical")}
    </div>
    ${assigned?`<p>${assigned} assigned. Return those copies before changing status or removing this entry.</p>`:""}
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
  for(const el of modal.querySelectorAll(".physical"))el.hidden=wish;
  if($(".wishNote"))$(".wishNote").hidden=!wish;
}
function assign(l){
  if(!Object.keys(decks).length)throw Error("Create a deck in Deck Builder first.");
  dialog("assign","Assign to deck",`<div class="editcard">${mini(card(l),true,l)}<div><b>${E(card(l).card_name)}</b><small>${free(l)} of ${l.qty} unassigned</small></div></div>
    ${field("Deck","deck",deckChoices(""))}
    ${numberField(1,1,free(l))}
    <p>Assigned copies are reserved for this deck. The saved deck list stays unchanged.</p>`,"Assign copies");
}
function bulk(op){
  const selected=[...state.selected].map(k=>lots.get(k));
  let content=`<p>Applies to ${num(selected.length)} selected entries across all pages.</p>`;
  if(op==="tags")content+=field("Action","action",choices(["Add tags","Remove tags"],0))+tagsField();
  if(op==="move")content+=field("Move to binder","binder",binderOptions(0))+"<p>Wish list entries will be skipped.</p>";
  if(op==="status")content+=field("Status","status",option("","Keep current","")+choices(statuses,-1))+
    "<p>Assigned entries keep their status. Wish list cards are excluded from upgrades.</p>";
  dialog("bulk",{tags:"Edit tags",move:"Move cards",status:"Edit status"}[op],content,"Apply changes");
  modal.dataset.op=op;
}
async function bulkSave(f){
  const op=modal.dataset.op;
  const tags=readTags(f.tags||"");
  if(op==="tags"&&!tags.length)throw Error("Enter a tag first.");
  const changes=[];
  for(const id of state.selected){
    const l=lots.get(id),next={...l};
    if(op==="tags")next.tags=f.action==="0"?slug([...l.tags,...tags]):l.tags.filter(t=>!tags.includes(t));
    if(op==="move"&&l.status!==2)next.binder=+f.binder;
    if(op==="status"){
      if(f.status!==""&&!used(l))next.status=+f.status;
      if(next.status===2)next.binder=-1;
    }
    if(l.status!==next.status || l.binder!==next.binder ||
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
    const item={...old,qty:+f.qty,status,finish:+f.finish,tags:readTags(f.tags),binder:status===2?-1:+f.binder};
    if(mode==="split"){
      if(item.qty>free(old) || item.qty>=old.qty)throw Error("Choose a smaller quantity to split.");
      const part={...item,id:inv.newId(),splitFrom:old.id,assign:{},order:Date.now()};
      // A split moves physical copies. Wish list conversions are separate edits.
      if(status===2)throw Error("Use the Wish list view to add wanted cards.");
      await apply([[old.id,{...old,qty:old.qty-item.qty}],[part.id,part]],"Copies split into a separate entry");
      state.sort="recent";navigate("all");return;
    }
    if(used(old)&&status!==old.status)throw Error("Return assigned copies before switching status.");
    // Keep distinct entries separate even when tags match. Each can have different artwork.
    await apply([[item.id,item]],"Entry updated");
  }else if(mode==="assign"){
    const qty=+f.qty;
    await change(l,{assign:{...l.assign,[f.deck]:(l.assign[f.deck]||0)+qty}},`Assigned ${qty} to ${decks[f.deck]}`);
  }else if(mode==="bulk")await bulkSave(f);
  else if(mode==="binder"){
    const list=[...inv.binders],i=modal.dataset.binder||String(list.length),name=f.name.trim();
    if(!fold(name)||list.some((b,k)=>k!==+i&&fold(b.name)===fold(name))||fold(name)==="unsorted")throw Error("Choose a unique binder name.");
    list[+i]={name,includeInUpgrades:!!f.includeInUpgrades};
    await apply([],modal.dataset.binder?"Binder settings saved":"Binder created",list);
    navigate("binder",i);

  }else if(mode==="remove"){
    await apply([[modal.dataset.lot,null]],"Entry removed");
  }else if(mode==="tags"){
    const name=f.name.trim(),before=f.old;
    if(!before||!fold(name)||name.includes(",")||name===before)throw Error("Enter a different tag name.");
    const next=[...summary.tags.keys()].find(t=>t!==before&&fold(t)===fold(name))||name;
    const changes=[...lots.values()].filter(l=>l.tags.includes(before)).map(l=>[l.id,{...l,tags:slug(l.tags.map(t=>t===before?next:t))}]);
    await apply(changes,"Renamed tag on "+num(changes.length)+" entries");
    state.filters.tags=slug(state.filters.tags.map(t=>t===before?next:t));
    if(state.filters.excluded)state.filters.excluded=slug(state.filters.excluded.map(t=>t===before?next:t)).filter(t=>!state.filters.tags.includes(t));
    refresh({start:true});
  }
}
function download(){
  const data=[["Card","Set","Number","Printing UUID","Status","Finish","Quantity","Binder","Tags","Available for upgrades","In decks","Assignments","Matching copies"]];
  for(const l of rows){
    const p=card(l);
    data.push([p.card_name,p.code,p.no,p.uid,statuses[l.status],finishes[l.finish],l.qty,l.status===2?"":binderName(l.binder),l.tags.join(", "),available(l),used(l),
      Object.entries(l.assign).map(([id,n])=>decks[id]+" ×"+n).join(", "),amount(l)]);
  }
  const text=data.map(row=>row.map(x=>'"'+String(x).replace(/^\s*[=+\-@]/,"'$&").replaceAll('"','""')+'"').join(",")).join("\r\n");
  const url=URL.createObjectURL(new Blob(["\ufeff",text],{type:"text/csv;charset=utf-8"}));
  const a=document.createElement("a");a.href=url;a.download="deckadence-catalogue.csv";a.click();
  setTimeout(()=>URL.revokeObjectURL(url),3000);
}
async function run(cmd,id,button){
  if(cmd==="delta")return adjustQuantity(button,Number(id));
  const l=lot();
  if(inv.busy)return;
  switch(cmd){
    case "about":
      dialog("about","Catalogue counts",`<p>Owned and Proxy count physical copies, including those assigned to decks. Wish list tracks copies you still want.</p>
        <p>Upgrades includes every unassigned owned card and proxy. To exclude a binder, select it and open Binder settings. In decks counts reserved copies.</p>
        <p>Each entry has its own artwork. Split copies in Edit to use a different image on just one copy.</p>`);
      break;
    case "reprint":case "alternate":case "upscale":return cardAction(cmd,l);
    case "printSelected":return printEntries([...state.selected]);
    case "printCard":return printEntries([l.id]);

    case "undo":
      await inv.revert();summary=inv.summary();
      if(state.scope==="binder"&&+state.id>=inv.binders.length){state.scope="all";state.id="";}
      state.filters.tags=state.filters.tags.filter(t=>summary.tags.has(t));
      state.selected.clear();refresh({keep:true});notify("Last change undone");break;
    case "home":navigate("all");break;
    case "scope":navigate(button.dataset.scope,id);break;
    case "browse":dialog("browse","Browse cards",updateSidebar());break;
    case "expand":state.showTags=!state.showTags;
      if(modal.open)modal.querySelector(".inner").innerHTML=updateSidebar();
      else $("#sidebar").innerHTML=updateSidebar();break;
    case "tag":toggleTag(id);break;
    case "tags":
      if(!summary.tags.size)throw Error("Add your first tag by editing a card.");
      dialog("tags","Rename or merge tags",
      field("Current tag","old",choiceText([...summary.tags.keys()].sort(),""))+
      textField("New name","name","","Enter a tag name",true)+"<p>Using an existing name merges the two tags across the catalogue.</p>","Rename tag");break;
    case "binder":
      dialog("binder",id?"Binder settings":"New binder",
        textField("Binder name","name",id?binderName(id):"","e.g. Modern staples",true)+
        check("includeInUpgrades","Include unassigned copies in Upgrades",id===""||includesUpgrades(id))+
        "<p>Turn this off to exclude the entire binder from Upgrades. Cards stay in your catalogue and keep their deck assignments.</p>",
        id?"Save changes":"Create binder");
      modal.dataset.binder=id;$("#form input").focus();break;
    case "view":state.view=id;for(const b of root.querySelectorAll("#views button"))b.setAttribute("aria-pressed",String(b.dataset.id===id));
      $("#scroll").scrollTop=0;drawResults();root.querySelector("[data-key].active")?.scrollIntoView({block:"nearest"});break;
    case "sort":state.sort=id==="name"&&state.sort==="name"?"name-desc":id;refresh({start:true});break;
    case "select":hideHover();select(id);break;
    case "page":go(+id);break;
    case "zoom":zoom.innerHTML=`${tiny("unzoom","Close preview","xmark")}<img data-entry="${l.id}" data-card-uuid="${E(id)}" data-card-name="${E(byID.get(id).card_name)}" src="${srcFor(byID.get(id),l)}" alt="${E(byID.get(id).card_name)}">`;zoom.showModal();break;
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
      if(Array.isArray(state.filters[key]))state.filters[key]=state.filters[key].filter(v=>v!==id);
      else delete state.filters[key];
      if(key==="mana")delete state.filters.operator;
      refresh({start:true});break;
    }
    case "resetFilters":state.filters={tags:[]};state.q=q.value="";modal.close();refresh({start:true});break;
    case "all":case "uncheck":state.selected=new Set(cmd==="all"?rows.map(r=>r.id):[]);lastCheck=null;drawContext();drawResults();break;
    case "bulk":bulk(id);break;
    case "assign":assign(l);break;
    case "release":{
      const assign={...l.assign};if(!--assign[id])delete assign[id];
      await change(l,{assign},"Returned one copy from "+decks[id]);break;
    }
    case "acquire":await change(l,{status:0},"Moved to Owned · Unsorted");break;
    case "export":download();break;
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
  if(elem===zoom || elem.closest("#zoom img")){zoom.close();return;}
  if(elem===modal && (ev.clientX<modal.getBoundingClientRect().left || ev.clientX>modal.getBoundingClientRect().right))modal.close();
  const b=elem.closest("[data-do]");
  if(b){run(b.dataset.do,b.dataset.id??"",b).catch(report);return;}
  if(elem.matches("[data-lot]")){
    const id=elem.dataset.lot;
    const a=rows.findIndex(l=>l.id===lastCheck),z=rows.findIndex(l=>l.id===id);
    const range=ev.shiftKey&&a>=0?rows.slice(Math.min(a,z),Math.max(a,z)+1):[lots.get(id)];
    for(const l of range)if(elem.checked)state.selected.add(l.id);else state.selected.delete(l.id);
    lastCheck=id;
    drawContext();drawResults();
    root.querySelector(`[data-lot="${id}"]`)?.focus({preventScroll:true});return;
  }
  if(elem.matches("[data-page]")){
    for(const l of pageItems())if(elem.checked)state.selected.add(l.id);else state.selected.delete(l.id);
    drawContext();drawResults();return;
  }
  const row=elem.closest("[data-key]");
  if(row)select(row.dataset.key);
});
root.addEventListener("change",ev=>{
  const s=ev.target;
  if(filterPanel.contains(s))return;
  if(s.name==="status")syncForm();
  const k=s.dataset.select;
  if(k==="deck")navigate(s.value?"deck":"decks",s.value);
  if(k==="sort" || k==="size"){state[k]=k==="size"?+s.value:s.value;refresh({start:true});}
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
    hover.innerHTML=`<img src="${srcFor(p,lots.get(preview.closest("[data-key]")?.dataset.key))}" alt="${E(p.card_name)}">`;
    hover.style.width=w+"px";
    hover.style.top=Math.max(8,Math.min(rect.top-68,innerHeight-w*1.4-16))+"px";
    hover.style.left=(rect.right+w+18<=innerWidth?rect.right+12:rect.left-w-12)+"px";
    hover.hidden=false;
  },285);
});
root.addEventListener("pointerout",ev=>{if(ev.target.closest("[data-preview]"))hideHover();});
$("#scroll").addEventListener("scroll",hideHover);
// The shared document listener sees the catalogue host, so bind inside its shadow root.
const cardTargets=".item[data-key], .tile[data-key], .hero[data-entry], .info[data-entry], #zoom img[data-entry]";
const entryFor=target=>lots.get(target.dataset.key||target.dataset.entry);
const contextMenu=window.iMomirCardContextMenu.bind({
  menu:"catalogueCardContextMenu",root,targetSelector:cardTargets,
  canOpen:(target,event)=>!event.target.closest("input,textarea,select")&&!!entryFor(target),
  getSelectedCards(target){
    if(state.selected.size<2||!state.selected.has(entryFor(target)?.id))return [];
    // Checked entries may span pages and need not have a rendered row.
    return [...state.selected].map(id=>{
      const l=lots.get(id);
      return {dataset:{cardUuid:l.uid,cardName:card(l).card_name}};
    });
  },
  prepare(target,menu){
    hideHover();
    if(zoom.open)zoom.close();
    menu.scrollTop=0;
    const l=entryFor(target);
    if(modal.open&&modal.dataset.mode==="inspect")modal.close();
    if(state.focus!==l.id)select(l.id,false);
    const show=(action,visible)=>menu.querySelector(`[data-card-context-action="${action}"]`).classList.toggle("hidden",!visible);
    show("assign",l.status!==2&&free(l)>0);
    show("acquire",l.status===2);
    show("split",l.status!==2&&l.qty>1&&free(l)>0);
    show("delete",!used(l));
    show("printSelected",state.selected.size>1&&state.selected.has(l.id));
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
  if(ev.key!=="ContextMenu"&&!(ev.shiftKey&&ev.key==="F10"))return;
  const target=ev.target.closest(cardTargets);
  if(!target||ev.target.matches("input,textarea,select"))return;
  ev.preventDefault();
  const box=ev.target.getBoundingClientRect();
  target.dispatchEvent(new MouseEvent("contextmenu",{bubbles:true,cancelable:true,clientX:box.left+16,clientY:box.top+16}));
});
document.addEventListener("keydown",ev=>{
  if(ev.key==="Escape"){hideHover();}
  if(ev.defaultPrevented||contextMenu.getActiveTarget())return;
  if(filterFields.querySelector(":popover-open"))return;
  if(!host.shadowRoot.activeElement && document.activeElement!==document.body)return;
  if(document.querySelector('#printExportModal:not(.hidden), #customDraftCardSearchOverlay:not(.hidden), #alternateImageOverlay:not(.hidden), .imomir-image-compare-overlay:not(.hidden)'))return;
  if(document.getElementById("catalogueScanner")?.shadowRoot?.querySelector("dialog[open]"))return;
  if(modal.open||zoom.open||root.activeElement?.matches("input,select,textarea")||ev.metaKey||ev.ctrlKey||ev.altKey)return;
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
  refresh({changed:true});
  $("#shell").inert=false;
}).catch(err=>{
  $("#results").innerHTML='<div class="nothing"><h2>Unable to load catalogue</h2><p>'+E(err.message)+'</p><a href="">Retry</a></div>';
  $("#shell").inert=false;
  for(const control of root.querySelectorAll("input,button,select"))control.disabled=control!==sizeButton;
});
})();
