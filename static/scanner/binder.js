"use strict";
// Each capture can cover a whole page or just a few new cards.
window.createBinderScan = function({$,base,cam,batch,printingKey,makeRow,releasePhoto,queuePhoto,applyRead,draw,entry,edit,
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
  // Derive improvements from rows still present. Undoing the clearer page
  // restores the old result and never overwrites a manual correction.
  const better=new Map();
  const prior=new Map(batch.map(row=>[row.id,row]));
  for(const r of batch) {
    if(!r.page) continue;
    if(r.autoFinish && r.initialFinish && !r.manualFinish && !r.edited) r.finish=r.initialFinish;
    const newer=better.get(r.id);
    if(r.overlapId && !r.edited) {
      if(r.state==="ready" && r.card) {
        const same=newer && printingKey(r.card)===printingKey(newer.card);
        better.set(r.overlapId,same && !r.detectedFinish && !r.manualFinish ? newer : r);
      } else if(newer && r.state==="review") better.set(r.overlapId,newer);
    }
  }
  for(const r of batch) if(!r.page && r.card) seen.set(printingKey(r.card),r);
  for(let i=batch.length-1;i>=0;i--) {
    const r=batch[i];
    if(!r.page) continue;
    const key=printingKey(r.card);
    const first=key && seen.get(key);
    r.skipped=!!(first && one && r.includeUid!==key);
    r.duplicate=first?.page?"page "+first.page.number+", card "+first.slot:first?"a single-card scan":"";
    if(key && !first) seen.set(key,r);
    const earlier=prior.get(r.overlapId);
    if(one && !r.card && r.evidence==="title_only" && earlier?.state==="ready" &&
       earlier.card?.name && earlier.card.name===r.candidates[0]?.name) {
      r.skipped=true;
      r.duplicate="page "+earlier.page.number+", card "+earlier.slot;
    }
    const newer=better.get(r.id);
    if(!one || !newer || r.edited || r.manualFinish || r.includeUid) continue;
    if(!r.card && r.state==="review") {
      r.skipped=true;
      r.duplicate="page "+newer.page.number+", card "+newer.slot;
    } else if(key && key===printingKey(newer.card) && r.autoFinish &&
              !r.detectedFinish && newer.detectedFinish && !newer.manualFinish && !newer.finishWarning) {
      r.finish=newer.detectedFinish;
    }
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
  for(const row of batch) if(row.page) {
    delete row.signature;
    delete row.tracking;
    delete row.reading;
    delete row.overlapId;
  }
  cam.markCards();
}
function restore(saved) {
  number=Math.max(0,...pages().map(p=>p.number));
  one=saved.one!==false;
  markDuplicates();
}
function complete() {
  pageIssue=null;
  if(!latest()) {
    visiblePage=null;number=0;viewing=0;whole=false;
    if(cam.binder) cue("good","circle-check","Batch added","Move to the next group of cards.");
  }
}

// Link a card to the previous view only when its appearance is distinctive
// and at least one other card moved with it. An identical crop is sufficient
// on its own. Set codes and collector numbers still determine duplicates.
function fingerprint(card) {
  if(!card.tracking?.luma) return null;
  const bytes=atob(card.tracking.luma);
  const values=new Float32Array(26*36);
  let sum=0,n=0,norm=0;
  for(let y=4;y<40;y++) for(let x=3;x<29;x++) {
    const v=bytes.charCodeAt(32*y+x);
    values[n++]=v;sum+=v;
  }
  for(let i=0;i<n;i++) {values[i]-=sum/n;norm+=values[i]**2;}
  if(norm<n*100) return null;
  const scale=1/Math.sqrt(norm);
  for(let i=0;i<n;i++) values[i]*=scale;
  return values;
}
function similarity(a,b) {
  if(!a || !b) return 0;
  let score=0;
  for(let i=0;i<a.length;i++) score+=a[i]*b[i];
  return score;
}
// Express another card's center in this card's local axes. The distances
// stay comparable while panning, rotating or moving the phone closer.
function offset(card,other) {
  const [a,b,,d]=card.points;
  const [x,y]=other.points.reduce(([x,y],[u,v],i)=>
    [x+(u-card.points[i][0])/4,y+(v-card.points[i][1])/4],[0,0]);
  const bx=b[0]-a[0],by=b[1]-a[1],dx=d[0]-a[0],dy=d[1]-a[1];
  const det=bx*dy-by*dx;
  return [(x*dy-y*dx)/det,(y*bx-x*by)/det];
}
function overlap(rows,cards) {
  const links=new Map();
  if(!rows.length) return links;
  const before=rows.map(fingerprint);
  const pairs=[];
  for(const card of cards) {
    const sample=fingerprint(card);
    const matches=rows.map((row,i)=>({row,score:card.signature===row.signature?1:similarity(sample,before[i])}))
      .sort((a,b)=>b.score-a.score);
    const best=matches[0];
    if(best.score<.92 || best.score-(matches[1]?.score||0)<.05) continue;
    pairs.push({...best,card});
  }
  const distinct=pairs.filter(p=>!pairs.some(q=>p!==q && p.row===q.row));
  for(const p of distinct) {
    const exact=p.row.signature===p.card.signature;
    const aligned=distinct.some(q=>{
      if(q===p) return false;
      const [x,y]=offset(p.row,q.row),[u,v]=offset(p.card,q.card);
      return Math.hypot(x-u,y-v)<.22;
    });
    if(exact || aligned) links.set(p.card,{...p,exact});
  }
  return links;
}
function reusable(link) {
  const {row,card,score,exact}=link;
  if(row.edited || row.manualFinish || row.state!=="ready" || !row.card || row.repeat) return false;
  if(exact) return true;
  // A fresh angle can uncover the foil star, even without sharper artwork.
  if(row.autoFinish && !row.detectedFinish && !row.card.implicitFinish) return false;
  // Never transfer an ambiguous printing or a learned correction by
  // appearance. A sharper view gets another chance at the footer.
  return score>.985 && row.evidence==="printing" && row.candidates.length===1 &&
    card.tracking.width<=row.tracking.width*1.08 && card.tracking.detail<=row.tracking.detail*1.08;
}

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
    const links=!repeat && last && last.phoneBatch===phone.phoneBatch ? overlap(existing,cards) : new Map();
    const page=repeat?last:{number:++number};
    Object.assign(page,phone,{ratio});
    visiblePage=page;
    whole=false;viewing=0;entries.scrollTop=0;
    for(const [i,card] of cards.entries()) {
      const row=repeat?existing[i]:makeRow("");
      Object.assign(row,{points:card.points,signature:card.signature,tracking:card.tracking});
      if(repeat && (row.edited || row.state==="ready" || row.state==="working")) continue;
      if(repeat) releasePhoto(row);else batch.unshift(row);
      const blob=photoBlob(card.jpeg);
      Object.assign(row,{crop:URL.createObjectURL(blob),state:"working",page,slot:i+1,reason:""});
      const link=links.get(card);
      if(link) row.overlapId=link.row.id;
      if(one && link && link.row.reading && reusable(link)) applyRead(row,link.row.reading);
      else queuePhoto(row,blob);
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
return {restore,markDuplicates,counted,ready,included,mode,render,clear,complete,undoPage,latest,busy,capture,summary,marks,rowsFor,
  get pageIssue(){return pageIssue;},get visiblePage(){return visiblePage;},get one(){return one;},get cutting(){return cutting;}};
};
