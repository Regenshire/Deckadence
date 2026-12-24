"use strict";
// Each capture can cover a whole page or just a few new cards.
window.createBinderScan = function({$,base,cam,batch,printingKey,makeRow,releasePhoto,queuePhoto,draw,entry,edit,
                                    cue,toast,controls,active}) {
const panel=$("#binderResults"), entries=$("#pageEntries"), picker=$("#pagePicker");
let pageIssue=null;
let one=true,whole=false,viewing=0,number=0,epoch=0,cutting=false,controller,visiblePage=null;
const pages=()=>Array.from(new Set(batch.map(r=>r.page).filter(Boolean))).reverse();
const latest=()=>batch.find(r=>r.page)?.page;
const rowsFor=page=>batch.filter(r=>r.page===page).reverse();
const busy=()=>cutting||batch.some(r=>r.page && r.state==="working");
const included=r=>!r.skipped && r.state!=="empty";
const counted=()=>batch.filter(included);
const ready=()=>batch.filter(r=>included(r) && r.state==="ready");
const state=r=>r.skipped?"duplicate":r.state;
function markDuplicates() {
  // Single-card captures are deliberate. Binder pages deduplicate by printing
  // in capture order, regardless of reader completion, price or finish.
  const seen=new Map();
  for(const r of batch) if(!r.page && r.card) seen.set(printingKey(r.card),r);
  for(let i=batch.length-1;i>=0;i--) {
    const r=batch[i];
    if(!r.page) continue;
    const key=printingKey(r.card);
    const first=key && seen.get(key);
    r.skipped=!!(first && one && r.includeUid!==key);
    r.duplicate=first?.page?"page "+first.page.number+", card "+first.slot:first?"a single-card scan":"";
    if(key && !first) seen.set(key,r);
  }
}
function mode(enabled) {
  pageIssue=null;
  $("#modeCard").setAttribute("aria-pressed",String(!enabled));
  $("#modeBinder").setAttribute("aria-pressed",String(enabled));
  $("#popup").classList.toggle("binder-mode",enabled);
  panel.hidden=!enabled;
  visiblePage=null;
  whole=false;viewing=0;
  cam.setBinder(enabled);
  draw();
}
$("#modeCard").onclick=()=>mode(false);
$("#modeBinder").onclick=()=>mode(true);
$("#uniquePrinting").onclick=()=>{
  one=!one;
  for(const r of batch) delete r.includeUid;
  draw();
};
function choose(all,number=0) {
  whole=all;viewing=number;entries.scrollTop=0;draw();
  if(matchMedia("(max-width:780px)").matches) panel.scrollIntoView({block:"start"});
}
$("#pageTab").onclick=()=>choose(false);
$("#batchTab").onclick=()=>choose(true);
picker.onchange=()=>choose(false,+picker.value);

function marks(page) {
  if(!page) return [];
  return rowsFor(page).map(r=>({slot:r.slot,state:state(r),points:r.points}));
}
function summary(page) {
  const items=rowsFor(page), n=s=>items.filter(r=>state(r)===s).length;
  const added=items.filter(r=>state(r)==="ready").reduce((a,r)=>a+r.qty,0);
  const pending=n("working"), skipped=n("duplicate"), unresolved=n("review");
  return {added,pending,skipped,unresolved,
    text:[added+(added===1?" card":" cards")+" added",skipped && skipped+" skipped",
      unresolved && unresolved+" to review",pending && pending+" remaining"].filter(Boolean).join(" · ")};
}
function render() {
  const disabled=busy();
  $("#modeBinder").disabled=$("#modeCard").disabled=disabled;
  if(!cam.binder) return;
  const all=pages(), last=all.at(-1), page=all.find(p=>p.number===viewing)||last;
  const items=page?rowsFor(page):[], kept=counted();
  $("#uniquePrinting").setAttribute("aria-checked",String(one));
  $("#pageTab").setAttribute("aria-pressed",String(!whole));
  $("#batchTab").setAttribute("aria-pressed",String(whole));
  $("#pageTab").textContent=page!==last?"Page "+page.number:"This page";
  $("#batchTab").textContent="Batch ("+ready().reduce((n,r)=>n+r.qty,0)+")";
  picker.hidden=all.length<2;
  picker.innerHTML=all.map(p=>'<option value="'+p.number+'">Page '+p.number+'</option>').join("");
  if(page) picker.value=page.number;
  const scroll=entries.scrollTop;
  const content=whole?kept:items;
  entries.innerHTML=content.map(r=>{
    if(!r.page) return entry(r);
    const badge='<span class="slot">'+(whole?r.page.number+"·":"")+r.slot+'</span>';
    if(r.state==="empty") return '<button class="entry vacant" data-act="edit" data-id="'+r.id+'">'+badge+'Empty pocket <span>Choose card</span></button>';
    return entry(r,true,badge,state(r));
  }).join("") || '<p class="empty-msg">'+(whole?"No cards in this batch yet.":"Show any part of your binder. Pause briefly over the cards, then move on.")+'</p>';
  entries.scrollTop=scroll;
  const colors=last && visiblePage===last ? marks(last) : [];
  if(!$("#camera").classList.contains("from-phone")) cam.markCards(colors);
  const feed=$(".phone-feed");
  if(feed) {
    feed.style.setProperty("--ratio",last?.ratio||1);
    cam.markCards(colors,feed);
  }
  if(!page || cutting || (!whole && !viewing && !visiblePage)) return;
  const stats=summary(page);
  const label="Page "+page.number;
  if(stats.pending) cue("wait","spinner fa-spin","Reading "+label.toLowerCase()+"…",stats.text);
  else if(items.every(r=>r.state==="empty")) cue("warn","camera","No cards found","Move a little closer and scan again.");
  else cue("good","circle-check",label+" scanned",stats.text);
}
$("#guide").addEventListener("click",event=>{
  const cell=event.target.closest(".pockets span");
  if(!cell || cam.adjusting || !$("#lens").hidden) return;
  const page=latest();
  if(page) edit(rowsFor(page).find(r=>r.slot===+cell.dataset.slot));
});
function undoPage(page) {
  pageIssue=null;
  for(let i=batch.length-1;i>=0;i--) if(batch[i].page===page) releasePhoto(batch.splice(i,1)[0]);
  viewing=0;
  visiblePage=null;
  if(!latest()) number=0;
  cue("","table-cells","Page removed","Move on or press Scan page.");
  draw();toast("Removed page "+page.number);
}
function clear() {
  pageIssue=null;
  visiblePage=null;
  epoch++;cutting=false;controller?.abort();controller=null;
  entries.replaceChildren();
  for(const row of batch) if(row.page) delete row.signature;
  cam.markCards();
}
function complete() {
  pageIssue=null;
  if(!latest()) {
    visiblePage=null;number=0;viewing=0;whole=false;
    if(cam.binder) cue("good","circle-check","Batch added","Move to the next group of cards.");
  }
}

// Only reuse byte-identical crops. Even very similar artwork can have a
// different collector number, so new views still go through the reader.
function sameView(rows,cards) {
  return rows.length===cards.length && rows.every((r,i)=>r.signature===cards[i].signature);
}
// A cropped section of the next card can look like a small sideways
// rectangle. Reject that proposal only if it ends at the frame boundary
// and is much smaller than the other visible cards.
function completeCards(cards) {
  const area=({points})=>Math.abs(points.reduce((sum,[x,y],i)=>{
    const [u,v]=points[(i+1)%4];
    return sum+x*v-y*u;
  },0))/2;
  const largest=Math.max(0,...cards.map(area));
  return cards.filter(card=>{
    if(area(card)>.57*largest) return true;
    return !card.points.some((corner,i)=>corner.some((v,axis)=>{
      const next=card.points[(i+1)%4][axis];
      return Math.max(v,next)<.007 || Math.min(v,next)>.993;
    }));
  });
}
function photoBlob(encoded) {
  const data=atob(encoded),bytes=new Uint8Array(data.length);
  for(let i=0;i<data.length;i++) bytes[i]=data.charCodeAt(i);
  return new Blob([bytes],{type:"image/jpeg"});
}
async function capture(photo,auto,phone={}) {
  if(cutting || !active()) return {error:true};
  const id=epoch;
  const valid=()=>id===epoch && active();
  cutting=true;visiblePage=null;pageIssue=null;controls();
  $("#finish").disabled=true;
  $("#modeBinder").disabled=$("#modeCard").disabled=true;
  cue("wait","spinner fa-spin","Finding cards…");
  controller=new AbortController();
  const request=controller;
  const timeout=setTimeout(()=>request.abort(),15000);
  try {
    const reply=await fetch(base+"/binder",{method:"POST",headers:{"Content-Type":"image/jpeg"},body:photo,signal:controller.signal});
    if(!reply.ok) throw Error("Cannot detect cards");
    const {cards:proposals,ratio}=await reply.json();
    const cards=completeCards(proposals);
    if(!valid()) return;
    if(!cards.length) {
      pageIssue={...phone,auto,reason:"empty"};
      cam.markCards();
      cue("","expand","Looking for cards","Bring complete cards into view and pause briefly.");
      return {empty:true};
    }
    const last=latest(),existing=last?rowsFor(last):[];
    const repeat=sameView(existing,cards);
    const page=repeat?last:{number:++number};
    Object.assign(page,phone,{ratio});
    visiblePage=page;
    whole=false;viewing=0;entries.scrollTop=0;
    for(const [i,card] of cards.entries()) {
      const row=repeat?existing[i]:makeRow("");
      Object.assign(row,{points:card.points,signature:card.signature});
      if(repeat && (row.edited || row.state==="ready" || row.state==="working")) continue;
      if(repeat) releasePhoto(row);else batch.unshift(row);
      const blob=photoBlob(card.jpeg);
      Object.assign(row,{crop:URL.createObjectURL(blob),state:"working",page,slot:i+1,reason:""});
      queuePhoto(row,blob);
    }
    if(repeat && !auto) toast("Already scanned");
    return {name:"Page "+page.number};
  } catch {
    if(valid()) {
      pageIssue={...phone,auto,reason:"error"};
      cam.markCards();
      cue("warn","triangle-exclamation","Couldn’t read this view","Try scanning again.");
    }
    return {error:true};
  } finally {
    clearTimeout(timeout);
    if(valid()) {cutting=false;controller=null;draw();}
  }
}
return {markDuplicates,counted,ready,included,mode,render,clear,complete,undoPage,latest,busy,capture,summary,marks,rowsFor,
  get pageIssue(){return pageIssue;},get visiblePage(){return visiblePage;},get one(){return one;},get cutting(){return cutting;}};
};
