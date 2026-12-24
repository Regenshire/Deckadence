// History is opened for one specific card, binder or set from the catalogue.
(() => {
"use strict";
const prices=window.CataloguePrices;
const {money,vendors}=prices;
const {icon:I,escapeText:E}=window.CommanderCards;
const when=at=>new Date(at).toLocaleDateString("en-US",{month:"short",day:"numeric",year:"numeric"});
const hour=at=>new Date(at).toLocaleTimeString("en-US",{hour:"numeric",minute:"2-digit",second:"2-digit"});
const num=n=>n.toLocaleString("en-US");
const amount=p=>money(p.cents)+(p.known && p.known<p.qty?" + ?":"");
const signed=n=>n==null?"—":(n>0?"+":"")+money(n);
const change=n=>`<span class="${n>0?"dh-up":n<0?"dh-down":""}">${signed(n)}</span>`;
const complete=p=>p && p.known===p.qty;
const baseline=p=>p.reason==="Tracking enabled"||p.reason==="Tracked binders changed";
const difference=(p,prev)=>complete(p)&&complete(prev)&&!baseline(p)?p.cents-prev.cents:null;
const stat=(icon,label,value)=>`<div><span>${I(icon)} ${label}</span><b>${value}</b></div>`;
const period={Day:"Daily",Week:"Weekly",Month:"Monthly",Quarter:"Quarterly",Year:"Yearly"};
let refresh=null,timer;
prices.subscribe(()=>{
  clearTimeout(timer);
  if(refresh)timer=setTimeout(()=>refresh?.(),500);
});

function open(dialog,query,options){
  const $=selector=>dialog.querySelector(selector);
  const isCard=query.scope==="card";
  const title=isCard?"Card price history":["edition","assigned"].includes(query.scope)?"Set price history":"Collection price history";
  let source=Object.hasOwn(vendors,prices.source)?prices.source:"manapool";
  let records=[],points=[],months=3,limit=8,request=0,layout=null,loadedSource=null;
  dialog.className=options.wish?"dh-wish":"";
  dialog.innerHTML=`
    <header class="dh-head">
      ${I("chart-line")}<h2 id="history-title">${title}</h2>
      ${options.configure?`<button class="plain" id="dh-settings" title="Binder settings" aria-label="Binder settings">${I("gear")}<span>${options.enabled?period[options.interval]:"Off"}</span></button>`:""}
      <button class="plain tiny" id="dh-size" aria-label="Maximize" title="Maximize">${I("expand")}</button>
      <button class="plain tiny" id="dh-close" aria-label="Close price history" title="Close">${I("xmark")}</button>
    </header>
    <div class="dh-scroll">
      <div class="dh-tools">
        <div><h3>${E(options.title)}</h3><span>${E(options.subtitle)}</span></div>
        <label>${I("tags")}<select id="dh-source" aria-label="History price source">${Object.entries(vendors).map(([id,name])=>`<option value="${id}">${E(name)}</option>`).join("")}</select> USD</label>
      </div>
      <div id="dh-message" role="status">Loading history…</div>
      <section id="dh-body" hidden>
        <div class="dh-row">
          <div class="dh-current" aria-live="polite"></div>
          <div id="dh-ranges" role="group" aria-label="Chart time range">
            ${[1,3,6,12,0].map(n=>`<button type="button" class="plain" data-months="${n}">${n===12?"1Y":n?n+"M":"All"}</button>`).join("")}
          </div>
        </div>
        <div class="dh-plot">
          <svg id="dh-chart" role="img"></svg><div class="dh-hint" hidden></div>
          <div id="dh-note" hidden></div>
        </div>
        <div class="dh-details"></div>
        <div class="dh-list-head"><h3>${isCard?"Price updates":"Activity"}</h3><span class="dh-period"></span></div>
        <table class="dh-table">
          <thead><tr><th>Date</th><th>${isCard?"Source":"Activity"}</th><th>Change</th><th>${isCard?"Price":"Owned value"}</th></tr></thead>
          <tbody></tbody>
        </table>
        <button id="dh-more" class="plain">Show more</button>
      </section>
    </div>`;
  const graph=$("#dh-chart"),note=$("#dh-note"),message=$("#dh-message"),body=$("#dh-body");
  const sourceSelect=$("#dh-source");
  sourceSelect.value=source;
  sourceSelect.onchange=()=>{source=sourceSelect.value;limit=8;load();};
  $("#dh-close").onclick=()=>dialog.close();
  function settings(){dialog.close();options.configure();}
  if(options.configure)$("#dh-settings").onclick=settings;
  $("#dh-size").onclick=ev=>{
    const max=dialog.classList.toggle("dh-max");
    const b=ev.currentTarget;
    b.innerHTML=I(max?"compress":"expand");
    b.title=max?"Restore":"Maximize";
    b.setAttribute("aria-label",b.title);
  };
  $("#dh-ranges").onclick=ev=>{
    const b=ev.target.closest("[data-months]");
    if(b){months=+b.dataset.months;limit=8;render();}
  };
  $("#dh-more").onclick=()=>{limit=limit>=points.length?8:limit+50;table();};
  const resize=new ResizeObserver(plot);
  resize.observe(graph);
  dialog.onclose=()=>{
    request++;
    resize.disconnect();
    refresh=null;
    dialog.replaceChildren();
    dialog.onclose=null;
  };
  dialog.showModal();
  refresh=()=>load(true);
  load();

  async function load(silent=false){
    const id=++request;
    if(!silent){
      loadedSource=null;
      message.hidden=false;
      message.textContent="Loading history…";
      body.hidden=true;
    }
    try{
      const response=await fetch("/card-catalogue/price-history",{
        method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({...query,provider:source})
      });
      const data=await response.json();
      if(id!==request||!dialog.open)return;
      if(!response.ok||!data.ok)throw Error(data.message||"Could not load price history.");
      if(silent&&source===loadedSource&&records.length===data.records.length&&records.at(-1)?.at===data.records.at(-1)?.at)return;
      loadedSource=source;
      records=data.records;
      render();
    }catch(error){
      if(id!==request||!dialog.open)return;
      loadedSource=null;
      body.hidden=true;
      message.hidden=false;
      message.textContent=error.message;
    }
  }
  function render(){
    const on=options.enabled;
    message.hidden=on&&records.length>0;
    body.hidden=!records.length;
    if(!on){
      message.innerHTML=options.configure?
        `<strong>Price history is off for this binder.</strong><button class="primary" id="dh-enable">${I("gear")} Binder settings</button>`:
        "To start tracking, open a binder’s settings and select Enable Price History.";
      if(options.configure)$("#dh-enable").onclick=settings;
    }else if(!records.length){
      message.textContent=isCard?"Waiting for the first "+vendors[source]+" price for this printing.":"No owned cards recorded for this set in tracked binders.";
    }
    if(!records.length)return;
    const cutoff=new Date();
    const day=cutoff.getDate();
    cutoff.setMonth(cutoff.getMonth()-months,1);
    cutoff.setDate(Math.min(day,new Date(cutoff.getFullYear(),cutoff.getMonth()+1,0).getDate()));
    points=months?records.filter(p=>p.at>=cutoff.getTime()):records;
    for(const b of dialog.querySelectorAll("[data-months]"))b.setAttribute("aria-pressed",+b.dataset.months===months);
    const latest=records.at(-1),first=points[0];
    const continuous=points.length>1 && points.every((p,i)=>complete(p)&&(!i||(!baseline(p)&&p.flow!=null)));
    const delta=continuous?latest.cents-first.cents:null;
    const percent=continuous&&first.cents?" ("+(delta>0?"+":"")+(delta*100/first.cents).toFixed(1)+"%)":"";
    const meta=isCard?"Price per card":"Owned value · "+num(latest.qty)+" "+(latest.qty===1?"card":"cards");
    $(".dh-current").innerHTML=`<span>${meta}</span><div><b>${amount(latest)}</b>
      ${continuous?`<strong>${change(delta)}${percent}</strong>`:""}</div>
      <small>${when(latest.at)}${complete(latest)?"":" · "+num(latest.known)+" of "+num(latest.qty)+" priced"}</small>`;
    const stats=$(".dh-details");
    stats.hidden=!points.length;
    if(points.length){
      const flow=continuous?points.slice(1).reduce((n,p)=>n+p.flow,0):null;
      stats.innerHTML=stat("clock","Starting value",amount(first))+(isCard?
        stat("arrow-down","Period low",money(points.reduce((n,p)=>Math.min(n,p.cents),first.cents)))+
        stat("arrow-up","Period high",money(points.reduce((n,p)=>Math.max(n,p.cents),first.cents))):
        stat("chart-line","Price changes",change(continuous?delta-flow:null))+
        stat("layer-group","Cards in / out",signed(flow)));
    }
    $(".dh-period").textContent=points.length?(when(first.at)+(points.length>1?" – "+when(latest.at):"")):"";
    table();
    plot();
  }
  function description(p){
    if(isCard)return vendors[source];
    if(!p.added&&!p.removed)return p.reason;
    return [p.added?"Added "+num(p.added):"",p.removed?"Removed "+num(p.removed):""].filter(Boolean).join(" · ");
  }
  function table(){
    $("tbody").innerHTML=points.slice(-limit).reverse().map((p,j)=>{
      const i=points.length-1-j;
      const detail=isCard?(p===records[0]?"First price":p.reason):p.detail||
        (complete(p)?num(p.qty)+(p.qty===1?" card":" cards"):num(p.known)+" of "+num(p.qty)+" priced");
      const icon=p.added&&p.removed?"right-left":p.added?"plus":p.removed?"minus":isCard?"tag":"chart-line";
      return `<tr data-point="${i}"><td>${when(p.at)}<small>${hour(p.at)}</small></td>
        <td><div class="dh-event">${I(icon)}<div><b>${description(p)}</b><small>${E(detail)}</small></div></div></td>
        <td>${change(difference(p,points[i-1]))}</td><td>${amount(p)}</td></tr>`;
    }).join("");
    $("#dh-more").hidden=points.length<=8;
    $("#dh-more").textContent=limit>=points.length?"Show less":"Show more";
    $(".dh-table").hidden=!points.length;
    $(".dh-list-head").hidden=!points.length;
  }
  // Use elapsed time on the x-axis. Missing quotes and re-enabling tracking
  // break the line so the chart never turns partial coverage into a loss.
  function plot(){
    hide();
    layout=null;
    const w=graph.clientWidth,h=graph.clientHeight;
    if(body.hidden||w<80||!h)return;
    const priced=points.filter(complete);
    graph.replaceChildren();
    graph.setAttribute("aria-label",options.title+". Historical values are listed below.");
    note.hidden=priced.length>1;
    note.textContent=!points.length?"No updates in this range. Select All to see earlier history.":
      !priced.length?"Waiting for "+vendors[source]+" prices for all owned cards.":
      points.length>1||records.length>1?"One complete value in this period.":"First value recorded. The next update will start the trend.";
    if(!priced.length)return;
    const first=points[0].at,last=points.at(-1).at;
    const min=priced.reduce((n,p)=>Math.min(n,p.cents),Infinity);
    const max=priced.reduce((n,p)=>Math.max(n,p.cents),0);
    const raw=Math.max(1,(max-min)/4||max*.02);
    const unit=10**Math.floor(Math.log10(raw));
    const step=[1,2,2.5,5,10].map(n=>Math.ceil(n*unit)).find(n=>n>=raw);
    const lower=Math.max(0,Math.floor(min/step)*step-(min===max?2*step:0));
    const upper=Math.max(lower+step*4,Math.ceil(max/step)*step);
    const left=money(upper).length*6.7+15,right=w-10,bottom=h-29,top=15;
    const x=p=>first===last?(left+right)/2:left+(right-left)*(p.at-first)/(last-first);
    const y=p=>bottom-(p.cents-lower)/(upper-lower)*(bottom-top);
    layout={x,y,priced};
    const label=(a,b,value,align="middle")=>`<text x="${a}" y="${b}" text-anchor="${align}">${value}</text>`;
    let svg='<defs><linearGradient id="dh-fill" x1="0" y1="0" x2="0" y2="1"><stop stop-color="currentColor" stop-opacity=".23"/><stop offset="100%" stop-color="currentColor" stop-opacity="0"/></linearGradient></defs>';
    for(let v=lower;v<=upper;v+=step){
      const yy=y({cents:v});
      svg+=`<path d="M${left} ${yy}H${right}" stroke="var(--line)" stroke-dasharray="4 4"/>`+label(left-9,yy+4,money(v),"end");
    }
    const span=last-first;
    const count=span===0?1:Math.max(2,Math.min(7,Math.floor((right-left)/90),
      span>=86400000?Math.floor(span/86400000)+1:Math.floor(span/1000)+1));
    const format=span<86400000?{hour:"numeric",minute:"2-digit",...(span<360000?{second:"2-digit"}:{})}:
      span>31536000000?{month:"short",year:"2-digit"}:{month:"short",day:"numeric"};
    if(!span)svg+=label(x(points[0]),h-7,when(first));
    else if(span<1000)svg+=label((left+right)/2,h-7,hour(first));
    else for(let i=0;i<count;i++){
      const at=first+span*i/(count-1);
      svg+=label(x({at}),h-7,new Date(at).toLocaleString("en-US",format),!i?"start":i===count-1?"end":"middle");
    }
    let path="",start,end,markers="";
    function line(){
      if(path)svg+=`<path d="${path}V${bottom}H${start}Z" fill="url(#dh-fill)"/><path d="${path}" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linejoin="round"/>`;
      path="";
    }
    for(const p of points){
      if(!complete(p)||baseline(p))line();
      if(!complete(p))continue;
      const xx=x(p),yy=y(p);
      if(!path)start=xx;
      path+=(path?"L":"M")+xx+" "+yy;
      const event=p.added!==p.removed;
      if(event){
        const plus=p.added>p.removed;
        markers+=`<circle cx="${xx}" cy="${yy}" r="7" fill="${plus?"var(--blue)":"#ff9287"}" stroke="var(--soft)" stroke-width="1.6"/>
        <path d="M${xx-3} ${yy}h6${plus?"m-3 -3v6":""}" stroke="var(--soft)" stroke-width="1.7" stroke-linecap="round"/>`;
      }else if(p===priced.at(-1)||p===priced[0]||baseline(p)||!end||xx-end>18){
        markers+=`<circle cx="${xx}" cy="${yy}" r="${p===priced.at(-1)?4.5:2.5}" stroke="currentColor" fill="${p===priced.at(-1)?"currentColor":"var(--soft)"}" stroke-width="1.7"/>`;
      }
      end=xx;
    }
    line();
    graph.innerHTML=svg+markers+'<g id="dh-cross" visibility="hidden"><path stroke="var(--muted)" stroke-dasharray="3 3"/><circle r="5" stroke="var(--soft)" stroke-width="2" fill="currentColor"/></g>';
  }
  function hide(){
    $(".dh-hint").hidden=true;
    $("#dh-cross")?.setAttribute("visibility","hidden");
    $(".dh-active")?.classList.remove("dh-active");
  }
  function inspect(p){
    hide();
    if(!layout||!complete(p))return;
    const x=layout.x(p),y=layout.y(p),cross=$("#dh-cross");
    cross.setAttribute("visibility","visible");
    cross.setAttribute("transform","translate("+x+" "+y+")");
    cross.querySelector("path").setAttribute("d","M0 "+(15-y)+"V"+(graph.clientHeight-29-y));
    const hint=$(".dh-hint");
    hint.innerHTML=`<span>${when(p.at)} · ${hour(p.at)}</span><strong>${money(p.cents)}</strong>${description(p)}`;
    hint.hidden=false;
    hint.style.left=Math.max(0,Math.min(graph.clientWidth-hint.offsetWidth,x>graph.clientWidth*.55?x-hint.offsetWidth-12:x+12))+"px";
    hint.style.top=Math.max(0,Math.min(graph.clientHeight-hint.offsetHeight,y-42))+"px";
    $('tr[data-point="'+points.indexOf(p)+'"]')?.classList.add("dh-active");
  }
  graph.onpointermove=graph.onpointerdown=e=>{
    if(!layout)return;
    const pos=e.clientX-graph.getBoundingClientRect().left;
    const {priced,x}=layout;
    inspect(priced.reduce((a,b)=>Math.abs(x(a)-pos)<Math.abs(x(b)-pos)?a:b));
  };
  graph.onpointerleave=hide;
  $("tbody").onpointerover=e=>{
    const tr=e.target.closest("[data-point]");
    if(tr)inspect(points[+tr.dataset.point]);
  };
  $("tbody").onpointerleave=hide;
}
window.CatalogueHistory={open};
})();
