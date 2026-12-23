(() => {
"use strict";
const $=sel=>document.querySelector(sel), cam=window.scannerCamera;
const base=location.pathname, saved="deckadence.phone.session";
let key="", live=false, video=false, active=false, last={}, shown=null, locked=true, photoFallback=false;
let sending=false, upload=null, waiting=0, timer, frames, session=0, toastTimer, statusVersion=0;
const requests=new Set();
let lastContact=0;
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
  $("#stage").hidden=!showing;
  $(".camera-bar").hidden=cam.adjusting;
  $("#calibration").hidden=!cam.adjusting || !showing;
  $("#quality").hidden=$("#align").hidden=$("#rotate").hidden=$("#magnification").hidden=!cam.active || cam.adjusting;
  $("#photoMode").hidden=showing;
  $("#switchMode").hidden=!live;
  set("#switchMode",video?"Take a photo":"Use live camera");
  set("#photoTitle",video?"Use the rear camera":photoFallback?"Use photo mode":"Take a card photo");
  set("#photoText",photoFallback?"This browser has no live camera access. Take a photo here or open the secure link in a camera-enabled browser.":video?"Allow camera access when prompted. The guide streams to your paired computer.":"Fill the frame with one card. Keep its name and the small number at the bottom in view.");
  if(!$("#source .cut")) $("#source").innerHTML='<i class="fa-solid fa-camera-rotate"></i><span class="cut">Camera</span>';
  $("#pause").hidden=!video || !cam.active;
  $("#pause").setAttribute("aria-checked",String(cam.automatic));
  if(!$("#pause .switch-track")) $("#pause").innerHTML='<span class="switch-track"></span>Auto';
  $("#undoLast").disabled=locked || sending || !!waiting || !last.seq;
  $("#leave").disabled=!!waiting || sending;
  set("#leave",waiting?"Syncing…":"Disconnect");
  if(!$("#undoLast i")) $("#undoLast").innerHTML='<i class="fa-solid fa-rotate-left"></i> Undo';
  $("#finishPick").disabled=$("#changeCard").disabled=$("#undoLast").disabled;
  $("#changeCard").hidden=!last.seq;
  $("#next").disabled=locked || sending || !!upload || !!waiting || (showing && !cam.active) || cam.adjusting;
  $("#pause").disabled=sending || cam.adjusting;
  $("#switchMode").disabled=sending || !!upload;
  $("#retry").hidden=!upload || sending;
  const label=sending?"Sending…":waiting?"Saving…":!video?"Take photo":!showing?"Start camera":cam.actionLabel();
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
  last=record||{};
  const total=last.qty||0;
  set("#count",total+" "+(total===1?"card":"cards"));
  set("#resultLabel",last.seq?(last.ready?"Ready in batch":"Photo saved"):"Last scan");
  set("#cardName",last.name||(last.seq?"No match":"No phone scans yet"));
  set("#edition",last.name?last.code+" · #"+last.no:(last.seq?"Use Change card on your computer.":"Cards appear on your computer."));
  $("#finishPick").hidden=!last.seq || !last.name;
  if($("#changeDialog").open && editSeq!==last.seq) $("#changeDialog").close();
  if(document.activeElement!==$("#finishPick")) $("#finishPick").value=last.finish||"Regular";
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
async function heartbeat(id) {
  if(id!==session || !active) return;
  try {
    const before=statusVersion;
    const data=await call("state");
    if(id!==session) return;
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
        else if(!upload) set("#feedback",video && cam.active?"Hold a card still":"Ready");
      }
      controls();
    }
  } catch(error) {
    if(id!==session) return;
    if([403,410].includes(error.status)) return end("Pairing ended. Connect again on your computer.");
    // Match the server's two-minute idle limit if the listener went away.
    if(Date.now()-lastContact>=120000) return end("Connection expired. Pair again on the computer.");
    locked=true;cam.pause(true);connection("Reconnecting…",true);controls();
  }
  if(active && id===session) timer=setTimeout(()=>heartbeat(id),waiting?320:880);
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
          "X-Auto":item.auto?"1":"0","X-Held":item.held?"1":"0"});
        if(id!==session) return {};
        upload=null;statusVersion++;
        waiting=response.seq||0;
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
cam.init({$,phone:true,canWatch:()=>!upload && !waiting && !sending,toast,source,cue,controls,capture,recognize,canScan});
async function filePhoto(file) {
  if(!file || !active || upload) return;
  const id=session;
  const src=URL.createObjectURL(file), image=new Image();
  try {
    image.src=src;
    await image.decode();
    if(id!==session) return;
    const scale=Math.min(1,2880/Math.max(image.naturalWidth,image.naturalHeight));
    const canvas=document.createElement("canvas");
    canvas.width=Math.max(1,Math.round(image.naturalWidth*scale));canvas.height=Math.max(1,Math.round(image.naturalHeight*scale));
    canvas.getContext("2d",{alpha:false}).drawImage(image,0,0,canvas.width,canvas.height);
    const photo=await new Promise(resolve=>canvas.toBlob(resolve,"image/jpeg",.94));
    canvas.width=canvas.height=1;
    if(!photo || id!==session) throw Error();
    if(shown) URL.revokeObjectURL(shown);
    shown=URL.createObjectURL(photo);
    $("#photo").src=shown;$("#photo").hidden=false;$("#photoStart").hidden=true;
    await send({id:nonce(),photo,auto:false});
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
  $("#query").value=last.name||"";
  $("#changeDialog").showModal();
  $("#query").focus();$("#query").select();
  if(last.name) search();else set("#searchInfo","Enter the card name to search.");
};
$("#query").oninput=()=>{clearTimeout(typeTimer);searchVersion++;typeTimer=setTimeout(search,350);};
$("#searchForm").onsubmit=e=>{e.preventDefault();search();};
$("#cancelEdit").onclick=()=>$("#changeDialog").close();
$("#changeDialog").onclose=()=>{searchVersion++;clearTimeout(typeTimer);$("#matches").replaceChildren();};
async function change(kind,uid) {
  if(!last.seq || waiting) return;
  statusVersion++;
  waiting=last.seq;controls();
  try {
    await call("action",{kind,uid,seq:last.seq,finish:$("#finishPick").value});
    toast(kind==="undo"?"Removed last scan":kind==="replace"?"Card changed":"Finish updated");
  } catch {waiting=0;controls();toast("The scan changed. Check the desktop batch.");}
}
$("#undoLast").onclick=()=>change("undo");
$("#finishPick").onchange=()=>change("finish");
$("#leave").onclick=async()=>{
  if(waiting || sending) return;
  if(upload && !window.confirm("This photo has not reached the computer. Discard it and disconnect?")) return;
  upload=null;
  clearTimeout(timer);clearTimeout(frames);cam.stop();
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
