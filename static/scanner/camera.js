// Only a user action starts a video stream. Keep sensor frames inside the viewfinder.
window.scannerCamera = (() => {
"use strict";
let $,cue,controls,capture,recognize,canScan,toast,source,video,guide,view;
let stream,devices=[],turn=0,manual=false,adjusting=false,paused=false,connecting=false;
let lens, quick=false, offline=false, phone=false, canWatch;
let generation=0, drag=null;
let x=.5,y=.48,scale=.64;
let positionX=.5,positionY=.5;
let binder=false,readPage,cardPosition;
let multiple=false,slideUntil=0,lastSampleTime=-1,settledFrames=0;
const multipleKey="scanner.multipleCards";
function setMultiple(enabled) {
  if(multiple===enabled) return;
  multiple=enabled;
  if(!phone) {
    try {localStorage.setItem(multipleKey,enabled?"1":"0");} catch {}
  }
  clearSpare();still=null;slideUntil=movingSince=0;
  if(live()) {startWatching();instructions();}
}
function setBinder(on) {
  if(binder===on) return;
  if(adjusting) align(false);
  binder=on;
  if(binder) {
    cardPosition={x,y};
    x=y=.5;
  } else ({x,y}=cardPosition);
  view.classList.toggle("binder-view",binder);
  view.classList.remove("panning");
  $("#align").hidden=binder || !live();
  guide.querySelector(".pockets")?.remove();
  previous=accepted=null;lastName="";
  changeView();
}
// Points are fractions of the unmirrored, rotated viewfinder. The desktop
// phone preview uses the same coordinates inside its contained image.
function markCards(cards=[],container=guide) {
  let layer=container.querySelector(".pockets");
  if(!layer) {
    if(!cards.length) return;
    layer=document.createElement("div");
    layer.className="pockets";
    container.append(layer);
  }
  const key=JSON.stringify(cards);
  if(layer.dataset.last===key) return;
  layer.dataset.last=key;
  layer.replaceChildren();
  for(const {slot,state,points} of cards) {
    const cell=document.createElement("span");
    cell.dataset.state=state;
    cell.dataset.slot=slot;
    const xs=points.map(p=>p[0]),ys=points.map(p=>p[1]);
    const x0=Math.min(...xs),y0=Math.min(...ys);
    const w=Math.max(...xs)-x0,h=Math.max(...ys)-y0;
    Object.assign(cell.style,{left:x0*100+"%",top:y0*100+"%",width:w*100+"%",height:h*100+"%"});
    const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
    svg.setAttribute("viewBox","0 0 100 100");
    svg.setAttribute("preserveAspectRatio","none");
    const outline=document.createElementNS(svg.namespaceURI,"polygon");
    outline.setAttribute("points",points.map(([x,y])=>(x-x0)*100/w+","+(y-y0)*100/h).join(" "));
    svg.append(outline);
    const badge=document.createElement("b");
    badge.textContent=slot;
    cell.append(svg,badge);
    layer.append(cell);
  }
}
const canvas=document.createElement("canvas");
const track=()=>stream?.getVideoTracks()[0];
const live=()=>track()?.readyState==="live";
function init(ui) {
  phone=!!ui.phone;
  if(!phone) {
    try {multiple=localStorage.getItem(multipleKey)==="1";} catch {}
  }
  readPage=ui.readPage;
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
  const ratio=672/936;
  // Binder mode fits the entire sensor before applying zoom. Opening
  // results or rotating the phone must not silently crop off outer cards.
  const fit=projection().factor, side=turn%180!==0;
  const height=binder?Math.min(h,fit*(side?video.videoWidth:video.videoHeight)):
    phone?scale*Math.min(h,w/ratio):Math.min(h*scale,w*.78/ratio);
  const width=binder?Math.min(w,fit*(side?video.videoHeight:video.videoWidth)):height*ratio;
  const clamp=(v,m)=>Math.min(1-m,Math.max(m,v));
  // Let the manual guide reach the sensor's edges. An automatic frame
  // will use only the available margin instead of clipping a nearby title.
  if(binder) {
    x=y=.5;
  } else if(phone) {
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
let still,stableAt=0,previous,accepted,emptyAt=0,lastName="",lastRowId,watchTimer,readingFrame,retryAt=0,retries=0,movingSince=0;
function sample() {
  const params=projection(), height=guide.getBoundingClientRect().height;
  if(!height || !params.w || !params.h || !video.videoWidth) return null;
  sampleContext.imageSmoothingQuality=multiple && !binder?"medium":"low";
  drawArea(sampler,params,x,y,binder?guide.getBoundingClientRect().width:height*672/936,height);
  const pixels=sampleContext.getImageData(0,0,48,66).data;
  // The middle of the guide stays useful with a brightly patterned desk.
  const values=new Uint8Array(binder?48*66:30*44);
  let n=0,sum=0,squares=0;
  for(let row=binder?0:11;row<(binder?66:55);row++) for(let col=binder?0:9;col<(binder?48:39);col++) {
    const i=(row*48+col)*4;
    const light=(pixels[i]*2+pixels[i+1]*5+pixels[i+2])>>3;
    values[n++]=light;sum+=light;squares+=light*light;
  }
  return {values,contrast:Math.sqrt(Math.max(0,squares/n-(sum/n)**2)),
    grid:multiple && !binder?motionGrid(pixels):null};
}
function difference(a,b) {
  if(!a || !b) return 255;
  let total=0;
  for(let i=0;i<a.values.length;i++) total+=Math.abs(a.values[i]-b.values[i]);
  return total/a.values.length;
}
// Single-card sequences use a 6 by 9 grid inside the guide. Keep only the
// current and reference thumbnails, even while the phone is sending a photo.
function motionGrid(pixels) {
  const light=new Uint8Array(48*66),tiles=[];
  let mean=0,red=0,blue=0;
  for(let i=0;i<light.length;i++) {
    const p=i*4;
    light[i]=(2*pixels[p]+5*pixels[p+1]+pixels[p+2])>>3;
  }
  for(let y=6;y<60;y+=6) for(let x=6;x<42;x+=6) {
    let sum=0,squares=0,r=0,b=0;
    for(let j=y;j<y+6;j++) for(let i=j*48+x;i<j*48+x+6;i++) {
      const v=light[i];
      sum+=v;squares+=v*v;
      r+=pixels[4*i]-v;b+=pixels[4*i+2]-v;
    }
    mean+=sum;red+=r;blue+=b;
    tiles.push({x,y,mean:sum/36,red:r/36,blue:b/36,texture:Math.sqrt(Math.max(0,squares/36-(sum/36)**2))});
  }
  const n=tiles.length*36;
  return {light,tiles,mean:mean/n,red:red/n,blue:blue/n};
}
// Mean squared texture difference with the local brightness offset removed.
function textureError(a,x,y,b,u,v) {
  let sum=0,squares=0;
  for(let j=0;j<6;j++) {
    const left=(y+j)*48+x,right=(v+j)*48+u;
    for(let i=0;i<6;i++) {
      const d=a[left+i]-b[right+i];
      sum+=d;squares+=d*d;
    }
  }
  return squares/36-(sum/36)**2;
}
function motionBetween(a,b) {
  const changed=[],fixed=[];
  for(let i=0;i<a.tiles.length;i++) {
    const t=a.tiles[i],s=b.tiles[i],{x,y}=t;
    const error=textureError(a.light,x,y,b.light,x,y);
    // Ignore global exposure/white balance steps, but notice different art
    // even if its average brightness and the card's frame barely change.
    const tint=Math.max(Math.abs(t.red-s.red-(a.red-b.red)),Math.abs(t.blue-s.blue-(a.blue-b.blue)));
    if(error>Math.max(10,.58*Math.max(t.texture,s.texture))**2 ||
       Math.abs(t.mean-s.mean-(a.mean-b.mean))>23 || tint>19) changed.push(t);
    // A slide can change the average brightness of the whole guide. Judge
    // the stationary part of the old card against its own earlier position.
    if(t.texture>11 && error<(.45*t.texture)**2 && Math.abs(t.mean-s.mean)<35) fixed.push(t);
  }
  return {changed,fixed};
}
// In a slide of two identical prints, the same artwork is visible in two
// places at once. Require several independent patches to agree on the shift.
// This helps reject hands, reflections and small movements of a single card.
function overlappingCopies(current,reference,{changed,fixed}) {
  if(fixed.length<3 || changed.length<5) return false;
  const votes=[];
  for(const t of fixed) {
    const {x,y}=t;
    let best=(.70*t.texture)**2,match;
    for(const tile of changed) {
      if(tile.texture<9) continue;
      for(let v=tile.y-3;v<tile.y+3;v++) for(let u=tile.x-3;u<tile.x+3;u++) {
        const dx=u-x,dy=v-y;
        if(dx*dx+dy*dy<9*9) continue;
        const error=textureError(current.light,u,v,current.light,x,y);
        if(error<best && textureError(reference.light,u,v,reference.light,x,y)>t.texture**2) {
          best=error;match={dx,dy,x,y};
        }
      }
    }
    if(!match) continue;
    const peers=votes.filter(p=>Math.abs(p.dx-match.dx)<=1 && Math.abs(p.dy-match.dy)<=1);
    if(peers.length>=2 && peers.some(p=>Math.hypot(p.x-x,p.y-y)>=12)) return true;
    votes.push(match);
  }
  return false;
}
// Check the whole guide, including outer pockets. A page turn must settle
// before another photo can enter the reader. Ignore exposure changes.
function pageChanged(current,reference) {
  if(!reference) return true;
  // Compare patches so a new card entering at the edge is enough to scan.
  for(let top=0;top<66;top+=11) for(let left=0;left<48;left+=8) {
    let sum=0,squares=0;
    for(let j=top;j<top+11;j++) for(let k=left;k<left+8;k++) {
      const delta=current.values[j*48+k]-reference.values[j*48+k];
      sum+=delta;squares+=delta*delta;
    }
    if(squares/88-(sum/88)**2>27**2) return true;
  }
  return false;
}
function watchPage(current,now) {
  // Clear old outlines immediately while the AI finishes the previous view.
  const blank=current.contrast<9;
  const changed=blank || pageChanged(current,previous);
  view.classList.toggle("panning",changed && !readingFrame);
  if(readingFrame || now<retryAt) return;
  const available=canWatch();
  if(!changed || blank) {
    if(still && available) instructions();
    still=null;
    if(blank && available) {previous=null;markCards();}
    return;
  }
  // A moving card at the edge can disappear in a whole-frame average.
  // Track settling locally while the previous page is still being read.
  // Only the thumbnail is kept until the reader is ready.
  if(pageChanged(current,still)) {
    if(!still && available) {markCards();cue("wait","expand","Finding cards…");}
    still=current;stableAt=now;
  } else if(available && now-stableAt>=140) {
    takePage(current,true);
  }
}
async function takePage(current,auto) {
  if(readingFrame || !canWatch() || !canScan()) return;
  const token=readingFrame={};
  view.classList.remove("panning");
  markCards();
  still=null;
  cue("wait","spinner fa-spin","Reading page…");
  try {
    const photo=await frame();
    if(token!==readingFrame) return;
    if(!photo) throw Error();
    const result=await readPage(photo,auto);
    if(token!==readingFrame) return;
    if(result?.error) throw Error();
    previous=current;
    if(result?.empty && auto) {
      retryAt=performance.now()+1300;
      previous=null;
    }
  } catch {
    if(token===readingFrame) {
      retryAt=performance.now()+2200;
      cue("warn","camera","Couldn’t scan page","Hold steady or press Scan page.");
    }
  } finally {
    if(token===readingFrame) {readingFrame=null;controls();}
  }
}
function resetObservation() {
  clearSpare();
  readingFrame=null;still=previous=null;emptyAt=stableAt=retryAt=retries=movingSince=slideUntil=0;
}
function startWatching() {
  clearInterval(watchTimer);
  lastSampleTime=-1;
  watchTimer=setInterval(watch,multiple && !binder?34:50);
}
function stopWatching() {
  clearInterval(watchTimer);resetObservation();lastName="";accepted=null;
  sampleContext.clearRect(0,0,48,66);
}
function watch() {
  if(!live() || connecting || paused || adjusting || manual || offline || document.hidden ||
     video.readyState<2 || quick || !canScan() || (!binder && !multiple && !canWatch())) return;
  try {
    // Do not count a stalled phone stream as several stable frames.
    if(multiple && !binder) {
      const stamp=video.getVideoPlaybackQuality?.().totalVideoFrames || video.currentTime;
      if(stamp===lastSampleTime) return;
      lastSampleTime=stamp;
    }
    const current=sample();
    if(!current) return;
    const now=performance.now();
    if(binder) return watchPage(current,now);
    if(current.contrast<7) {
      if(multiple) {still=null;slideUntil=0;}
      clearSpare();
      emptyAt ||= now;
      if(now-emptyAt>=140 && (previous || still)) {
        previous=still=accepted=null;lastName="";retryAt=retries=movingSince=slideUntil=0;
        instructions();
      }
      return;
    }
    emptyAt=0;
    const available=!readingFrame && (!multiple || canWatch());
    const delta=current.grid && previous?.grid?motionBetween(current.grid,previous.grid):null;
    // A small shadow or a hand covering just part of the same card should
    // not submit another photo. Look for the overlap before skipping it.
    const same=delta?(delta.changed.length<7 || delta.fixed.length>=34):difference(previous,current)<15;
    if(multiple && previous && !previous.grid && same) previous.grid=current.grid;
    const moving=multiple?(!still || motionBetween(current.grid,still.grid).changed.length>2):difference(still,current)>9;
    if(delta && moving && overlappingCopies(current.grid,previous.grid,delta)) {
      slideUntil=now+1500;
      clearSpare();still=null;
      if(!movingSince && available) cue("wait","expand","Changing cards…");
      movingSince ||= now;
      return;
    }
    const swap=now<slideUntil;
    if(same && !swap && (!retryAt || now<retryAt)) {
      if(multiple) still=null;
      clearSpare();
      if(movingSince && !readingFrame) {
        if(lastName) cue("good","circle-check","Already scanned","Move to the next card");
        else if(!retryAt) cue("","camera","Scan card","Press the blue button to keep a photo.");
      }
      movingSince=0;
      return;
    }
    if(moving) {
      clearSpare();
      still=current;stableAt=now;settledFrames=1;
      movingSince ||= now;
      if(!readingFrame) {
        if(now-movingSince>1500) cue("warn","camera","Still moving","Hold steady or press Scan card.");
        else cue("wait","expand","Hold steady");
      }
      return;
    }
    if(multiple) {
      // Preserve a settled swap during a slow read or phone acknowledgement.
      if(swap && !available) slideUntil=now+1500;
      if(++settledFrames<3) return;
    }
    if(available && !spare && now-stableAt>=60 && now-stableAt<130) {
      try {rememberFrame(current,now);} catch {clearSpare();}
    }
    if(now-stableAt<130 || !available) return;
    // Both the desktop and phone readers use this lock to suppress a held
    // printing. Release it for one verified physical swap, including retries.
    if(swap) {lastName="";accepted=null;}
    slideUntil=0;
    const retry=!!retryAt && same && !swap;
    if(!retry) retries=0;
    previous=current;stableAt=now;retryAt=movingSince=0;
    readStill(current,retry);
  } catch {
    manual=true;controls();
    cue("warn","camera","Auto scan stopped","Use Scan card");
  }
}
async function readStill(current,retry) {
  const token={valid:()=>readingFrame===token && !paused && !manual && canScan(),
    lastName,lastRowId:lastName?lastRowId:null};
  readingFrame=token;
  cue("wait","spinner fa-spin","Reading card…");
  try {
    // Keep the printed number and expansion symbol on every retry.
    // The reader can try tighter views without losing the original pixels.
    const photo=await frame(1,current);
    if(!token.valid()) return;
    if(!photo) throw Error("Empty frame");
    const result=await recognize(photo,token);
    if(!token.valid()) return;
    if(result.error) {
      if(offline) {
        // Retry the same stationary card when the service comes back.
        previous=still=null;
        instructions();
      } else {
        retryAt=performance.now()+1200;
        cue("warn","camera","Retrying automatically","Hold the card still.");
      }
    } else if(result.name) {
      if(previous===current) {
        lastName=result.name;lastRowId=result.rowId;accepted=current;
        cue("good","circle-check",result.duplicate?"Already scanned":"Scanned",result.name+" · Move to the next card");
      }
    } else if(previous===current) {
      retries++;
      // A patterned playmat will never be low contrast. Once two consecutive
      // frames agree the previous card has gone, allow another copy by name.
      if(accepted && (result.empty || (!multiple && retries>=2)) && difference(current,accepted)>32) {
        lastName="";accepted=null;
      }
      retryAt=performance.now()+(retries===1?320:retries===2?1400:5000);
      if(result.retryPrinting) cue("wait","expand","Checking printing…","Keep the set and card number in view.");
      else if(result.empty) instructions();
      else if(!retry) cue("wait","magnifying-glass","Checking again…");
      else cue("","expand","No match yet","Move closer. Auto scan will retry.");
    }
  } catch {
    if(token.valid()){
      retryAt=performance.now()+1200;
      cue("warn","camera","Retrying automatically","Hold the card still.");
    }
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
  if(binder) {
    if(offline) cue("warn","triangle-exclamation","Reader offline","Reconnecting…");
    else if(manual) cue("","camera","Press Scan page");
    else if(previous) cue("good","circle-check","Page scanned","Move to the next cards.");
    else cue("","table-cells","Show cards in the camera","Move across the binder. Pause briefly over each group.");
    return;
  }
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
  markCards();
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
    startWatching();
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
  const fit=binder?Math.min:Math.max;
  const base=turn%180?fit(h/vw,w/vh):fit(w/vw,h/vh);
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

// During the normal settling interval keep one extra frame locally. Pick
// one intact exposure by fine detail in the collector line on either end.
// Never blend frames or send the spare image to the server.
let spare=null;
function clearSpare() {
  if(spare) spare.image.width=spare.image.height=1;
  spare=null;
}
function rememberFrame(current,now) {
  const image=document.createElement("canvas");
  drawFrame(image,1);
  spare={image,current,now};
}
function footerDetail(image) {
  const w=Math.min(400,Math.round(image.width*.45)),h=Math.min(155,Math.round(image.height*.17));
  const ctx=image.getContext("2d");
  function detail(x,y) {
    const data=ctx.getImageData(x,y,w,h).data;
    let sum=0;
    for(let i=5;i<data.length-4;i+=4) {
      if(i%(4*w)<4 || i%(4*w)>=4*w-4) continue;
      const v=2*data[i]-data[i-4]-data[i+4];
      // Clipping and compression speckles add little useful detail.
      if(Math.abs(v)>12) sum+=Math.min(Math.abs(v)-12,85);
    }
    return sum;
  }
  return Math.max(detail(0,image.height-h),detail(image.width-w,0));
}

function drawFrame(out,margin) {
  if(!live() || video.readyState<2) throw Error("Camera not ready");
  const params=projection(), {w,h,factor}=params;
  const eh=guide.getBoundingClientRect().height;
  const regionH=eh*margin,regionW=binder?guide.getBoundingClientRect().width:regionH*672/936;
  // Preserve sensor detail even when the on-screen preview is small.
  out.height=Math.max(80,Math.round(regionH/factor));
  out.width=Math.max(58,Math.round(regionW/factor));
  drawArea(out,params,x,y,regionW,regionH);
}
function frame(margin=1,current=null) {
  drawFrame(canvas,margin);
  let chosen=canvas;
  if(current && spare && margin===1 && performance.now()-spare.now<180 &&
     canvas.width===spare.image.width && canvas.height===spare.image.height &&
     difference(current,spare.current)<6) {
    try {
      if(footerDetail(spare.image)>footerDetail(canvas)*1.12) chosen=spare.image;
    } catch { /* Still send the current frame if pixel reads are unavailable. */ }
  }
  const earlier=spare;
  spare=null;
  return new Promise(resolve=>chosen.toBlob(blob=>{
    if(earlier) earlier.image.width=earlier.image.height=1;
    resolve(blob);
  },"image/jpeg",binder ? .96 : 1));
}
// The shutter always takes its own photo, including while AI is busy.
async function take() {
  if(!live() || adjusting || quick || !canWatch()) return;
  if(binder) return takePage(sample(),false);
  const id=generation;
  quick=true;
  readingFrame=null;retryAt=movingSince=slideUntil=0;still=null;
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
  generation++;quick=false;resetObservation();startWatching();controls();layout();instructions();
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
  clearSpare();
  paused=value;slideUntil=0;
  if(!value) {
    still=null;
    if(!previous || lastName) instructions();
  }
}
function setAutomatic(on) {
  manual=!on;
  resetObservation();instructions();controls();
}
return {init,start,stop,action,take,pause,align,setAutomatic,setBinder,markCards,setMultiple,
  get multiple(){return multiple;},
  // A paired phone learns asynchronously that a page had no usable cards.
  retryPage(delay) {
    if(binder && !manual) {previous=still=null;retryAt=performance.now()+delay;}
  },
  get binder(){return binder;},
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
    const ratio=binder?guide.getBoundingClientRect().width/height:672/936;
    out.width=binder?Math.round(600*Math.min(ratio,1)):432;
    out.height=binder?Math.round(600/Math.max(1,ratio)):602;
    drawArea(out,projection(),x,y,height*ratio,height);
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
  actionLabel(){return connecting?"Connecting…":!live()?"Retry camera":binder?"Scan page":"Scan card";}
};
})();

