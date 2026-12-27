// Collection Helper compares the current catalogue with local set checklists.
// Filters never change lots, binder preferences, or the catalogue sort.
(() => {
'use strict';
const host=document.getElementById('collectionHelper');
if(!host.shadowRoot){
  const template=host.querySelector('template');
  host.attachShadow({mode:'open'}).append(template.content);
}
const root=host.shadowRoot, $=s=>root.querySelector(s), $$=s=>Array.from(root.querySelectorAll(s));
const inv=window.CatalogueInventory;
const esc=window.CommanderCards.escapeText;
const sets=Object.create(null);
const rarities={common:'Common',uncommon:'Uncommon',rare:'Rare',mythic:'Mythic',special:'Special',bonus:'Bonus'};
const fields={rarity:rarities,foil:{0:'Regular',1:'Foil',2:'Etched'},treatment:inv.treatmentOptions};
const selected=Object.fromEntries(Object.keys(fields).map(key=>[key,new Set()]));
const chosen=new Set(), perPage=48;
let codes=[], folder=null, current=null, page=0, lightbox=[], cursor=0, pending;
const pref='deckadence.catalogue.collectionHelper.';
function recall(key,initial){
  try{return localStorage.getItem(pref+key)||initial;}catch{return initial;}
}
function remember(key,value){
  try{localStorage.setItem(pref+key,value);}catch{}
}
let view=recall('view','grid')==='list'?'list':'grid';
const collator=new Intl.Collator('en',{numeric:true,sensitivity:'base'});
const usd=new Intl.NumberFormat('en-US',{style:'currency',currency:'USD'});
const price=n=>n==null?'—':usd.format(n/100);
const num=n=>n.toLocaleString('en-US');
const symbol=(code,rarity='')=>{
  const [label,path]=sets[code]||[];
  const icon=path && /^[\w./-]+$/.test(path) ? ' style="--icon:url('+esc(host.dataset.static+path)+')"' : '';
  return '<i aria-hidden="true"'+icon+' class="symbol '+esc(rarity)+(icon?'':' fa-solid fa-diamond')+'" title="'+esc(rarities[rarity]||label||'')+'"></i>';
};
const glyph=(name,cls='')=>'<i aria-hidden="true" class="fa-solid fa-'+name+' '+cls+'"></i>';
const finder=$('#finder'),out=$('#out'),inspect=$('#inspect'),mobile=matchMedia('(max-width:760px)');

const folderName=()=>folder===null?'All owned cards':inv.binderPath(folder);
const finishName=c=>c.finish===1 && c.treatments.length
  ? c.treatments.map(k=>fields.foil[k]).join(' / ') : fields.foil[c.finish];
const inScope=(lot,all,sub,proxies)=>(lot.status===0 || (proxies && lot.status===1)) && (all || folder===null || lot.binder===folder ||
  (sub && inv.binderTree().nodes[lot.binder]?.ancestors.includes(folder)));

async function request(url,options={}){
  pending?.abort();
  const controller=pending=new AbortController();
  const response=await fetch(url,{...options,cache:'no-store',signal:controller.signal});
  const result=await response.json();
  if(!response.ok||!result.ok)throw Error(result.message||'Could not load the card library.');
  return result;
}
let generatingPDF=false;
function updateOutputs(){
  const disabled=!current?.missing.length||out.getAttribute('aria-busy')==='true';
  $('#print').disabled=$('#looking').disabled=generatingPDF||disabled;
  $('#export').disabled=disabled;
}
function busy(active){
  out.setAttribute('aria-busy',String(active));
  $('#run').disabled=active;
  updateOutputs();
}
function empty(title,message){
  current=null;
  $('#summary').hidden=$('#count').hidden=$('#pager').hidden=$('#printingCount').hidden=true;
  updateOutputs();
  out.innerHTML='<div class="empty">'+glyph('magnifying-glass')+'<h2>'+esc(title)+'</h2><p>'+esc(message)+'</p></div>';
}
function requestError(error){
  if(error.name==='AbortError')return;
  busy(false);
  empty('Could not load cards',error.message);
  warn(error.message,$('#setSearch'));
}

function drawSets(){
  const q=$('#setSearch').value.trim().toLowerCase();
  const shown=codes.filter(c=>(c+' '+sets[c][0]).toLowerCase().includes(q));
  if(!q)shown.sort((a,b)=>Number(chosen.has(b))-Number(chosen.has(a)));
  else shown.sort((a,b)=>Number(b.toLowerCase()===q)-Number(a.toLowerCase()===q));
  $('#setList').innerHTML=shown.map(code=>'<label class="setRow" title="'+esc(sets[code][0])+'"><input type="checkbox" value="'+esc(code)+'" '+(chosen.has(code)?'checked':'')+'>'+symbol(code)+'<span><span class="setName">'+esc(sets[code][0])+'</span><small>'+esc(code)+'</small></span></label>').join('')||'<p class="empty">No matching sets</p>';
  $('#setList').scrollTop=0;
  updateChosen();
}
function updateChosen(){
  $('#chosen').textContent=chosen.size;
  $('#chosen').title=[...chosen].join(', ');$('#clear').disabled=!chosen.size;
  $('#error').hidden=true;
}
$('#setList').onchange=e=>{
  if(e.target.checked)chosen.add(e.target.value);else chosen.delete(e.target.value);
  updateChosen();
};
$('#setSearch').oninput=drawSets;
$('#setSearch').onkeydown=e=>{
  if(e.key==='Enter'){
    e.preventDefault();
    const first=$$('#setList input').find(el=>el.value===e.target.value.trim().toUpperCase())||$('#setList input');
    if(first){chosen.add(first.value);$('#setSearch').value='';drawSets();}
  }
};
$('#clear').onclick=()=>{chosen.clear();$('#setSearch').value='';drawSets();$('#setSearch').focus();};
function placeMenu(button,menu){
  const rect=button.getBoundingClientRect();
  const space=Math.max(innerHeight-rect.bottom,rect.top)-12;
  menu.style.maxHeight=Math.min(340,Math.max(100,space))+'px';
  const w=menu.offsetWidth,h=menu.offsetHeight;
  const left=menu.id==='printMenu'?rect.right-w:rect.left;
  menu.style.left=Math.max(6,Math.min(innerWidth-w-6,left))+'px';
  const down=rect.bottom+5;
  menu.style.top=Math.max(6,down+h<innerHeight-6?down:rect.top-h-5)+'px';
}
function syncSelect(key){
  const values=[...selected[key]].map(k=>fields[key][k]);
  $('#'+key+' span').textContent=!values.length?'Any':values.length===1?values[0]:values.length+' selected';
  $('#'+key).title=values.join(', ')||'Any';
  for(const el of $$('#'+key+'Menu input'))el.checked=el.value?selected[key].has(el.value):!values.length;
}
function drawOptions(key){
  const menu=$('#'+key+'Menu');
  const items=[['','Any'],...Object.entries(fields[key])];
  if(key==='foil'){
    const specials=items.splice(4).sort(([a,x],[b,y])=>collator.compare(x,y));
    const surge=specials.findIndex(([k])=>k==='surgefoil');
    if(surge>=0)specials.unshift(...specials.splice(surge,1));
    items.push(...specials);
  }
  menu.innerHTML=items.map(([value,title],i)=>
    (i===4&&key==='foil'?'<div class="groupTitle">Special foils</div>':'')+
    '<label><input type="checkbox" value="'+esc(value)+'">'+esc(title)+
    (value&&key==='rarity'?symbol(null,value):'')+'</label>').join('');
  syncSelect(key);
}
for(const key of Object.keys(fields)){
  const trigger=$('#'+key),menu=$('#'+key+'Menu');
  menu.onchange=e=>{
    const {value,checked}=e.target;
    if(!value)selected[key].clear();else if(checked)selected[key].add(value);else selected[key].delete(value);
    syncSelect(key);
  };
  menu.addEventListener('toggle',()=>{if(menu.matches(':popover-open'))placeMenu(trigger,menu);});
}
function hideMenus(){for(const el of $$('.menu:popover-open'))el.hidePopover();}
$('.controls').onscroll=hideMenus;
window.addEventListener('resize',hideMenus);
function updateScope(){
  $('#all').disabled=folder===null;
  $('#sub').disabled=$('#all').checked||!inv.binderTree().nodes[folder]?.children.length;
}
$('#all').onchange=updateScope;
const copies=$('#copies');
function updateCopies(){$('#minus').disabled=!(copies.valueAsNumber>1);}
copies.oninput=updateCopies;
$('#minus').onclick=()=>{copies.stepDown();updateCopies();};
$('#plus').onclick=()=>{copies.stepUp();updateCopies();};
function reset(){
  hideMenus();copies.value='1';updateCopies();chosen.clear();$('#setSearch').value='';$('#min').value='';$('#max').value='';
  for(const key of Object.keys(fields)){selected[key].clear();syncSelect(key);}
  $('#sub').checked=true;$('#all').checked=false;$('#proxies').checked=false;
  if($('#daggers'))$('#daggers').checked=false;
  updateScope();drawSets();$('.controls').scrollTop=0;
}
$('#reset').onclick=()=>{reset();$('#setSearch').focus();};
$('#filters').oninput=()=>{$('#error').hidden=true;};
function warn(text,input){
  const error=$('#error');error.textContent=text;error.hidden=false;input.focus();
  error.scrollIntoView({block:'nearest'});return false;
}
const cents=el=>el.value===''?null:Math.round(el.valueAsNumber*100);


function holdings(all,sub,proxies){
  const counts=new Map();
  for(const lot of inv.lots.values()){
    if(!inScope(lot,all,sub,proxies))continue;
    const card=inv.byID.get(lot.uid);
    const id=card?.scryfallId||lot.uid;
    const qty=counts.get(id)||[0,0,0];
    qty[lot.finish]+=lot.qty;
    counts.set(id,qty);
  }
  return counts;
}

function countHeld(qty,card,finish,foil,treatment){
  if(foil.length)return qty[finish];
  // With Any finish, only matching copies contribute to this printing's goal.
  return qty.reduce((sum,n,i)=>sum+(n&&inv.matchesTreatment(card,i,treatment)?n:0),0);
}

function unitPrice(offers){
  const prices={};
  for(const [vendor,cents] of Object.entries(offers))prices[vendor]={price:cents/100};
  const quote=window.DeckadencePrices.select(prices,window.CataloguePrices.source);
  return quote.price==null?null:Math.round(quote.price*100);
}

async function run(){
  hideMenus();
  const min=cents($('#min')),max=cents($('#max'));
  if(!chosen.size)return warn('Select at least one set.',$('#setSearch'));
  if(min!==null&&max!==null&&min>max)return warn('Max Price must be at least Min Price.',$('#max'));
  const all=$('#all').checked,sub=$('#sub').checked&&!$('#sub').disabled,proxies=$('#proxies').checked;
  const daggers=!!$('#daggers')?.checked;
  const rarity=[...selected.rarity],foil=[...selected.foil],treatment=[...selected.treatment];
  const codes=[...chosen].sort(collator.compare);
  const target=copies.valueAsNumber;
  if(!Number.isSafeInteger(target)||target<1)return warn('Enter a whole number of copies, starting at 1.',copies);
  const scope=(all||folder===null?(proxies?'All owned and proxy cards':'All owned cards'):
    folderName()+(sub?' and subfolders':'')+(proxies?' · Includes proxies':''));
  busy(true);
  try{
    const {cards}=await request(host.dataset.url,{
      method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({sets:codes})
    });
    const counts=holdings(all,sub,proxies);
    const missing=[];
    let total=0;
    for(const card of cards){
      // The marker can precede another suffix, e.g. SOI #265†a.
      if(!daggers&&card.no.includes('†'))continue;
      if(rarity.length&&!rarity.includes(card.rarity))continue;
      const prices=card.offers.map(unitPrice);
      const eligible=card.available.filter(i=>{
        if(!inv.matchesTreatment(card,i,treatment))return false;
        if(foil.length&&!foil.includes(String(i))&&!(i===1&&card.treatments.some(t=>foil.includes(t))))return false;
        const n=prices[i];
        return (min===null||n!=null&&n>=min)&&(max===null||n!=null&&n<=max);
      });
      if(!eligible.length)continue;
      // Any finish is one goal per printing. Explicit finishes are separate goals.
      // Filtering the available slots once avoids double-counting Foil + Surge Foil.
      const variants=foil.length?eligible:[eligible.reduce((a,b)=>(prices[b]??Infinity)<(prices[a]??Infinity)?b:a)];
      const qty=counts.get(card.sid||card.uid)||[0,0,0];
      for(const finish of variants){
        total+=target;
        const have=countHeld(qty,card,finish,foil,treatment);
        if(have<target)missing.push({...card,finish,have,need:target-have,cost:prices[finish]});
      }
    }
    current={codes,rarity,foil,treatment,min,max,target,total,missing,scope,proxies,all,sub,daggers};
    $('#error').hidden=true;
    finder.classList.remove('filtering');
    busy(false);
    summarize();
    order();
  }catch(error){requestError(error);}
}
$('#filters').onsubmit=e=>{e.preventDefault();run();};
function summarize(){
  const {total,missing,codes,scope}=current;
  const known=missing.filter(c=>c.cost!=null).length;
  current.needed=missing.reduce((n,c)=>n+c.need,0);
  const sum=missing.reduce((v,c)=>v+(c.cost??0)*c.need,0);
  const estimate=!missing.length?price(0):!known?'—':price(sum)+(known<missing.length?' + ?':'');
  current.estimate=estimate;
  const collected=total-current.needed;
  $('#place').textContent=scope;
  $('#place').title=scope;
  $('#summary').hidden=$('#count').hidden=$('#printingCount').hidden=false;
  const percent=total?Math.min(missing.length?99:100,Math.round(collected*100/total)):0;
  const names=codes.map(c=>sets[c][0]).join(' · ');
  const name=codes.length===1?sets[codes[0]][0]:codes.length+' sets';
  const desc=codes.length===1?codes[0]:codes.slice(0,3).join(', ')+(codes.length>3?' +'+(codes.length-3):'');
  const tip=known+' of '+missing.length+' priced · Cached near-mint prices in USD. '+(current.foil.length?'':'Lowest matching finish per printing.');
  $('#summary').innerHTML='<div class="ring"><svg viewBox="0 0 42 42" aria-hidden="true"><circle cx="21" cy="21" r="18.5" fill="none" stroke="#374450" stroke-width="3"/><circle cx="21" cy="21" r="18.5" pathLength="100" stroke-dasharray="'+(total?collected*100/total:0)+' 100" stroke-linecap="round" fill="none" stroke="currentColor" stroke-width="3"/></svg>'+(total?percent+'%':'—')+'</div>'+
  '<div class="progressCopy"><div class="progressTitle" title="'+esc(names)+'">'+esc(name)+'</div>'+
  '<div class="who" title="'+esc(scope)+'">'+(codes.length===1?symbol(codes[0]):glyph('layer-group'))+'<span class="headText">'+esc(desc)+'</span><span>·</span><span>'+num(collected)+' of '+num(total)+' collected</span></div></div>'+
  '<div class="estimate" title="'+esc(tip)+'"><small>Estimated cost</small><strong>'+estimate+'</strong></div>';
  $('#count').textContent=num(current.needed);
  $('#printingCount').textContent=current.target>1&&missing.length?'· '+num(missing.length)+(missing.length===1?' printing':' printings'):'';
  updateOutputs();
  if(shopping.open){
    if(missing.length)renderStore();
    else shopping.close();
  }
}


// Each list header and its equivalent grid sort share one preference.
// The checklist keeps its own order, independent of the on-screen results.
const columns=[
  ['name','Card','Name A–Z','Name Z–A'],
  ['set','Set / #','Set Code / #','Set Code / # ↓'],
  ['rarity','Rarity','Rarity low to high','Rarity high to low','rarity'],
  ['finish','Finish','Finish A–Z','Finish Z–A','finish'],
  ['have','Have','Fewest owned','Most owned','numeric haveHead'],
  ['need','Need','Fewest needed','Most needed','numeric'],
  ['cost','Each','Price low to high','Price high to low','cost']
];
const orders=[columns[1],columns[0],...columns.slice(2)].flatMap(([key,,up,down])=>[[key,up],[key+'-desc',down]]);
const sortPref=key=>{
  const saved=recall(key,'set');
  return orders.some(([id])=>id===saved)?saved:'set';
};
const sort=$('#sort');
sort.innerHTML=orders.map(([key,title])=>'<option value="'+key+'">'+title+'</option>').join('');
sort.value=sortPref('sort');
const groupSort=(a,b)=>collator.compare(a.code,b.code)||collator.compare(a.no,b.no)||a.finish-b.finish||collator.compare(a.name,b.name);
const ranks=Object.keys(rarities);
function compareBy(sort){
  const key=sort.split('-')[0],direction=sort.endsWith('-desc')?-1:1;
  return (a,b)=>{
    if(key==='cost'&&(a.cost==null)!==(b.cost==null))return a.cost==null?1:-1;
    let diff;
    switch(key){
      case 'name':diff=collator.compare(a.name,b.name);break;
      case 'finish':diff=collator.compare(finishName(a),finishName(b));break;
      case 'rarity':diff=ranks.indexOf(a.rarity)-ranks.indexOf(b.rarity);break;
      case 'set':diff=groupSort(a,b);break;
      default:diff=a[key]-b[key];
    }
    return diff*direction||groupSort(a,b);
  };
}
function order(){
  if(!current)return;
  current.missing.sort(compareBy(sort.value));
  page=0;
  showResults();
}
sort.onchange=()=>{remember('sort',sort.value);order();};
function sortColumn(key){
  const down=sort.value===key || (!sort.value.startsWith(key)&&['cost','need','have','rarity'].includes(key));
  sort.value=key+(down?'-desc':'');
  sort.onchange();
  $('[data-column="'+key+'"]').focus({preventScroll:true});
}

function image(card,back=false){
  const src='/chaos-card-image-preview/'+encodeURIComponent(card.uid)+'?original_art=1'+(back?'&amp;face=back':'');
  return '<img data-card-finishing="off" alt="" decoding="async" loading="lazy" src="'+src+'">';
}
function face(c,back=false){
  return '<span class="face"><span class="fallback">'+symbol(c.code,c.rarity)+'<b>'+esc(c.name)+'</b><small>'+esc(c.code)+' #'+esc(c.no)+'</small></span>'+image(c,back)+'</span>';
}
function value(c){
  return '<span class="value '+(c.cost>=10000?'jackpot':c.cost>=2000?'big':c.cost>=200?'bonus':'')+'" title="Near mint · '+esc(finishName(c))+' · USD">'+price(c.cost)+'</span>';
}
const describe=c=>esc(c.name+(c.alias?' ('+c.alias+')':'')+' · '+esc(c.code)+' #'+c.no+' · '+(rarities[c.rarity]||'')+' · '+finishName(c));
const sparkle=c=>c.finish?glyph('wand-magic-sparkles','spark'):'';
function quantities(c){
  return current.target===1?'':'<span class="quantityNote"><span class="need">Need '+num(c.need)+'</span><span class="have">Have '+num(c.have)+'</span></span>';
}
function gridHTML(rows){
  return '<div class="tiles">'+rows.map((c,i)=>'<button type="button" class="tile'+(c.finish?' foiled':'')+'" data-index="'+i+'" title="'+describe(c)+'">'+face(c)+
  '<span class="cardTitle">'+esc(c.name)+'</span><span class="meta">'+symbol(c.code,c.rarity) +esc(c.code)+' #'+esc(c.no)+sparkle(c)+value(c)+'</span>'+quantities(c)+'</button>').join('')+'</div>';
}
function listHTML(rows){
  const headers=columns.map(([key,label,,,cls])=>{
    const desc=sort.value===key+'-desc',active=sort.value===key||desc;
    const attr=active?' aria-sort="'+(desc?'descending':'ascending')+'"':'';
    return '<span role="columnheader" class="'+(cls||'')+'"'+attr+'><button data-column="'+key+'">'+label+
      (active?glyph(desc?'arrow-down':'arrow-up'):'')+'</button></span>';
  });
  const body=rows.map((c,i)=>{
    const finish=esc(finishName(c));
    return '<div class="row" role="row" data-index="'+i+'" title="'+describe(c)+'">'+
      '<span role="cell"><button class="identity" aria-label="'+describe(c)+'"><span class="thumb">'+image(c)+'</span>'+
      '<span class="desc"><span class="name">'+esc(c.name)+'</span><span class="secondary">'+
      '<span class="narrowFinish">'+finish+' · '+num(c.have)+' held</span>'+
      '<span class="secondaryName">'+esc(c.alias||sets[c.code][0])+'</span></span></span></button></span>'+
      '<span role="cell" class="code">'+symbol(c.code,c.rarity)+esc(c.code)+' #'+esc(c.no)+sparkle(c)+'</span>'+
      '<span role="cell" class="rarity">'+(rarities[c.rarity]||'—')+'</span>'+
      '<span role="cell" class="finish">'+finish+'</span>'+
      '<span role="cell" class="have">'+num(c.have)+'</span>'+
      '<span role="cell" class="need">'+num(c.need)+'</span>'+
      '<span role="cell" class="each">'+value(c)+'</span></div>';
  });
  return '<div role="table" aria-label="Missing cards"><div class="row top" role="row">'+headers.join('')+'</div>'+body.join('')+'</div>';
}
function setView(){
  $('#grid').setAttribute('aria-pressed',view==='grid');
  $('#list').setAttribute('aria-pressed',view==='list');
}
function showResults(){
  const {missing,total}=current;
  const start=page*perPage;
  const slice=missing.slice(start,start+perPage);
  setView();
  out.innerHTML=slice.length?(view==='grid'?gridHTML(slice):listHTML(slice)):'<div class="empty">'+(total?glyph('circle-check')+'<h2>Collection complete</h2><p>Every matching card meets your copy target.</p>':glyph('magnifying-glass')+'<h2>No matching cards</h2><p>Try a different rarity, finish, treatment or price range.</p>')+'</div>';
  out.scrollTop=0;
  $('#pager').hidden=missing.length<=perPage;
  $('#pager span').textContent=num(start+1)+'–'+num(start+slice.length)+' of '+num(missing.length);
  $('#pager b').textContent=(page+1)+' / '+Math.ceil(missing.length/perPage);
  $('#prev').disabled=!page;$('#next').disabled=start+slice.length>=missing.length;
}
for(const id of ['list','grid'])$('#'+id).onclick=()=>{view=id;remember('view',id);setView();if(current)showResults();};
$('#prev').onclick=()=>{page--;showResults();};$('#next').onclick=()=>{page++;showResults();};
out.addEventListener('pointermove',e=>{
  const tile=e.target.closest('.tile');if(!tile||e.pointerType!=='mouse')return;
  const box=tile.getBoundingClientRect();
  tile.style.setProperty('--x',(0.5-(e.clientY-box.y)/box.height)*5+'deg');
  tile.style.setProperty('--y',((e.clientX-box.x)/box.width-0.5)*6+'deg');
});
root.addEventListener('error',e=>{if(e.target.tagName==='IMG')e.target.remove();},true);


function showCard(back=false){
  const c=lightbox[cursor];
  const flip=$('#flip');
  flip.hidden=!c.dual;
  flip.title=back?'Show front':'Show back';
  flip.setAttribute('aria-label',flip.title);
  flip.onclick=()=>showCard(!back);
  $('#art').className=c.finish?'foiled':'';
  $('#art').innerHTML=face(c,back);
  $('#artLabel').innerHTML='<b>'+esc(c.name)+'</b><small>'+esc(c.code)+' #'+esc(c.no)+' · '+esc(rarities[c.rarity]||'')+' · '+esc(finishName(c))+' · '+price(c.cost)+(current.target>1?' each · Need '+num(c.need):'')+'</small>';
  $('#before').disabled=cursor===0;$('#after').disabled=cursor===lightbox.length-1;
  if(!inspect.open)inspect.showModal();
}
out.onclick=e=>{
  const column=e.target.closest('[data-column]');
  if(column)return sortColumn(column.dataset.column);
  const item=e.target.closest('[data-index]');
  if(!item)return;
  lightbox=current.missing;
  cursor=Number(item.dataset.index)+page*perPage;
  showCard();
};
$('#back').onclick=()=>inspect.close();
$('#before').onclick=()=>{cursor--;showCard();};
$('#after').onclick=()=>{cursor++;showCard();};
inspect.onkeydown=e=>{if(e.key==='ArrowLeft')$('#before').click();if(e.key==='ArrowRight')$('#after').click();};
inspect.onclick=e=>{if(e.target===inspect)inspect.close();};
$('#filterBtn').onclick=()=>{finder.classList.add('filtering');};
function dismiss(){
  if(mobile.matches&&finder.classList.contains('filtering'))finder.classList.remove('filtering');
  else finder.close();
}
// Keep the first visible card in view when the grid changes column count.
let sizeBookmark;
$('#size').onclick=()=>{
  const button=$('#size'),before=out.scrollTop,top=out.getBoundingClientRect().top;
  const canReturn=sizeBookmark?.content===out.firstElementChild && before===sizeBookmark.after;
  const anchor=before>0&&!canReturn&&[...out.querySelectorAll('[data-index]')].find(el=>el.getBoundingClientRect().bottom>top);
  const offset=anchor&&anchor.getBoundingClientRect().top-top;
  const expanded=finder.classList.toggle('maxed');
  button.title=expanded?'Restore':'Maximize';
  button.setAttribute('aria-label',button.title);
  button.setAttribute('aria-pressed',String(expanded));
  button.innerHTML=glyph(expanded?'compress':'expand');
  if(canReturn)out.scrollTop=sizeBookmark.before;
  else if(anchor)out.scrollTop+=anchor.getBoundingClientRect().top-out.getBoundingClientRect().top-offset;
  sizeBookmark={content:out.firstElementChild,before,after:out.scrollTop};
};
$('#exit').onclick=dismiss;
finder.oncancel=e=>{if(finder.classList.contains('filtering')){e.preventDefault();dismiss();}};


// The catalogue owns the write so duplicate merging, folder defaults and Undo
// work the same way as Add cards. The helper only updates its checklist.
let saveCard, feedbackTimer;
const feedback=document.createElement('div');
feedback.id='cardFeedback';
feedback.hidden=true;
feedback.setAttribute('role','status');
function reportSave(message,error=false){
  const panel=inspect.open?inspect:finder;
  panel.append(feedback);
  feedback.textContent=message;
  feedback.classList.toggle('error',error);
  feedback.hidden=false;
  clearTimeout(feedbackTimer);
  feedbackTimer=setTimeout(()=>feedback.hidden=true,error?5500:2400);
}
function updateAfterAdd(card,finish){
  // Use the last Run filters even if the user has since edited the form.
  const {all,sub,proxies,foil,treatment,target}=current;
  const qty=holdings(all,sub,proxies).get(card.sid||card.uid);
  if(!qty)return;
  const index=current.missing.findIndex(c=>c.uid===card.uid&&(!foil.length||c.finish===finish));
  if(index<0)return;
  const item=current.missing[index];
  item.have=countHeld(qty,item,item.finish,foil,treatment);
  item.need=target-item.have;
  if(item.need<=0)current.missing.splice(index,1);
  const top=out.scrollTop;
  if(inspect.open)inspect.close();
  current.missing.sort(compareBy(sort.value));
  page=Math.min(page,Math.max(0,Math.ceil(current.missing.length/perPage)-1));
  summarize();
  showResults();
  out.scrollTop=top;
}
async function addCard(card,finish,status){
  const checklist=current;
  const label=finishName({...card,finish});
  const where=folder==null?'Unsorted':folderName();
  try{
    await saveCard(card.uid,finish,status);
  }catch(err){
    if(finder.open)reportSave(err.message,true);
    return;
  }
  if(!finder.open||checklist!==current)return;
  if(status===0)updateAfterAdd(card,finish);
  reportSave(card.name+' · '+label+' added to '+(status===2?'Wishlist · ':'')+where);
}

const cardMenu=document.createElement('div');
cardMenu.id='helperCardMenu';
cardMenu.className='menu';
cardMenu.popover='auto';
cardMenu.setAttribute('role','menu');
cardMenu.innerHTML='<strong></strong>'+
  '<button role="menuitem" aria-haspopup="menu" data-status="0">'+glyph('plus')+'Add Card'+glyph('chevron-right')+'</button>'+
  '<button role="menuitem" aria-haspopup="menu" data-status="2">'+glyph('star')+'Add to Wishlist'+glyph('chevron-right')+'</button>'+
  '<div role="menu" aria-label="Finish" hidden></div>';
const subMenu=cardMenu.querySelector('[role=menu]');
const mainItems=[...cardMenu.querySelectorAll('[data-status]')];
let menuCard,menuAction,switchTimer;
const clamp=(p,max)=>Math.max(6,Math.min(p,max-6));
function finishMenu(action){
  clearTimeout(switchTimer);
  menuAction=action;
  for(const item of mainItems)item.setAttribute('aria-expanded',String(item===action));
  subMenu.hidden=!action;
  if(!action)return;
  const parent=cardMenu.getBoundingClientRect(),button=action.getBoundingClientRect();
  const w=subMenu.offsetWidth,h=subMenu.offsetHeight;
  const right=parent.right+w<=innerWidth-6,left=parent.left-w>=6;
  const x=right?parent.right-3:left?parent.left-w+3:parent.left;
  const y=right||left?button.top-6:parent.bottom+h<innerHeight-6?parent.bottom-2:parent.top-h+2;
  subMenu.style.left=clamp(x,innerWidth-w)+'px';
  subMenu.style.top=clamp(y,innerHeight-h)+'px';
}
function openCardMenu(event,card,panel){
  if(!card)return;
  event.preventDefault();
  event.stopPropagation();
  if(inv.busy||out.getAttribute('aria-busy')==='true')return;
  hideMenus();
  menuCard=card;
  panel.append(cardMenu);
  cardMenu.querySelector('strong').textContent=card.name;
  cardMenu.setAttribute('aria-label',card.name);
  subMenu.innerHTML=card.available.map(finish=>
    '<button role="menuitem" data-finish="'+finish+'">'+glyph(finish?'wand-magic-sparkles':'clone')+
    esc(finishName({...card,finish}))+'</button>').join('');
  finishMenu(null);
  cardMenu.showPopover();
  const bounds=event.target.getBoundingClientRect();
  const x=event.clientX||bounds.left+18,y=event.clientY||bounds.bottom;
  cardMenu.style.left=clamp(x,innerWidth-cardMenu.offsetWidth)+'px';
  cardMenu.style.top=clamp(y,innerHeight-cardMenu.offsetHeight)+'px';
  mainItems[0].focus({preventScroll:true});
}
for(const action of mainItems){
  // Crossing the other action on the way to a finish must not change
  // an owned addition into a wish list addition (or vice versa).
  action.onpointerenter=e=>{
    if(e.pointerType!=='mouse')return;
    clearTimeout(switchTimer);
    if(!menuAction||action===menuAction)finishMenu(action);
    else switchTimer=setTimeout(()=>finishMenu(action),180);
  };
  action.onpointerleave=()=>clearTimeout(switchTimer);
  action.onclick=()=>{finishMenu(action);subMenu.firstElementChild.focus({preventScroll:true});};
}
subMenu.onclick=event=>{
  const choice=event.target.closest('[data-finish]');
  if(!choice||!menuAction)return;
  cardMenu.hidePopover();
  addCard(menuCard,Number(choice.dataset.finish),Number(menuAction.dataset.status));
};
cardMenu.onkeydown=event=>{
  const action=event.target.closest('[data-status]');
  if(event.key==='ArrowRight'&&action)action.click();
  else if(event.key==='ArrowLeft'&&menuAction){
    menuAction.focus({preventScroll:true});
    finishMenu(null);
  }else if(['ArrowDown','ArrowUp'].includes(event.key)){
    const items=action?mainItems:[...subMenu.children];
    const next=(items.indexOf(event.target)+(event.key==='ArrowDown'?1:-1)+items.length)%items.length;
    if(action)finishMenu(null);
    items[next].focus({preventScroll:true});
  }else return;
  event.preventDefault();
};
out.oncontextmenu=event=>{
  const item=event.target.closest('[data-index]');
  if(item)openCardMenu(event,current.missing[page*perPage+Number(item.dataset.index)],finder);
};
$('#art').oncontextmenu=event=>openCardMenu(event,lightbox[cursor],inspect);
out.addEventListener('scroll',()=>{if(cardMenu.matches(':popover-open'))cardMenu.hidePopover();});

finder.onclose=()=>{
  pending?.abort();
  if(shopping.open)shopping.close();
  feedback.hidden=true;
  hideMenus();
  host.removeAttribute('open');
  out.replaceChildren();
  $('#setList').replaceChildren();
  current=null;
  sizeBookmark=null;
  lightbox=[];
};
mobile.onchange=()=>finder.classList.remove('filtering');

async function open(binder,save){
  if(finder.open)return;
  folder=binder;
  saveCard=save;
  $('#place').textContent=$('#place').title=folderName();
  codes=[];
  reset();
  setView();
  empty('Loading sets…','');
  $('#setList').textContent='';
  host.setAttribute('open','');
  finder.showModal();
  $('#title').focus({preventScroll:true});
  busy(true);
  try{
    const library=await request(host.dataset.sets);
    for(const [code,name,path] of library.sets){
      sets[code]=[name||code,path];
      codes.push(code);
    }
    Object.assign(fields.foil,library.foils);
    Object.keys(fields).forEach(drawOptions);
    const represented=new Set();
    for(const lot of inv.lots.values()){
      if(!inScope(lot,false,true,false))continue;
      const code=inv.byID.get(lot.uid)?.code;
      if(code&&sets[code])represented.add(code);
    }
    codes.sort((a,b)=>Number(represented.has(b))-Number(represented.has(a)));
    // A single-set binder has an unambiguous starting checklist.
    if(represented.size===1)chosen.add([...represented][0]);
    drawSets();
    busy(false);
    if(chosen.size)return run();
    empty('Select sets to compare','Choose one or more sets and press Run to find missing cards.');
    if(mobile.matches)finder.classList.add('filtering');
  }catch(error){requestError(error);}
}
window.CollectionHelper={open};

let printSort=sortPref('printSort');
const paperSize=$('#paperSize');
paperSize.value=recall('paper','letter')==='a4'?'a4':'letter';
paperSize.onchange=()=>{remember('paper',paperSize.value);printTitle();};
const orderTitle=()=>orders.find(([id])=>id===printSort)[1];
$('#printOptions').innerHTML=orders.map(([k,name])=>'<label>'+esc(name)+'<input type="radio" name="printSort" value="'+k+'" '+(k===printSort?'checked':'')+'>'+glyph('check')+'</label>').join('');
function printTitle(){
  $('#printOrder').title='Print options · '+paperSize.selectedOptions[0].text+' · '+orderTitle();
  $('#printOrder').classList.toggle('custom',printSort!=='set');
  $('#print').title='Print to PDF · '+orderTitle();
  $('#looking').title='PDF without prices or Have quantities · '+orderTitle();
}
printTitle();
$('#printMenu').addEventListener('toggle',()=>{
  const menu=$('#printMenu');
  if(menu.matches(':popover-open'))placeMenu($('#printOrder'),menu);
});
$('#printOptions').onchange=e=>{
  printSort=e.target.value;remember('printSort',printSort);printTitle();$('#printMenu').hidePopover();$('#printOrder').focus();
};
function download(blob,name){
  const url=URL.createObjectURL(blob);
  const link=document.createElement('a');
  link.href=url;
  link.download=name;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(()=>URL.revokeObjectURL(url),60000);
}

const shopping=$('#shopping'),shopText=$('#shopText');
const stores={
  cardkingdom:{
    name:'Card Kingdom',url:'https://www.cardkingdom.com/builder',action:'Open Deck Builder',
    info:'Paste this list into Deck Builder. Copies with the same name are combined. Choose editions and finishes on Card Kingdom.'
  },
  manapool:{
    name:'Mana Pool',url:'https://manapool.com/add-deck',action:'Open Mass Entry',
    info:'Paste this list into Mass Entry. Check the matching printings before buying. Mana Pool may substitute another finish if foil (*F*) or etched (*E*) is unavailable.'
  }
};
let store=recall('store','cardkingdom')==='manapool'?'manapool':'cardkingdom';
let deckLines;
function renderStore(){
  const {name,url,action,info}=stores[store];
  const lines=deckLines(current.missing.map(c=>({
    quantity:c.need,name:c.name,frontOnly:c.frontOnly??c.dual,code:c.code,number:c.no,finish:c.finish
  })),store);
  for(const button of $$('#stores button'))button.setAttribute('aria-pressed',String(button.dataset.store===store));
  $('#shopInfo').textContent=info;
  $('#shopCount').textContent=num(current.needed)+(current.needed===1?' card':' cards')+' · '+num(lines.length)+(lines.length===1?' line':' lines');
  $('#shopLink').href=url;
  $('#shopLink span').textContent=action;
  shopText.value=lines.join('\n');
  shopText.setAttribute('aria-label',name+' list');
  shopText.scrollTop=shopText.scrollLeft=0;
  $('#copyStatus').textContent='';
}
$('#export').onclick=async()=>{
  hideMenus();
  const result=current;
  if(!result?.missing.length)return;
  try{
    ({deckLines}=await import('./catalogue_export.js?v=helper-shopping-1'));
    if(!finder.open||current!==result||!result.missing.length||shopping.open)return;
    renderStore();
    shopping.showModal();
    $('#stores [aria-pressed=true]').focus();
  }catch{reportSave('Could not open the export. Please try again.',true);}
};
for(const button of $$('#stores button'))button.onclick=()=>{
  store=button.dataset.store;
  remember('store',store);
  renderStore();
};
$('#shopClose').onclick=()=>shopping.close();
shopping.onclose=()=>{shopText.value='';};
$('#shopFile').onclick=()=>{
  download(new Blob([shopText.value],{type:'text/plain;charset=utf-8'}),'Deckadence - '+stores[store].name+'.txt');
};
$('#shopCopy').onclick=async()=>{
  const text=shopText.value;
  let copied=false;
  try{
    await navigator.clipboard.writeText(text);
    copied=true;
  }catch{
    // On HTTP connections the Clipboard API may be unavailable.
    if(!shopping.open||text!==shopText.value)return;
    shopText.focus();
    shopText.select();
    try{copied=document.execCommand('copy');}catch{}
  }
  if(shopping.open&&text===shopText.value)$('#copyStatus').textContent=copied?'Copied':'Text selected. Use Copy or save the file.';
};

function checklistData(looking){
  const {missing,codes,rarity,foil,min,max,scope,estimate}=current;
  // Sort a snapshot of every page. Only send the fields used by this sheet.
  const data={
    sheet:looking?'looking':'checklist',paper:paperSize.value,
    sets:codes.map(k=>k+' · '+sets[k][0]).join(' / '),
    rows:[...missing].sort(compareBy(printSort)).map(c=>{
      const row=[c.code+' #'+c.no,c.name,c.alias||'',rarities[c.rarity]||'—',finishName(c)];
      return looking?row.concat(num(c.need)):row.concat(num(c.have),num(c.need),price(c.cost));
    })
  };
  if(looking){
    data.sets+='  ·  '+num(current.needed)+(current.needed===1?' card needed':' cards needed');
    return data;
  }
  const filters=[scope,current.target+' '+(current.target===1?'copy':'copies')+' per card',
    rarity.length?rarity.map(k=>rarities[k]).join(', '):'Any rarity',
    foil.length?foil.map(i=>fields.foil[i]).join(', '):'Any finish'];
  if(current.treatment.length)filters.push(current.treatment.map(k=>fields.treatment[k]).join(', '));
  if(current.daggers)filters.push('Includes † variants');
  if(min!=null)filters.push('Min '+price(min));
  if(max!=null)filters.push('Max '+price(max));
  data.filters=filters.join(' · ');
  data.summary=num(current.needed)+' missing · Estimated cost '+estimate+' · NM, USD · '+orderTitle();
  return data;
}
async function printList(looking){
  hideMenus();
  if(generatingPDF||!finder.open||!current?.missing.length)return;
  const documentData=checklistData(looking);
  const button=$(looking?'#looking':'#print');
  const original=button.innerHTML;
  generatingPDF=true;
  updateOutputs();
  button.setAttribute('aria-busy','true');
  button.innerHTML=glyph('spinner','fa-spin')+'<span>Creating PDF…</span>';
  try{
    const response=await fetch(host.dataset.pdf,{
      method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(documentData)
    });
    if(!response.ok||!response.headers.get('Content-Type')?.includes('application/pdf')){
      const result=await response.json().catch(()=>null);
      throw Error(result?.message||'Could not generate the checklist PDF. Please try again.');
    }
    download(await response.blob(),looking?'Deckadence I am Looking For.pdf':'Deckadence Collection Helper.pdf');
  }catch(error){
    if(finder.open)reportSave(error.message,true);
  }finally{
    generatingPDF=false;
    button.removeAttribute('aria-busy');
    button.innerHTML=original;
    updateOutputs();
  }
}
$('#print').onclick=()=>printList(false);
$('#looking').onclick=()=>printList(true);
})();
