// Camera controls stay over the viewfinder so printed text is visible while focusing.
window.createScannerLens = function({$, video, track, live, onInspect, onZoom, onResolution, toast, phone=false}) {
  const resolutions = [
    [3840,2160,"4K"], [2560,1440,"1440p"], [1920,1080,"1080p"], [1280,720,"720p"]
  ];
  let requested=3840, factor=1, focusTimer, applying=false, queued=false;
  try {
    const saved=Number(localStorage.getItem("scanner.resolution"));
    if(resolutions.some(r=>r[0]===saved)) requested=saved;
  } catch {}
  const options=()=>resolutions.map(([w,h,label])=>
    `<option value="${w}" ${requested===w?"selected":""}>${label} · ${w} × ${h}</option>`).join("");
  const resolution=()=>resolutions.find(r=>r[0]===requested);
  const zoomSteps=[1,1.25,1.5,1.75,2,2.5,3,3.5,4];
  function zoom(direction) {
    const index=direction===0?0:Math.max(0, Math.min(zoomSteps.length-1,zoomSteps.indexOf(factor)+direction));
    if(factor===zoomSteps[index]) return;
    factor=zoomSteps[index];
    $("#magnificationValue").textContent=factor+"×";
    $('[data-act="wider"]').disabled=index===0;
    $('[data-act="closer"]').disabled=index===zoomSteps.length-1;
    onZoom();
  }
  async function stream(deviceId) {
    const [w,h]=resolution();
    const request=strict=>navigator.mediaDevices.getUserMedia({audio:false,video:{
      width:strict?{exact:w}:{ideal:w},height:strict?{exact:h}:{ideal:h},
      resizeMode:{ideal:"none"},frameRate:{ideal:30},
      ...(deviceId?{deviceId:{exact:deviceId}}:phone?{facingMode:{ideal:"environment"}}:{})
    }});
    try {return await request(true);}
    catch(e) {
      if(e.name!=="OverconstrainedError" && e.name!=="ConstraintNotSatisfiedError") throw e;
      return request(false);
    }
  }
  function requestResolution(value) {
    const before=requested;
    requested=Number(value);
    if(!resolution()) {requested=before;return;}
    try {localStorage.setItem("scanner.resolution",String(requested));} catch {}
    if(before!==requested && live()) onResolution();
  }
  function update() {
    if(!live()) return;
    const {width,height,frameRate}=track().getSettings();
    const w=video.videoWidth||width, h=video.videoHeight||height;
    const long=Math.max(w,h),short=Math.min(w,h);
    const exact=requested===long && resolution()[1]===short;
    const label=resolutions.find(r=>r[0]===long && r[1]===short)?.[2]||short+"p";
    const dims=w+" × "+h+(frameRate?" · "+Math.round(frameRate)+" fps":"");
    $("#quality").innerHTML='<i class="fa-solid fa-sliders"></i> '+label;
    $("#quality").classList.toggle("fallback",!exact);
    $("#quality").title="Live "+dims+" · Resolution and focus";
    $("#actualResolution").textContent="Live "+dims+(exact?"":" · "+resolution()[2]+" unavailable");
    $("#actualResolution").classList.toggle("needs",!exact);
  }
  function sync() {
    if(!live()) return;
    update();
    $("#liveResolution").innerHTML=options();
    const caps=track().getCapabilities?.()||{}, config=track().getSettings();
    const modes=(caps.focusMode||[]).filter(m=>m==="continuous" || m==="manual");
    $("#focusRow").hidden=!modes.length;
    const mode=$("#focusMode"), slider=$("#focusDistance"), limits=caps.focusDistance;
    mode.replaceChildren(...modes.map(m=>new Option(m==="continuous"?"Continuous autofocus":"Manual",m,false,config.focusMode===m)));
    $("#distanceRow").hidden=mode.value!=="manual" || !limits;
    if(limits) {
      slider.min=limits.min;
      slider.max=limits.max;
      slider.step=limits.step || "any";
      slider.value=config.focusDistance ?? limits.min;
      $("#focusValue").textContent=slider.value;
    }
    $("#focusInfo").textContent=modes.length?"":"Focus is controlled by the camera.";
  }
  // Serialize slider updates so an old setting cannot win a race with a new one.
  async function focus() {
    if(!live()) return;
    if(applying) {queued=true;return;}
    applying=true;
    const t=track(), mode=$("#focusMode").value;
    const rule={focusMode:mode};
    if(mode==="manual" && t.getCapabilities?.().focusDistance)
      rule.focusDistance=Number($("#focusDistance").value);
    try {
      await t.applyConstraints({advanced:[rule]});
      if(t!==track() || queued) return;
      const current=t.getSettings();
      if(current.focusMode && current.focusMode!==mode) throw Error();
      $("#focusInfo").textContent="";
      if(current.focusDistance!=null && mode==="manual") {
        $("#focusDistance").value=current.focusDistance;
        $("#focusValue").textContent=$("#focusDistance").value;
      }
      update();
    } catch {
      if(t===track() && !queued) {
        sync();
        $("#focusInfo").textContent="Could not change focus. Check the camera software.";
      }
    } finally {
      applying=false;
      if(queued) {queued=false;focus();}
    }
  }
  $("#liveResolution").onchange=e=>requestResolution(e.target.value);
  $("#focusMode").onchange=e=>{
    $("#distanceRow").hidden=e.target.value!=="manual" || !track()?.getCapabilities?.().focusDistance;
    focus();
  };
  $("#focusDistance").oninput=e=>{
    $("#focusValue").textContent=e.target.value;
    clearTimeout(focusTimer);
    focusTimer=setTimeout(focus,70);
  };
  video.addEventListener("resize",update);
  function toggle() {
    if(!$("#lens").hidden) return close();
    $("#lens").hidden=false;
    sync();
    onInspect(true);
  }
  function close() {
    clearTimeout(focusTimer);
    queued=false;
    $("#lens").hidden=true;
    onInspect(false);
  }
  function connected() {
    sync();
    if($("#quality").classList.contains("fallback"))
      toast(resolution()[2]+" unavailable. "+$("#actualResolution").textContent.split(" · "+resolution()[2])[0]);
  }
  return {stream,connected,zoom,close,toggle,options,requestResolution,get factor(){return factor;}};
};
