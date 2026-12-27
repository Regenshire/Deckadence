(() => {
"use strict";
const $=sel=>document.querySelector(sel), cam=window.scannerCamera;
const base=location.pathname, saved="deckadence.phone.session";
let key="", live=false, video=false, active=false, last={}, shown=null, locked=true, photoFallback=false;
let sending=false, upload=null, waiting=0, timer, frames, session=0, toastTimer, statusVersion=0;
const requests=new Set();
let lastContact=0,slot=0;
function selectedPocket() {
  return last.page?.pockets.find(row=>row.slot===slot);
}
function displayPage(){
  const page=last.page;
  if(!selectedPocket()) slot=page?.pockets[0]?.slot||0;
  const area=$("#phonePockets");
  const key=JSON.stringify([page,last.one,slot,cam.binder]);
  if(area.dataset.key===key) return;
  area.dataset.key=key;
  area.replaceChildren();
  if(!cam.binder) return;
  if(page) {
    const list=document.createElement("div");
    list.className="phone-slots";
    for(const r of page.pockets) {
      const button=document.createElement("button");
      button.textContent=r.slot;
      button.title=r.name||"Card "+r.slot;
      button.dataset.state=page.marks.find(m=>m.slot===r.slot)?.state||"";
      button.setAttribute("aria-pressed",String(r.slot===slot));
      button.onclick=()=>{slot=r.slot;display(last);controls();};
      list.append(button);
    }
    area.append(list);
    const chosen=list.querySelector('[aria-pressed=true]');
    if(chosen) list.scrollLeft=chosen.offsetLeft-list.clientWidth/2;
    const row=selectedPocket();
    if(row?.duplicate && last.one) {
      const copy=document.createElement("button");
      copy.className="plain copy";
      copy.textContent=row.skipped?"Count this copy":"Skip this copy";
      copy.onclick=()=>change("include",null,{include:row.skipped});
      area.append(copy);
    }
  }
  const once=document.createElement("button");
  once.className="plain once";once.setAttribute("role","switch");
  once.setAttribute("aria-checked",String(!!last.one));
  once.innerHTML='Count each printing once<span class="switch-track"></span>';
  once.onclick=()=>change("unique",null,{one:!last.one});
  area.append(once);
}
const set=(sel,value)=>{$(sel).textContent=value;};
const nonce=()=>Array.from(crypto.getRandomValues(new Uint8Array(16)),v=>v.toString(16).padStart(2,"0")).join("");
function remember(value) {
  try {if(value) sessionStorage.setItem(saved,value);else sessionStorage.removeItem(saved);} catch {}
}
function toast(message) {
  clearTimeout(toastTimer);
  set("#feedback",message);
  toastTimer=setTimeout(()=>{if(!sending && active && !upload) set("#feedback",locked?"Waiting for the computer":"Ready for another card");},4000);
}
async function call(path,body={},headers={}) {
  const isBlob=body instanceof Blob;
  const controller=new AbortController();
  requests.add(controller);
  const timeout=setTimeout(()=>controller.abort(),path==="capture"?34000:6600);
  try {
    const res=await fetch(base+"/"+path,{method:"POST",cache:"no-store",signal:controller.signal,
      headers:{"X-Scan-Key":key,"Content-Type":isBlob?"image/jpeg":"application/json",...headers},
      body:isBlob?body:JSON.stringify(body)});
    if(res.status===204) return {};
    const data=await res.json().catch(()=>({}));
    if(!res.ok) {
      const error=Error(data.message||"Could not reach the scanner.");
      error.status=res.status;throw error;
    }
    return data;
  } finally {clearTimeout(timeout);requests.delete(controller);}
}
function cue(tone,icon,what,hint="") {
  $("#view").dataset.tone=tone;
  const glyph=document.createElement("i"), strong=document.createElement("strong");
  glyph.className="fa-solid fa-"+icon;strong.textContent=what;
  $("#cue").replaceChildren(glyph,strong);
  if(!sending && !upload) set("#feedback",hint==="Or use Space"?"Auto scan is off.":hint||what);
}
function controls(){
  const showing=video && cam.connected;
  const busy=locked || sending || !!upload || !!waiting || !!last.reading;
  $("#modeCard").disabled=$("#modeBinder").disabled=busy;
  $("#modeCard").setAttribute("aria-pressed",String(!cam.binder));
  $("#modeBinder").setAttribute("aria-pressed",String(!!cam.binder));

  $("#phonePockets").hidden=!cam.binder;
  for(const button of $("#phonePockets").querySelectorAll(".once,.copy")) button.disabled=busy;
  $("#stage").hidden=!showing;
  $(".camera-bar").hidden=cam.adjusting;
  $("#calibration").hidden=!cam.adjusting || !showing;
  $("#quality").hidden=$("#align").hidden=$("#rotate").hidden=$("#magnification").hidden=!cam.active || cam.adjusting;
  if(cam.binder) $("#align").hidden=true;
  $("#photoMode").hidden=showing;
  $("#switchMode").hidden=!live;
  set("#switchMode",video?"Take a photo":"Use live camera");
  set("#photoTitle",video?"Use the rear camera":photoFallback?"Use photo mode":"Take a card photo");
  set("#photoText",photoFallback?"This browser has no live camera access. Take a photo here or open the secure link in a camera-enabled browser.":video?"Allow camera access when prompted. The guide streams to your paired computer.":"Fill the frame with one card. Keep its name and the small number at the bottom in view.");
  if(cam.binder && !showing) {
    set("#photoTitle",video?"Use the rear camera":"Take a binder photo");
    set("#photoText",video?"Point at any group of cards and pause briefly.":"Photograph any part of the binder. Keep the cards you want fully visible.");
  }
  if(!$("#source .cut")) $("#source").innerHTML='<i class="fa-solid fa-camera-rotate"></i><span class="cut">Camera</span>';
  $("#pause").hidden=!video || !cam.active;
  $("#pause").setAttribute("aria-checked",String(cam.automatic));
  if(!$("#pause .switch-track")) $("#pause").innerHTML='<span class="switch-track"></span>Auto';
  $("#undoLast").disabled=busy || !last.seq;
  $("#leave").disabled=!!waiting || sending;
  set("#leave",waiting?"Syncing…":"Disconnect");
  $("#undoLast").title=cam.binder?"Undo page":"Undo last scan";
  $("#undoLast").setAttribute("aria-label",$("#undoLast").title);
  $("#undoLast").innerHTML='<i class="fa-solid fa-rotate-left"></i> Undo';
  $("#finishPick").disabled=$("#changeCard").disabled=$("#undoLast").disabled;
  $("#changeCard").hidden=!last.seq || (!!cam.binder && !selectedPocket());
  $("#next").disabled=busy || (showing && !cam.active) || cam.adjusting;
  $("#pause").disabled=sending || cam.adjusting;
  $("#switchMode").disabled=sending || !!upload;
  $("#retry").hidden=!upload || sending;
  const label=sending?"Sending…":last.reading?"Reading page…":waiting?"Saving…":!video?"Take photo":!showing?"Start camera":cam.actionLabel();
  set("#next",label);
}
function source() {
  const list=$("#sources");list.replaceChildren();
  for(const device of cam.devices) {
    const option=document.createElement("button");
    option.textContent=device.label||"Camera "+(list.childElementCount+1);
    option.onclick=()=>{cam.stop();cam.start(device.deviceId);};
    list.append(option);
  }
  $("#devices").showModal();
}
function display(record) {
  if(last.seq!==record?.seq) slot=0;
  if(video && record?.issue?.auto && record.issue.phoneSeq!==last.issue?.phoneSeq) {
    cam.retryPage(record.issue.reason==="empty"?1300:2200);
  }
  last=record||{};
  cam.setMultiple(!!last.multiple);
  if(cam.binder!==!!last.binder) {
    cam.setBinder(!!last.binder);
    clearPhoto();
  }
  displayPage();
  if(cam.binder) {
    cam.markCards(last.visible?last.page?.marks:[]);
    if(!sending && !locked && !upload) {
      const issue=last.issue?.reason;
      set("#feedback",issue==="empty"?"No cards found. Bring the whole card into view.":issue==="error"?"Couldn’t read this view. Scan again.":
        last.reading?"Reading cards…":last.visible?"Move to the next cards.":"Show cards and pause briefly.");
    }
  }
  const total=last.qty||0;
  set("#count",total+" "+(total===1?"card":"cards"));
  set("#phoneBatchValue",last.batchValue?"Batch value "+last.batchValue:"");
  set("#phoneWishValue",last.wishValue?"Wish list "+last.wishValue:"");
  $("#phoneEach").classList.toggle("wish-price",!!last.wanted);
  $("#phoneEach").hidden=!last.each;
  $("#phoneEach").dataset.tier=last.tier||0;
  set("#phoneEach",last.each?last.vendor+" · "+last.each+" each":"");
  set("#resultLabel",last.seq?(last.ready?"Ready in batch":"Photo saved"):"Last scan");
  set("#cardName",last.name||(last.seq?"No match":"No phone scans yet"));
  set("#edition",last.name?last.code+" · #"+last.no:(last.seq?"Use Change card on your computer.":"Cards appear on your computer."));
  $("#finishPick").hidden=!last.seq || !last.name;
  if($("#changeDialog").open && editSeq!==last.seq) $("#changeDialog").close();
  const selected=selectedPocket();
  if(cam.binder) {
    const page=last.page;
    set("#resultLabel",page?(last.issue?"Last page · ":"Page "+page.number+" · ")+page.text:"Binder Scan");
    set("#cardName",selected?(slot+". "+(selected.name||({empty:"Empty pocket",working:"Identifying…"})[page.marks.find(m=>m.slot===slot)?.state]||"Choose card")):"Ready for a page");
    set("#edition",selected?.name?selected.code+" #"+selected.no+(selected.skipped?" · Skipped":""):page?"Select a card to edit.":"Show any part of your binder.");
    $("#finishPick").hidden=!selected?.name;
  }
  const foil=$("#finishPick option[value=Foil]"), label=selected?.foilLabel||last.foilLabel||"Foil";
  if(foil.textContent!==label) foil.textContent=label;
  if(document.activeElement!==$("#finishPick")) $("#finishPick").value=selected?.finish||last.finish||"Regular";
}
function connection(message,warn=false){
  set("#connection",message);
  $("#connection").classList.toggle("warn",warn);
}
function clearPhoto() {
  if(shown) URL.revokeObjectURL(shown);
  shown=null;
  $("#photo").removeAttribute("src");
  $("#photo").hidden=true;
  $("#photoStart").hidden=false;
  $("#file").value="";
}
function end(message,keepPairing=false) {
  const discarded=!!upload;
  session++;active=false;key="";waiting=0;locked=true;
  if(!keepPairing) remember("");
  for(const controller of requests) controller.abort();
  upload=null;
  clearTimeout(timer);clearTimeout(frames);clearTimeout(toastTimer);
  cam.stop();clearPhoto();video=false;
  if($("#changeDialog").open) $("#changeDialog").close();
  $("#login").hidden=false;$("#session").hidden=true;$("#leave").hidden=true;
  if($("#pin")) $("#pin").value="";
  set("#loginError",message+(discarded?" The pending photo was cleared.":""));
}
let beat=0;
function checkDelivery() {
  clearTimeout(timer);
  const id=session;
  beat++;
  timer=setTimeout(()=>heartbeat(id),80);
}
async function heartbeat(id) {
  if(id!==session || !active) return;
  const token=++beat;
  try {
    const before=statusVersion;
    const data=await call("state");
    if(id!==session || token!==beat) return;
    lastContact=Date.now();
    if(before===statusVersion) {
      if(waiting && !data.waiting) waiting=0;
      const was=locked;
      locked=!data.online || !!data.latest?.paused;
      connection(!data.online?"Reconnecting…":locked?"Paused on computer":video?"Live camera · Paired":"Photo mode · Paired",locked);
      if(!data.waiting) display(data.latest);
      if(locked!==was) {
        cam.pause(locked || document.hidden);
        if(locked) set("#feedback","Return to the scanner on your computer.");
        else if(!upload) set("#feedback",video && cam.active?(cam.binder?"Hold the page steady":"Hold a card still"):"Ready");
      }
      controls();
    }
  } catch(error) {
    if(id!==session || token!==beat) return;
    if([403,410].includes(error.status)) return end("Pairing ended. Connect again on your computer.");
    // Match the server's two-minute idle limit if the listener went away.
    if(Date.now()-lastContact>=120000) return end("Connection expired. Pair again on the computer.");
    locked=true;cam.pause(true);connection("Reconnecting…",true);controls();
  }
  if(active && id===session && token===beat) timer=setTimeout(()=>heartbeat(id),waiting?100:last.reading?150:700);
}
function preview(id) {
  async function tick() {
    if(id!==session || !active) return;
    if(video && cam.active && canScan() && !sending) {
      try {
        const small=await cam.preview();
        if(small && id===session && video) await call("preview",small);
      } catch { /* The heartbeat reports disconnects. Redundant frames can drop. */ }
    }
    if(id===session) frames=setTimeout(tick,340);
  }
  tick();
}
async function start(peer,resuming=false) {
  key=peer;remember(key);
  const id=++session;
  try {
    const data=await call("state");
    if(id!==session) return;
    lastContact=Date.now();
    active=true;live=!!data.live && isSecureContext && !!navigator.mediaDevices?.getUserMedia;
    photoFallback=!!data.live && !live;
    video=live;locked=!data.online || !!data.latest?.paused;
    $("#login").hidden=true;$("#session").hidden=false;$("#leave").hidden=false;
    display(data.latest);
    set("#feedback",upload?"Retry your unsent photo.":live?"Tap Start camera to begin.":"Take a photo to begin.");
    controls();heartbeat(id);preview(id);
  } catch(e) {end(resuming?"Connect with a new code.":e.message);}
}
function canScan(){return active && video && !locked && !document.hidden && !$("#devices").open && !$("#changeDialog").open;}
function delay(ms){return new Promise(resolve=>setTimeout(resolve,ms));}
async function send(item) {
  if(!active || sending || !item) return {};
  const id=session;
  upload=item;sending=true;controls();
  set("#feedback","Reading on your computer…");
  try {
    for(let attempt=0;attempt<4;attempt++) {
      if(id!==session) return {};
      try {
        const response=await call("capture",item.photo,{"X-Capture-ID":item.id,
          ...(item.binder?{"X-Binder":"1"}:{}),
          "X-Auto":item.auto?"1":"0","X-Held":item.held?"1":"0"});
        if(id!==session) return {};
        upload=null;statusVersion++;
        waiting=response.seq||0;
        if(waiting) checkDelivery();
        if(response.page) {
          cue("wait","spinner fa-spin","Page sent");
          set("#feedback","Reading cards on your computer…");
          return response;
        }
        if(video && !item.auto) cue(response.name?"good":"warn",response.name?"circle-check":"camera",response.name?"Scanned":"Photo saved");
        if(!video || !item.auto) set("#feedback",response.name?"Scanned · "+response.name:"Photo sent. Check it on your computer.");
        if(response.unavailable) set("#feedback","Reader offline. Photo sent to your computer.");
        return response;
      } catch(e) {
        if(id!==session) return {};
        if([403,410].includes(e.status)){end("Reconnect on the computer.");return {};}
        if([400,413,415].includes(e.status)) {upload=null;toast(e.message);return {error:true};}
        if(attempt===3 || e.status===503) {
          if(item.auto && e.status===503) upload=null;
          set("#feedback",upload?"Photo kept on this phone. Tap Retry.":"Reader unavailable. Use Scan card for a photo.");
          return {error:true};
        }
        set("#feedback","Reconnecting… Keeping this photo.");
        await delay(650*(attempt+1));
      }
    }
  } finally {
    sending=false;controls();
  }
}
function capture(url,photo){
  URL.revokeObjectURL(url);
  return send({id:nonce(),photo,auto:false});
}
function recognize(photo,token){
  return send({id:nonce(),photo,auto:true,held:!!token.lastName});
}
// Keep all four edges visible while framing a card on a stand.
$("#stage").after($("#calibration"));
cam.init({$,phone:true,canWatch:()=>!upload && !waiting && !sending && !last.reading,toast,source,cue,controls,capture,recognize,canScan,
  readPage:(photo,auto)=>send({id:nonce(),photo,binder:true,auto})});
$("#guide").addEventListener("click",event=>{
  const card=event.target.closest("[data-slot]");
  if(card && !cam.adjusting && $("#lens").hidden) {
    slot=Number(card.dataset.slot);
    display(last);controls();
  }
});
$("#modeCard").onclick=()=>change("mode",null,{binder:false});
$("#modeBinder").onclick=()=>change("mode",null,{binder:true});

async function filePhoto(file) {
  if(!file || !active || upload) return;
  const id=session;
  const src=URL.createObjectURL(file), image=new Image();
  try {
    image.src=src;
    await image.decode();
    if(id!==session) return;
    const scale=Math.min(1,(cam.binder?3840:2880)/Math.max(image.naturalWidth,image.naturalHeight),
      Math.sqrt(11990000/(image.naturalWidth*image.naturalHeight)));
    const canvas=document.createElement("canvas");
    canvas.width=Math.max(1,Math.round(image.naturalWidth*scale));canvas.height=Math.max(1,Math.round(image.naturalHeight*scale));
    canvas.getContext("2d",{alpha:false}).drawImage(image,0,0,canvas.width,canvas.height);
    const photo=await new Promise(resolve=>canvas.toBlob(resolve,"image/jpeg",.94));
    canvas.width=canvas.height=1;
    if(!photo || id!==session) throw Error();
    if(shown) URL.revokeObjectURL(shown);
    shown=URL.createObjectURL(photo);
    $("#photo").src=shown;$("#photo").hidden=false;$("#photoStart").hidden=true;
    await send({id:nonce(),photo,auto:false,binder:cam.binder});
  } catch {toast("Could not open that photo. Try a JPEG or PNG.");}
  finally {URL.revokeObjectURL(src);$("#file").value="";}
}
$("#file").onchange=e=>filePhoto(e.target.files[0]);
$("#retry").onclick=()=>{if(upload)send(upload);};
$("#switchMode").onclick=()=>{
  cam.stop();video=!video;
  clearPhoto();controls();
  set("#feedback",video?"Tap Start camera.":"Tap Take photo.");
};
$("#next").onclick=()=>{if(video) cam.action();else $("#file").click();};
$("#pause").onclick=()=>cam.setAutomatic(!cam.automatic);
for(const [key,fn] of Object.entries({source,lens:()=>cam.lens.toggle(),closer:()=>cam.lens.zoom(1),
    wider:()=>cam.lens.zoom(-1),one:()=>cam.lens.zoom(0),rotate:()=>cam.rotate(),
    align:()=>cam.align(true),aligned:()=>cam.align(false),center:()=>cam.center()})) {
  for(const button of document.querySelectorAll('[data-act="'+key+'"]')) button.onclick=fn;
}
let editSeq, searchVersion=0, typeTimer;
async function search() {
  clearTimeout(typeTimer);
  const n=++searchVersion, q=$("#query").value.trim();
  $("#matches").replaceChildren();
  if(q.length<2) {set("#searchInfo","Enter at least two characters.");return;}
  set("#searchInfo","Searching the card library…");
  try {
    const cards=await call("search",{q,seq:editSeq});
    if(n!==searchVersion || editSeq!==last.seq) return;
    set("#searchInfo",cards.length?"Tap a printing to replace this scan.":"No cards found.");
    for(const item of cards) {
      const choice=document.createElement("button");
      const title=document.createElement("strong"), line=document.createElement("span");
      title.textContent=item.name;
      line.textContent=item.code+" #"+item.no+" · "+(item.set||"");
      choice.append(title,line);
      choice.onclick=async()=>{
        if(editSeq!==last.seq || n!==searchVersion) return;
        await change("replace",item.uid);
        $("#changeDialog").close();
      };
      $("#matches").append(choice);
    }
  } catch(error) {if(n===searchVersion) set("#searchInfo",error.status===429?"Tap Search to try again.":error.message);}
}
$("#changeCard").onclick=()=>{
  editSeq=last.seq;
  $("#query").value=selectedPocket()?.name||last.name||"";
  $("#changeDialog").showModal();
  $("#query").focus();$("#query").select();
  if($("#query").value) search();else set("#searchInfo","Enter the card name to search.");
};
$("#query").oninput=()=>{clearTimeout(typeTimer);searchVersion++;typeTimer=setTimeout(search,350);};
$("#searchForm").onsubmit=e=>{e.preventDefault();search();};
$("#cancelEdit").onclick=()=>$("#changeDialog").close();
$("#changeDialog").onclose=()=>{searchVersion++;clearTimeout(typeTimer);$("#matches").replaceChildren();};
async function change(kind,uid,extra={}) {
  if((!last.seq && kind!=="mode" && kind!=="unique") || waiting || last.reading) return;
  const id=session;
  statusVersion++;beat++;clearTimeout(timer);
  waiting=last.seq||-1;controls();
  try {
    await call("action",{kind,uid,slot,...extra,seq:last.seq,finish:$("#finishPick").value});
    if(id!==session || !active) return;
    if(kind==="undo") clearPhoto();
    if(["undo","replace","finish"].includes(kind)) toast(kind==="undo"?"Removed last scan":kind==="replace"?"Card changed":"Finish updated");
  } catch {
    if(id!==session || !active) return;
    waiting=0;controls();toast("The scan changed. Check the desktop batch.");
  } finally {
    if(id===session && active) checkDelivery();
  }
}
$("#undoLast").onclick=()=>change("undo");
$("#finishPick").onchange=()=>change("finish");
$("#leave").onclick=async()=>{
  if(waiting || sending) return;
  if(upload && !window.confirm("This photo has not reached the computer. Discard it and disconnect?")) return;
  upload=null;
  clearTimeout(timer);clearTimeout(frames);cam.stop();clearPhoto();
  try {await call("leave");} catch {}
  end("Disconnected. Your batch stays on the computer.");
};
document.addEventListener("visibilitychange",()=>{cam.pause(document.hidden||locked);});
window.addEventListener("pagehide",()=>end("",true));
window.addEventListener("pageshow",e=>{
  if(!e.persisted) return;
  let peer="";
  try {peer=sessionStorage.getItem(saved);}catch{}
  if(peer) start(peer,true);
});
window.addEventListener("beforeunload",e=>{if(upload){e.preventDefault();e.returnValue=true;}});
const code=location.hash.slice(1);
if(location.hash) history.replaceState(null,"",location.pathname);
// The regular phone page is reachable before the live camera certificate is trusted.
if(location.protocol==="http:") {
  $("#login").insertAdjacentHTML("beforeend",`<div class="certificate-help">
    <span>How to trust the live camera certificate</span>
    <a href="/static/scanner/certificate.html#iphone" target="_blank" rel="noopener noreferrer">iPhone guide <i class="fa-solid fa-arrow-up-right-from-square" aria-hidden="true"></i></a>
    <a href="/static/scanner/certificate.html#android" target="_blank" rel="noopener noreferrer">Android guide <i class="fa-solid fa-arrow-up-right-from-square" aria-hidden="true"></i></a>
  </div>`);
}
const form=$("#join");
if(form) form.onsubmit=async e=>{
  e.preventDefault();
  const value=$("#pin").value.replace(/\s/g,"");
  if(!/^\d{8}$/.test(value)) return set("#loginError","Enter the eight digits shown on the computer.");
  $("#pair").disabled=true;
  try {
    const result=await call("join",{code:value});
    await start(result.key);
  } catch(error){set("#loginError",error.status===409?"A phone is already connected. Disconnect it first.":error.message);}
  finally {$("#pair").disabled=false;}
};
let resume="";
try {resume=sessionStorage.getItem(saved);}catch{}
if(form && /^\d{8}$/.test(code)) {$("#pin").value=code;form.requestSubmit();}
else if(resume) start(resume,true);
})();
