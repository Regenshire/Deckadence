// Only a user action starts a video stream. Keep sensor frames inside the viewfinder.
window.scannerCamera = (() => {
"use strict";
let $,cue,controls,capture,recognize,canScan,toast,source,video,guide,view;
let stream,devices=[],turn=0,manual=false,adjusting=false,paused=false,connecting=false;
let lens, quick=false, offline=false, phone=false, canWatch;
let generation=0, drag=null;
let x=.5,y=.48,scale=.64;
let positionX=.5,positionY=.5;
const canvas=document.createElement("canvas");
const track=()=>stream?.getVideoTracks()[0];
const live=()=>track()?.readyState==="live";
function init(ui) {
  phone=!!ui.phone;
  canWatch=ui.canWatch||(()=>true);
  ({$,cue,controls,capture,recognize,canScan,toast,source}=ui);
  if(phone) {
    scale=1;
    y=.5;
    $("#scale").max=100;
    $("#scale").value=100;
  }
  video=$("#video");guide=$("#guide");view=$("#view");
  lens=window.createScannerLens({$,video,track,live,toast,phone,
    onZoom(){changeView();},
    onInspect(open) {
      const detail=$("#focusDetail");
      if(!detail) return;
      if(open && !detail.dataset.seen) {
        detail.open=view.clientWidth>580 && view.clientHeight>435;
        detail.dataset.seen="yes";
      }
      inspection(open);
    },
    onResolution(){
      const device=track()?.getSettings().deviceId;
      const reopen=!$("#lens").hidden;
      const prevPaused=paused;
      stop();
      paused=prevPaused;
      start(device).then(()=>{if(live() && reopen) lens.toggle();});
    }
  });
  $("#scale").oninput=e=>{scale=Number(e.target.value)/100;layout();};
  $("#focusDetail")?.addEventListener("toggle",()=>inspection(!$("#lens").hidden));
  view.addEventListener("pointerdown",e=>{
    if(!$("#lens").hidden && $("#focusDetail")?.open && !e.target.closest("#lens,button,#cue")) {
      const box=view.getBoundingClientRect();
      aim={x:(e.clientX-box.left)/box.width,y:(e.clientY-box.top)/box.height};
      renderDetail();
      return;
    }
    if(!adjusting || e.target.closest("#calibration,#lens,button")) return;
    if(drag) return;
    const box=guide.getBoundingClientRect();
    const inside=e.clientX>=box.left && e.clientX<=box.right && e.clientY>=box.top && e.clientY<=box.bottom;
    // Keep the point under the finger fixed. A tap outside recenters the guide.
    drag={id:e.pointerId,dx:inside?e.clientX-box.left-box.width/2:0,
      dy:inside?e.clientY-box.top-box.height/2:0};
    view.setPointerCapture(e.pointerId);
    move(e);
  });
  view.addEventListener("pointermove",move);
  view.addEventListener("lostpointercapture",e=>{if(drag?.id===e.pointerId) drag=null;});
  new ResizeObserver(()=>{if(live()) layout();}).observe(view);
}
function move(e) {
  if(!adjusting || drag?.id!==e.pointerId) return;
  const box=view.getBoundingClientRect();
  x=(e.clientX-box.left-view.clientLeft-drag.dx)/view.clientWidth;
  y=(e.clientY-box.top-view.clientTop-drag.dy)/view.clientHeight;
  layout(true);
}
function layout(moved=false) {
  const w=view.clientWidth,h=view.clientHeight;
  if(!w || !h) return;
  // On phones 100% fills the video height, limited only by the card aspect ratio.
  const height=phone ? scale*Math.min(h,w*936/672) : Math.min(h*scale,w*.78*936/672);
  const width=height*672/936;
  const clamp=(v,m)=>Math.min(1-m,Math.max(m,v));
  // Let the manual guide reach the sensor's edges. An automatic frame
  // will use only the available margin instead of clipping a nearby title.
  if(phone) {
    // Keep a stand aligned when mobile browser chrome or the scan result changes the view size.
    const travelX=Math.max(0,1-width/w), travelY=Math.max(0,1-height/h);
    if(moved && travelX>1e-6) positionX=clamp(.5+(x-.5)/travelX,0);
    if(moved && travelY>1e-6) positionY=clamp(.5+(y-.5)/travelY,0);
    x=.5+(positionX-.5)*travelX;
    y=.5+(positionY-.5)*travelY;
  } else {
    x=clamp(x,.5*width/w);y=clamp(y,.5*height/h);
  }
  // Set both dimensions so the adjustment border cannot change the crop in WebKit.
  Object.assign(guide.style,{left:(x*100)+"%",top:(y*100)+"%",width:width+"px",height:height+"px"});
  video.classList.toggle("side",turn%180!==0);
  video.style.setProperty("--turn",turn+"deg");
  video.style.setProperty("--enlarge",lens.factor);
  // Zoom about the guide center, using exactly the same transform as frame().
  video.style.left=(.5+(1-lens.factor)*(x-.5))*100+"%";
  video.style.top=(.5+(1-lens.factor)*(y-.5))*100+"%";
}
function release(media) {media?.getTracks().forEach(t=>t.stop());}
// No background snapshot or video callback is required. Inspect a small
// thumbnail locally; submit a native photo only after the guide settles.
const sampler=document.createElement("canvas");
sampler.width=48;sampler.height=66;
const sampleContext=sampler.getContext("2d",{willReadFrequently:true,alpha:false});
let still,stableAt=0,previous,emptyAt=0,lastName="",watchTimer,readingFrame,retryAt=0,movingSince=0;
function sample() {
  const params=projection(), height=guide.getBoundingClientRect().height;
  if(!height || !params.w || !params.h || !video.videoWidth) return null;
  drawArea(sampler,params,x,y,height*672/936,height);
  const pixels=sampleContext.getImageData(0,0,48,66).data;
  // The middle of the guide stays useful with a brightly patterned desk.
  const values=new Uint8Array(30*44);
  let n=0,sum=0,squares=0;
  for(let row=11;row<55;row++) for(let col=9;col<39;col++) {
    const i=(row*48+col)*4;
    const light=(pixels[i]*2+pixels[i+1]*5+pixels[i+2])>>3;
    values[n++]=light;sum+=light;squares+=light*light;
  }
  return {values,contrast:Math.sqrt(Math.max(0,squares/n-(sum/n)**2))};
}
function difference(a,b) {
  if(!a || !b) return 255;
  let total=0;
  for(let i=0;i<a.values.length;i++) total+=Math.abs(a.values[i]-b.values[i]);
  return total/a.values.length;
}
function resetObservation() {
  readingFrame=null;still=previous=null;emptyAt=stableAt=retryAt=movingSince=0;
}
function stopWatching() {
  clearInterval(watchTimer);resetObservation();lastName="";
  sampleContext.clearRect(0,0,48,66);
}
function watch() {
  if(!live() || connecting || paused || adjusting || manual || offline || document.hidden ||
     video.readyState<2 || quick || !canScan() || !canWatch()) return;
  try {
    const current=sample();
    if(!current) return;
    const now=performance.now();
    if(current.contrast<7) {
      emptyAt ||= now;
      if(now-emptyAt>=140 && (previous || still)) {
        previous=still=null;lastName="";retryAt=movingSince=0;
        instructions();
      }
      return;
    }
    emptyAt=0;
    const same=difference(previous,current)<15;
    if(same && (!retryAt || now<retryAt)) {
      if(movingSince && !readingFrame) {
        if(lastName) cue("good","circle-check","Already scanned","Move to the next card");
        else if(!retryAt) cue("","camera","Scan card","Press the blue button to keep a photo.");
      }
      movingSince=0;
      return;
    }
    if(difference(still,current)>9) {
      still=current;stableAt=now;
      movingSince ||= now;
      if(!readingFrame) {
        if(now-movingSince>1500) cue("warn","camera","Still moving","Hold steady or press Scan card.");
        else cue("wait","expand","Hold steady");
      }
      return;
    }
    if(now-stableAt<220 || readingFrame) return;
    const retry=!!retryAt && same;
    previous=current;stableAt=now;retryAt=movingSince=0;
    readStill(current,retry);
  } catch {
    manual=true;controls();
    cue("warn","camera","Auto scan stopped","Use Scan card");
  }
}
async function readStill(current,retry) {
  const token={valid:()=>readingFrame===token && !paused && !manual && canScan(),
    lastName};
  readingFrame=token;
  cue("wait","spinner fa-spin","Reading card…");
  try {
    const photo=await frame(retry ? .81 : 1);
    if(!token.valid()) return;
    if(!photo) throw Error("Empty frame");
    const result=await recognize(photo,token);
    if(!token.valid()) return;
    if(result.error) {
      if(offline) {
        // Retry the same stationary card when the service comes back.
        previous=still=null;
        instructions();
      } else cue("warn","camera","Unable to read frame","Move the card or press Scan card.");
    } else if(result.name) {
      if(previous===current) {
        lastName=result.name;
        cue("good","circle-check",result.duplicate?"Already scanned":"Scanned",result.name+" · Move to the next card");
      }
    } else if(previous===current) {
      if(!retry) {
        retryAt=performance.now()+550;
        cue("wait","magnifying-glass","Checking the center…");
      } else {
        lastName="";
        cue("","expand","No match yet","Move closer or press Scan card");
      }
    }
  } catch {
    if(token.valid()) cue("warn","camera","Auto scan interrupted","Press Scan card to take a photo.");
  } finally {
    if(readingFrame===token) {
      readingFrame=null;
      if(!canScan() || paused) previous=null;
      controls();
    }
  }
}
function instructions() {
  if(!live() || adjusting) return;
  if(offline) cue("warn","triangle-exclamation","Reader offline","Reconnecting… Scan card still saves a photo.");
  else if(manual) cue("","camera","Press Scan card","Or use Space");
  else if(previous && lastName) cue("good","circle-check","Scanned","Move to the next card");
  else cue("","expand","Looking for a card","Hold a card still or press Scan card.");
}
function stop() {
  generation++;
  stopWatching();quick=false;
  lens.close();
  release(stream);
  stream=null;video.srcObject=null;
  canvas.width=canvas.height=1;
  connecting=adjusting=paused=false;
  drag=null;
  $("#calibration").hidden=true;
  view.classList.remove("adjusting");
  guide.style.cssText="";
  view.classList.remove("offline");
  $("#cue").hidden=false;
}
function fail(msg) {
  stop();
  view.classList.add("offline");
  cue("warn","triangle-exclamation",msg);
  controls();
}
async function start(device) {
  const id=++generation;
  view.classList.remove("offline");
  connecting=true;
  controls();
  cue("wait","video","Waiting for camera access");
  let media;
  const access=choice=>lens.stream(choice);
  try {
    if(!navigator.mediaDevices?.getUserMedia) return fail("Open Deckadence on localhost to use a camera");
    // If labels are already visible, avoid opening an unrelated default webcam.
    const known=phone?[]:await navigator.mediaDevices.enumerateDevices();
    if(id!==generation) return;
    const preferred=known.find(d=>d.kind==="videoinput" && /mx\s*brio/i.test(d.label));
    media=await access(device || preferred?.deviceId);
    if(id!==generation) return release(media);
    devices=(await navigator.mediaDevices.enumerateDevices?.()||[]).filter(d=>d.kind==="videoinput");
    if(id!==generation) return release(media);
    const mx=devices.find(d=>/mx\s*brio/i.test(d.label));
    if(!phone && !device && mx && mx.deviceId && media.getVideoTracks()[0].getSettings().deviceId!==mx.deviceId) {
      release(media);media=await access(mx.deviceId);
    }
    if(id!==generation) return release(media);
    // With no MX Brio present, ask for an explicit choice before showing a different feed.
    if(!phone && !device && !mx && devices.length && !/mx\s*brio/i.test(media.getVideoTracks()[0].label)) {
      release(media);fail("MX Brio not found. Choose another camera.");source();return;
    }
    stream=media;
    track().addEventListener("ended",()=>{if(stream===media) fail("Camera disconnected. Reconnect to continue.");});
    video.srcObject=stream;
    await video.play();
    if(id!==generation) return release(media);
    connecting=false;
    clearInterval(watchTimer);watchTimer=setInterval(watch,90);
    layout();lens.connected();instructions();controls();
  } catch(e) {
    release(media);
    if(id!==generation) return;
    const msg=({NotAllowedError:"Camera blocked. Allow video in your browser and retry.",
      NotFoundError:"No camera found. Check the USB connection.",
      OverconstrainedError:"Camera unavailable. Choose another source.",
      NotReadableError:"Camera busy. Close other camera apps and retry."})[e.name];
    fail(msg||"Could not open the camera. Try again.");
  }
}
// Draw from the live sensor, with the same rotation and zoom for the capture
// and the small focusing aid. The aid never changes the actual scan bounds.
function projection() {
  const w=view.clientWidth,h=view.clientHeight,vw=video.videoWidth,vh=video.videoHeight;
  const base=turn%180?Math.max(h/vw,w/vh):Math.max(w/vw,h/vh);
  return {w,h,vw,vh,factor:base*lens.factor};
}
function drawArea(out,{w,h,vw,vh,factor},left,top,width,height) {
  const ctx=out.getContext("2d",{alpha:false});
  ctx.setTransform(out.width/width,0,0,out.height/height,0,0);
  ctx.translate(width/2+w*(lens.factor*(.5-x)+x-left),
                height/2+h*(lens.factor*(.5-y)+y-top));
  ctx.rotate(turn*Math.PI/180);
  ctx.drawImage(video,-vw*factor/2,-vh*factor/2,vw*factor,vh*factor);
}
let aim, detailTimer;
function renderDetail() {
  if(!live() || video.readyState<2 || document.hidden || $("#lens").hidden || !$("#focusDetail").open) return;
  const params=projection(), {w,h,factor}=params;
  if(!w || !h || !Number.isFinite(factor)) return;
  const area=guide.getBoundingClientRect();
  const out=$("#focusPatch"), target=$("#focusTarget");
  const width=out.width*Math.min(.65,factor);
  const height=width*out.height/out.width;
  const clamp=(p,m)=>Math.min(1-m,Math.max(m,p));
  // Start near the first half of the title. The user can inspect any point.
  const cx=clamp(aim?.x ?? (x-.18*area.width/w),width/(2*w));
  const cy=clamp(aim?.y ?? (y-.385*area.height/h),height/(2*h));
  target.hidden=false;
  Object.assign(target.style,{left:cx*w+"px",top:cy*h+"px",width:width+"px",height:height+"px"});
  drawArea(out,params,cx,cy,width,height);
}
function inspection(open) {
  clearInterval(detailTimer);
  const detail=$("#focusDetail");
  $("#focusTarget").hidden=true;
  if(!open || !detail.open) {
    const out=$("#focusPatch");
    out.width=out.width;
    aim=null;
    return;
  }
  renderDetail();
  detailTimer=setInterval(renderDetail,100);
}

function frame(margin=1) {
  if(!live() || video.readyState<2) throw Error("Camera not ready");
  const params=projection(), {w,h,factor}=params;
  const eh=guide.getBoundingClientRect().height;
  const regionH=eh*margin,regionW=regionH*672/936;
  // Preserve sensor detail even when the on-screen preview is small.
  canvas.height=Math.max(80,Math.round(regionH/factor));
  canvas.width=Math.max(58,Math.round(regionW/factor));
  drawArea(canvas,params,x,y,regionW,regionH);
  return new Promise(resolve=>canvas.toBlob(resolve,"image/jpeg",1));
}
// The shutter always takes its own photo, including while AI is busy.
async function take() {
  if(!live() || adjusting || quick || !canWatch()) return;
  const id=generation;
  quick=true;
  readingFrame=null;retryAt=movingSince=0;still=null;
  try {
    try {previous=sample();} catch {previous=null;}
    const photo=await frame(1);
    if(id!==generation) return;
    if(!photo) throw Error("Empty photo");
    cue("good","circle-check","Photo captured","Checking the card…");
    capture(URL.createObjectURL(photo),photo);
  } catch {
    if(id===generation) cue("warn","camera","Couldn’t take photo","Try again");
  } finally {
    if(id===generation) quick=false;
  }
}
function action() {
  if(connecting) return;
  return live()?take():start();
}
function changeView() {
  if(!live()) return;
  generation++;quick=false;resetObservation();controls();layout();instructions();
}
function align(value) {
  lens.close();
  adjusting=value;
  drag=null;
  $("#calibration").hidden=!value;
  $("#cue").hidden=value;
  view.classList.toggle("adjusting",value);
  changeView();
  if(value) toast("Drag the frame over the scan area");
}
function pause(value) {
  paused=value;
  if(!value) {
    still=null;
    if(!previous || lastName) instructions();
  }
}
function setAutomatic(on) {
  manual=!on;
  resetObservation();instructions();controls();
}
return {init,start,stop,action,take,pause,align,setAutomatic,
  setReaderOnline(online) {
    if(offline===!online) return;
    offline=!online;
    if(!readingFrame) instructions();
  },
  // Only the guide is streamed. No audio or surrounding room pixels.
  preview(){
    if(!live() || video.readyState<2 || document.hidden || adjusting || paused) return null;
    const out=document.createElement("canvas"), height=guide.getBoundingClientRect().height;
    if(!height) return null;
    out.width=432;out.height=602;
    drawArea(out,projection(),x,y,height*672/936,height);
    return new Promise(resolve=>out.toBlob(blob=>{
      if(blob?.size>155000) out.toBlob(resolve,"image/jpeg",.49);
      else resolve(blob);
    },"image/jpeg",.78));
  },
  get devices(){return devices;},get device(){return track()?.getSettings().deviceId;},
  get lens(){return lens;},
  rotate(){turn=(turn+90)%360;changeView();},
  center(){x=y=positionX=positionY=.5;layout();},
  get name(){return devices.find(d=>d.deviceId===track()?.getSettings().deviceId && stream)?.label.replace(/ \([0-9a-f]{4}:[0-9a-f]{4}\)$/i,"") || track()?.label || (connecting?"Connecting…":"Camera");},
  get active(){return !connecting && live();},get connected(){return live()||connecting;},get automatic(){return !manual;},
  get adjusting(){return adjusting;},
  details(){const p=track()?.getSettings();return p?this.name+" · "+p.width+" × "+p.height+" · "+Math.round(p.frameRate||0)+" fps":this.name;},
  actionLabel(){return connecting?"Connecting…":!live()?"Retry camera":"Scan card";}
};
})();

