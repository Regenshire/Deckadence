"use strict";
// The local catalogue alone owns inventory, edits, acknowledgement and Undo.
window.createPhoneHost=function({$,base,cam,cue,draw,latest,deliver,connect,toast}) {
const panel=document.createElement("div"), bar=document.createElement("div");
panel.id="phonePanel";
bar.id="phoneBar";
bar.innerHTML='<button type="button" data-link="webcam"><i class="fa-solid fa-video"></i> Use webcam</button><button type="button" data-link="disconnect">Disconnect phone</button>';
$("#stage").append(panel);
$("#camera").append(bar);
let active=false, run=0, session, ack=0, version=0, timer, paired=false, busy=false, stillURL;
const endpoint=base+"/phone/";
async function request(path,body,key=session?.key) {
  const response=await fetch(endpoint+path,{method:"POST",headers:{"Content-Type":"application/json","X-Scan-Key":key||""},
    body:JSON.stringify(body),keepalive:path==="close",signal:AbortSignal.timeout(10000)});
  if(!response.ok) {
    const err=Error((await response.json().catch(()=>({}))).message||"Phone connection failed.");
    err.status=response.status;
    throw err;
  }
  if(path==="image") return response.blob();
  if(response.status!==204) return response.json();
}
function text(id,value) {
  const node=panel.querySelector("#"+id);
  if(node) node.textContent=value;
}
const certificateHelp=`<div class="certificate-help">
    <span>How to trust the live camera certificate</span>
    <a href="/static/scanner/certificate.html#iphone" target="_blank" rel="noopener noreferrer">iPhone guide <i class="fa-solid fa-arrow-up-right-from-square" aria-hidden="true"></i></a>
    <a href="/static/scanner/certificate.html#android" target="_blank" rel="noopener noreferrer">Android guide <i class="fa-solid fa-arrow-up-right-from-square" aria-hidden="true"></i></a>
  </div>`;
function showPair() {
  const {live,code,qr,url,trust}=session;
  panel.innerHTML=`<div class="phone-pair">
    <div class="phone-modes"><button data-link="photo" aria-pressed="${!live}">Take photos</button>
    <button data-link="live" aria-pressed="${live}">Live camera</button></div>
    <h3>Scan with your phone</h3>
    <p>On the same Wi-Fi, scan the QR code or open the address and enter the code.</p>
    <div class="phone-invite">
      <img id="phoneQR" alt="Pair this phone">
      <div><small>One-time code · 10 min</small><strong id="phoneCode"></strong>
      <span id="phoneURL"></span>
      <button type="button" class="plain text" data-link="again">New code</button></div>
    </div>
    <p>${live?"Live video requires a trusted HTTPS connection. Only the guide is streamed.":"Sends one photo at a time over local HTTP. Use a trusted private network."}</p>
    ${trust?'<button class="plain text" data-link="trust">First time? Get the camera certificate</button>':""}
    ${!live || trust ? certificateHelp : ""}
    <div class="phone-wait"><i class="fa-solid fa-circle-notch fa-spin"></i> Waiting for your phone</div>
  </div>`;
  panel.querySelector("#phoneQR").src=qr;
  text("phoneCode",code.slice(0,4)+" "+code.slice(4));
  text("phoneURL",url);
}
function trustPage() {
  const trust=session.trust;
  if(!trust) return;
  panel.innerHTML=`<div class="phone-pair">
    <h3>Trust this computer on your phone</h3>
    <p>Use this only on your own private network. Scan to download the public camera certificate. Check its SHA-256 fingerprint against this screen before trusting it.</p>
    <div class="phone-invite"><img alt="Camera certificate">
      <div><span id="trustURL"></span><code id="trustHash"></code></div></div>
    ${certificateHelp}
    <p>If you cannot verify the certificate, choose Take photos. Never bypass a browser warning.</p>
    <button class="primary" data-link="back">Back to pairing</button>
  </div>`;
  panel.querySelector("img").src=trust.qr;
  text("trustURL",trust.url);
  text("trustHash",trust.fingerprint);
}
function fail(message) {
  panel.innerHTML='<div class="phone-pair"><h3>Connect a phone</h3><p id="linkError"></p><div class="phone-modes"><button data-link="photo">Take photos</button><button data-link="live">Live camera</button></div></div>';
  text("linkError",message);
  cue("warn","mobile-screen-button","Phone disconnected",message);
}
async function begin(live=false) {
  if(busy) return;
  const id=++run;
  clearTimeout(timer);
  active=busy=true;
  cam.stop();
  paired=false;
  $("#camera").classList.add("from-phone");
  $("#usePhone").setAttribute("aria-pressed","true");
  panel.innerHTML='<div class="phone-pair">Creating a private link…</div>';
  cue("wait","mobile-screen-button","Connecting phone");
  draw();
  try {
    const value=await request("open",{live});
    if(id!==run){request("close",{},value.key).catch(()=>{});return;}
    session=value;
    ack=version=0;
    showPair();
    cue("","qrcode","Ready to pair","Use the QR code or enter the code on your phone.");
    poll(id);
  } catch(e) {
    if(id===run) fail(e.message);
  } finally {if(id===run) busy=false;}
}
async function poll(id) {
  if(id!==run || !session) return;
  try {
    const result=await request("poll",{ack,version,latest:latest()});
    if(id!==run) return;
    if(result.linked && !paired) {
      paired=true;
      panel.innerHTML='<div class="phone-feed"><img alt="Phone guide" hidden><div class="phone-idle"><i class="fa-solid fa-mobile-screen-button"></i><b>Phone connected</b><p id="phonePrompt"></p></div><span id="feedLabel">Phone connected</span></div>';
      cue("good","mobile-screen-button","Phone connected","Use the camera on your phone.");
    }
    if(paired && !result.left) {
      const img=panel.querySelector("img");
      if(result.preview){img.src=result.preview;version=result.version;delete img.dataset.still;}
      img.hidden=!result.streaming && !img.dataset.still;
      text("feedLabel",!result.active?"Reconnecting…":latest().reading?"Reading page…":result.busy?"Reading card…":result.streaming?"Live · Phone camera":"Phone connected");
      text("phonePrompt",!result.active?"Keep the scanner open on your phone.":session.live?"Start the camera on your phone.":"Take a photo on your phone to begin.");
    }
    const event=result.event;
    const priorAck=ack;
    if(event && event.seq>ack && !latest().paused) {
      const blob=["card","page"].includes(event.kind)?await request("image",{seq:event.seq}):null;
      if(id!==run) return;
      if(!latest().paused) {
        await deliver(event,blob);
        if(id!==run) return;
        ack=event.seq;
        if(event.kind==="undo" && paired) {
          const img=panel.querySelector("img");
          if(img?.dataset.still) {delete img.dataset.still;img.hidden=true;img.removeAttribute("src");}
          cue("","rotate-left","Last scan removed","Ready for another card.");
        }
        if(blob && !result.streaming && paired) {
          const img=panel.querySelector("img");
          if(stillURL) URL.revokeObjectURL(stillURL);
          const url=stillURL=URL.createObjectURL(blob);
          img.onload=img.onerror=()=>{URL.revokeObjectURL(url);if(stillURL===url) stillURL=null;};
          img.dataset.still="1";img.src=url;img.hidden=false;
        }
      }
    }
    if(result.left && !event) {
      paired=false;fail("The phone disconnected. Your scans are still here.");return;
    }
    // Acknowledge immediately so the phone can present the next card.
    if(id===run) timer=setTimeout(()=>poll(id),ack!==priorAck?0:paired?130:850);
  } catch(e) {
    if(id!==run) return;
    if([403,410].includes(e.status)) {fail(e.message);return;}
    cue("warn","wifi","Reconnecting to phone…");
    timer=setTimeout(()=>poll(id),1800);
  }
}
function stop() {
  if(stillURL) {URL.revokeObjectURL(stillURL);stillURL=null;}
  if(!active) return;
  active=paired=busy=false;
  run++;
  clearTimeout(timer);
  if(session) request("close",{}).catch(()=>{});
  session=null;
  $("#camera").classList.remove("from-phone");
  $("#usePhone").setAttribute("aria-pressed","false");
  panel.replaceChildren();
}
function linkAction(e) {
  const link=e.target.closest("[data-link]")?.dataset.link;
  if(!link) return;
  if(link==="trust") trustPage();
  else if(link==="back") {showPair();}
  else if(link==="webcam") {stop();connect();}
  else if(link==="disconnect") {stop();draw();cue("","mobile-screen-button","Phone disconnected","Select Phone or start your camera.");}
  else begin(link==="again"?session?.live:link==="live");
}
bar.addEventListener("click",linkAction);
panel.addEventListener("click",linkAction);
return {begin,stop,get active(){return active;}};
};
