// Binder IDs stay stable when a folder is renamed or reordered.
const lastKey="deckadence.catalogue.moveDestination";
const recentKey="deckadence.catalogue.recentMoves";

function recentDestinations(places){
  let saved=[];
  try{
    const id=localStorage.getItem(lastKey);
    if(id!==null&&id!=="")saved.push(Number(id));
    const recent=JSON.parse(localStorage.getItem(recentKey));
    if(Array.isArray(recent))saved.push(...recent);
  }catch{}
  return [...new Set(saved)].filter(id=>places.has(id)).slice(0,3);
}

function rememberMove(id,previous){
  try{
    localStorage.setItem(lastKey,String(id));
    localStorage.setItem(recentKey,JSON.stringify([id,...previous.filter(n=>n!==id)].slice(0,3)));
  }catch{}
}

export function openMove({dialog,modal,inv,binderIcon,description,count,onMove}){
  const {icon:I,escapeText:E,join:J}=window.CommanderCards;
  const {ordered}=inv.binderTree();
  const places=new Map();
  for(const node of ordered){
    const binder=inv.binders[node.id],parents=node.ancestors.map(id=>inv.binders[id].name);
    places.set(node.id,{...node,name:binder.name,parents,search:inv.fold(node.path),title:inv.fold(binder.name)});
  }
  places.set(-1,{id:-1,name:"Unsorted",path:"Unsorted",parents:[],ancestors:[],children:[],title:"unsorted",search:"unsorted"});
  const recent=recentDestinations(places);
  const folders=ordered.filter(n=>n.children.length);
  const expanded=new Set(folders.length?[folders[0].id]:[]);
  let chosen=recent[0]??ordered[0]?.id??-1,previous=chosen;
  let terms=[],visible=[],highlight;

  dialog("move","Move to binder",`
    <div class="move-search">${I("magnifying-glass")}
      <input id="moveQuery" type="search" placeholder="Search binders and folders…" aria-label="Search binders and folders" autocomplete="off" spellcheck="false">
      <kbd>/</kbd>
      <button type="button" class="plain tiny" id="moveClear" aria-label="Clear search" hidden>${I("xmark")}</button>
    </div>
    <div id="moveScroll">
      <section id="moveRecent" aria-label="Recent destinations" ${recent.length?"":"hidden"}>
        <div class="move-heading">${I("clock-rotate-left")} Recent</div>
        <div id="moveRecents"></div>
      </section>
      <section id="moveBrowse" aria-label="All locations">
        <div class="move-heading">All locations <span>${places.size.toLocaleString()}</span>
          <button type="button" class="plain text" id="moveExpand" ${folders.length?"":"hidden"}></button>
        </div>
        <div id="moveTree"></div>
      </section>
      <section id="moveMatches" aria-label="Search results" hidden>
        <div class="move-heading" aria-live="polite" id="moveResultCount"></div>
        <div id="moveResults"></div>
      </section>
    </div>`,count===1?"Move 1 entry":"Move "+count.toLocaleString()+" entries");
  const $=selector=>modal.querySelector(selector);
  const form=$("#form"),input=$("#moveQuery"),scroll=$("#moveScroll"),error=$("#error");
  const save=$("[type=submit]"),tree=$("#moveTree"),results=$("#moveResults");
  const heading=$("#modalTitle");
  heading.insertAdjacentHTML("afterend",`<p title="${E(description)}">${E(description)}</p>`);
  $(".modalhead").insertAdjacentHTML("afterbegin",`<span class="move-symbol" aria-hidden="true">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
      <path d="M21.5 11V8a2 2 0 0 0-2-2h-8L9.3 3.7a2 2 0 0 0-1.4-.6H4.3a2 2 0 0 0-2 2V18a2 2 0 0 0 2 2H12M12 15h10m-4-4 4 4-4 4"/>
    </svg></span>`);
  $(".modalfoot").insertAdjacentHTML("afterbegin",`<div class="move-destination"><small>Destination</small><div id="moveTrail" aria-live="polite"></div></div>`);
  save.insertAdjacentHTML("beforeend",I("arrow-right"));
  const trail=$("#moveTrail");

  function marked(text){
    if(!terms.length)return E(text);
    // Split before escaping so names and search terms never become markup.
    return text.split(highlight).map((part,i)=>i%2?`<mark>${E(part)}</mark>`:E(part)).join("");
  }
  function row(n,kind){
    const {id,name,parents,children}=n,branch=kind==="tree",open=expanded.has(id);
    const b=inv.binders[id],color=b?.iconColor||inv.palette[id%inv.palette.length]||"var(--muted)";
    const symbol=b?binderIcon(b.icon,parents.length?"folder":"book",b.iconColor):I("inbox");
    const twist=branch&&children.length?`<button type="button" class="plain move-toggle" data-expand="${id}"
      aria-expanded="${open}" aria-label="${open?"Collapse":"Expand"} ${E(name)}">${I(open?"chevron-down":"chevron-right")}</button>`:"";
    const path=!branch&&parents.length?`<small>${marked(parents.join(" / "))}</small>`:"";
    const last=kind==="recent"&&recent[0]===id;
    return `<div class="move-row${branch&&parents.length?" move-child":""}" style="--level:${branch?Math.min(parents.length,6):0}">
      ${twist}
      <button type="button" class="plain move-pick" data-move-id="${id}" title="${E(n.path)}"
          aria-label="${E(n.path)}" aria-pressed="${chosen===id}">
        <span class="move-glyph" style="color:${E(color)}">${symbol}</span>
        <span class="move-label"><span>${marked(name)}</span>${path}</span>
        ${last?"<span class=\"move-last\">Last used</span>":""}${I("check")}
      </button>
    </div>`;
  }
  function select(id){
    chosen=id;
    const n=places.get(id);
    error.textContent="";
    save.disabled=!n;
    trail.innerHTML=n?[...n.parents,n.name].map(s=>`<span>${E(s)}</span>`).join(I("chevron-right")):"No destination selected";
    trail.title=n?.path||"";
    for(const el of scroll.querySelectorAll(`[aria-pressed=true],[data-move-id="${id}"]`))
      el.setAttribute("aria-pressed",String(+el.dataset.moveId===id));
  }
  function browse(){
    const rows=[...places.values()].filter(n=>n.ancestors.every(id=>expanded.has(id)));
    tree.innerHTML=J(rows,n=>row(n,"tree"));
    $("#moveExpand").textContent=expanded.size?"Collapse all":"Expand all";
    visible=[...new Set([...recent,...rows.map(n=>n.id)])];
  }
  function search(){
    terms=inv.fold(input.value).match(/[\p{L}\p{N}]+/gu)||[];
    const searching=terms.length>0;
    $("#moveBrowse").hidden=searching;
    $("#moveRecent").hidden=searching||!recent.length;
    $("#moveMatches").hidden=!searching;
    $("#moveClear").hidden=!input.value;
    $(".move-search kbd").hidden=!!input.value;
    if(searching){
      // Only literal letters and numbers from the tokenization above reach the pattern.
      highlight=new RegExp("("+terms.join("|")+")","iu");
      const matches=[];
      for(const n of places.values()){
        if(!terms.every(word=>n.search.includes(word)))continue;
        const score=terms.reduce((s,w)=>s+(n.title===w?8:n.title.startsWith(w)?5:n.title.includes(w)?3:0),0);
        matches.push({n,score});
      }
      matches.sort((a,b)=>b.score-a.score);
      visible=matches.map(m=>m.n.id);
      $("#moveResultCount").textContent=matches.length+(matches.length===1?" match":" matches");
      results.innerHTML=J(matches,m=>row(m.n,"match"))||`<div class="move-empty">
        ${I("magnifying-glass")}<strong>No matching locations</strong>Try part of a folder or binder name.
        <button type="button" class="plain text" id="moveReset">Clear search</button></div>`;
      select(visible[0]);
    }else{
      results.replaceChildren();
      select(previous);
      browse();
    }
    scroll.scrollTop=0;
  }
  function clear(){
    input.value="";
    search();
    input.focus();
  }
  $("#moveRecents").innerHTML=J(recent,id=>row(places.get(id),"recent"));
  input.addEventListener("input",search);
  $("#moveClear").onclick=clear;
  scroll.addEventListener("click",event=>{
    const button=event.target.closest("button");
    if(!button)return;
    if(button.id==="moveReset")return clear();
    if(button.id==="moveExpand"){
      if(expanded.size)expanded.clear();
      else for(const n of folders)expanded.add(n.id);
      browse();
    }else if(button.hasAttribute("data-expand")){
      const id=+button.dataset.expand;
      if(expanded.has(id))expanded.delete(id);
      else expanded.add(id);
      browse();
      tree.querySelector(`[data-expand="${id}"]`).focus({preventScroll:true});
    }else if(button.hasAttribute("data-move-id")){
      previous=+button.dataset.moveId;
      select(previous);
    }
  });
  form.addEventListener("keydown",event=>{
    if(event.isComposing||event.altKey||event.ctrlKey||event.metaKey)return;
    if(event.key==="Escape"&&input.value){
      event.preventDefault();clear();return;
    }
    if(event.key==="/"&&event.target!==input){
      event.preventDefault();input.focus();input.select();return;
    }
    if(event.target!==input||!visible.length||!["ArrowDown","ArrowUp"].includes(event.key))return;
    event.preventDefault();
    const index=visible.indexOf(chosen)+(event.key==="ArrowDown"?1:-1);
    select(visible[Math.max(0,Math.min(index,visible.length-1))]);
    const list=terms.length?results:recent.includes(chosen)?$("#moveRecents"):tree;
    list.querySelector(`[data-move-id="${chosen}"]`)?.scrollIntoView({block:"nearest"});
  });
  form.addEventListener("submit",async event=>{
    event.preventDefault();
    event.stopPropagation();
    if(save.disabled||inv.busy||!places.has(chosen))return;
    const id=chosen,buttonLabel=save.innerHTML;
    error.textContent="";
    save.disabled=true;
    save.textContent="Moving…";
    form.querySelector(".inner").inert=true;
    try{
      await onMove(id);
      rememberMove(id,recent);
    }catch(err){
      error.textContent=err.message;
      save.innerHTML=buttonLabel;
      save.disabled=false;
      form.querySelector(".inner").inert=false;
    }
  });
  search();
  input.focus();
}
