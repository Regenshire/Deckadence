/* Commander additions and optional one-for-one swaps in Deck Analysis. */
window.DeckUpgrades=(()=>{
"use strict";
const symbols=new URL('../img/symbols/',document.currentScript.src).href;
function init({root,config,imageUrl,refreshAnalysis}){
  const {escapeText:e,icon:i,mana,brackets}=window.CommanderCards;
  const $=id=>root.getElementById('up-'+id), dlg=root.getElementById('up');
  const target=$('target'), count=$('count'), mode=$('mode'), box=$('box');
  const types={Auto:'wand-magic-sparkles','Mana Base':'mountain-sun','Game Plan':'chess-knight',Interaction:'shield-halved',Speed:'bolt'};
  const caps=[0,0,0,3,6,Infinity,Infinity], fast=[0,0,0,0,3,Infinity,Infinity];
  const rows=$('rows');
  let page=0, include=false, pairs=[], seen=new Set(), focus=0, timer;
  let current, url, info={}, busy=false, printing=false, undo=null, query, ticket=0;
  const deck=()=>current;
  const card=uid=>info.cards[uid];
  const inventory=uid=>card(uid).stock;
  const name=uid=>card(uid).card_name;
  const grade=()=>Number(target.value);
  const limit=()=>caps[grade()];
  const requested=()=>Math.max(1,Math.min(99,Math.floor(+count.value||9)));
  const short=()=>grade()===6?'cEDH':'Bracket '+grade();
  const isGC=n=>Boolean(card(n).category);
  const chosen=()=>pairs.filter(p=>seen.has(p.idx));
  const sum=(list,test)=>list.reduce((n,c)=>n+(test(c)?c.quantity:0),0);
  const cuts=()=>$('cuts').checked, only=()=>$('only').checked;
  const removalNames={C:'Creature',A:'Artifact',E:'Enchantment'};
  const specific={'Mixed Removal':'*','Creature Removal':'C','Artifact Removal':'A','Enchantment Removal':'E'};
  Object.assign(types,{'Mixed Removal':'burst','Creature Removal':'dragon','Artifact Removal':'gem','Enchantment Removal':'sun'});
  const isRemoval=()=>!!specific[mode.value];
  async function request(data,signal){
    const res=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify(data),signal});
    if(!res.headers.get('content-type')?.includes('application/json')){
      throw new Error('Could not reach Deck Upgrade Suggestions. Refresh Deckadence and try again.');
    }
    const result=await res.json();
    if(!res.ok)throw new Error(result.error||'Unable to load suggestions.');
    return result;
  }
  function badge(p){
    if(isRemoval())return '<span class="up-hits">'+[...p.targets].map(k=>'<small>'+removalNames[k]+'</small>').join('')+'</span>';
    const label=p.type;
    return '<span class="up-role" data-cat="'+label+'">'+i(types[label])+' '+label+'</span>';
  }
  function supply(name){
    const s=inventory(name);
    if(!s.count)return '<span class="up-stock absent">'+i('minus')+' Unavailable</span>';
    return '<span class="up-stock" title="'+e(s.path)+'"><b class="'+(s.status==='Proxy'?'borrow':'')+'">'+i(s.status==='Proxy'?'clone':'circle-check')+s.count+' '+s.status.toLowerCase()+'</b><small>'+e(s.folder)+'</small></span>';
  }
  function listItem(p,k){
    const left=cuts()?mini(p.out)+'<span class="up-direction">'+i('arrow-right')+'</span>'+mini(p.add):mini(p.add)+badge(p)+supply(p.add);
    return '<div class="up-row"><input type="checkbox" aria-label="Include '+e(name(p.add))+'" data-check="'+k+'" checked><button class="plain up-pair" data-pair="'+k+'">'+left+'</button></div>';
  }
  function mini(name){
    const c=card(name);
    const cost=(c.mana_cost||'').replace(/\{([^}]+)\}/g,(_,s)=>/^[WUBRGC]$/.test(s)?'<img class="up-pip" src="'+symbols+s+'.svg'+'" alt="'+s+'">':'<span class="up-pip">'+e(s)+'</span>');
    const kind=c.type_line.split(' — ')[0].replace('Legendary ','');
    return '<span class="up-card"><span class="up-crop'+(c.type_line.includes('Saga')?' saga':'')+'"><img src="'+c.image+'" alt=""></span><span class="up-cname"><b title="'+e(c.card_name)+'">'+e(c.card_name)+'</b><small>'+(cost?'<span class="up-mana">'+cost+'</span>':'')+e(kind)+(c.category?'<em title="Game Changer">'+i('bolt')+' GC</em>':'')+'</small></span></span>';
  }
  async function refresh(reset=true){
    $('main').scrollTop=0;$('print-result').hidden=true;
    if(reset)page=0;
    const b=grade();
    $('grade').textContent=b===6?'C':b;
    $('grade-title').textContent=b===6?'cEDH':brackets[b];
    $('grade').className='up-b'+b;
    $('symbol').innerHTML=i(types[mode.value]);
    $('yes').disabled=limit()===0;
    $('yes').title=limit()?'Allow new Game Changers':short()+' allows no Game Changers';
    $('no').setAttribute('aria-pressed',String(!include||!limit()));
    $('yes').setAttribute('aria-pressed',String(include&&limit()>0));
    dlg.querySelectorAll('[data-diff]').forEach(x=>x.disabled=+x.dataset.diff>0?requested()>=99:requested()<=1);
    const seq=++ticket;
    query?.abort();
    query=new AbortController();
    pairs=[];seen.clear();info={};focus=0;
    rows.innerHTML='<div class="up-loading" role="status">'+i('spinner fa-spin')+' Finding cards for your deck…</div>';
    $('inspect').replaceChildren();$('truncated').hidden=true;
    $('amount').textContent='';$('selected').textContent='';$('index').textContent='';
    $('limits').textContent=short();$('metric').textContent='';
    for(const id of ['prev','next','apply','copy','all','limits','print'])$(id).disabled=true;
    $('all').checked=false;$('all').indeterminate=false;
    dlg.classList.toggle('only-adds',!cuts());
    dlg.classList.toggle('show-targets',isRemoval());
    $('list-label').textContent=cuts()?'Suggested swaps':'Suggested cards';
    $('detail-title').textContent=cuts()?'Swap details':'Card details';
    $('cols').innerHTML=cuts()?'<span>'+i('circle-minus')+' Remove</span><span></span><span>'+i('circle-plus')+' Add</span>':'<span>Card</span><span>'+(isRemoval()?'Can remove':'Role')+'</span><span>Available</span>';
    try{
      const response=await request({entries:config.getCards?.(),sideboard:config.getSideboard?.(),
        format:config.getFormat?.(),only:only(),cuts:cuts(),mode:mode.value,count:requested(),
        level:b,allow:include&&limit()>0,page},query.signal);
      if(seq!==ticket)return;
      info=response;
    }catch(error){
      if(seq!==ticket)return;
      rows.innerHTML='<p class="up-empty" role="alert">'+e(error.message)+'</p>';return;
    }
    for(const c of Object.values(info.cards))c.image=imageUrl(c.printing);
    pairs=info.pairs;
    seen=new Set(pairs.map(p=>p.idx));
    $('limits').disabled=false;
    $('amount').textContent=pairs.length;
    $('all').disabled=!pairs.length;
    const notice=$('truncated'), messages=info.notes.slice();
    if(pairs.length<requested())messages.push(pairs.length+' of '+requested()+' suggestions available'+(only()?' from Upgrades.':' for these settings.'));
    notice.hidden=!messages.length;notice.textContent=messages.join(' ');
    rows.innerHTML=pairs.map(listItem).join('')||'<p class="up-empty">No matching cards. Try a different upgrade type'+(only()?' or turn off the Upgrades filter.':'.')+'</p>';
    rows.scrollTop=0; highlight(0); totals();
  }
  function single(p){
    const c=card(p.add),s=inventory(p.add),[lead,why]=[p.title,p.why];
    const label=s.count?s.count+' available · '+s.path:'Outside your available Upgrades';
    return '<div class="up-single" style="--artwork:url(&quot;'+c.image+'&quot;)"><div class="up-full"><button class="plain" data-zoom="'+e(p.add)+'" title="Enlarge '+e(c.card_name)+'"><img src="'+c.image+'" alt="'+e(c.card_name)+'">'+i('magnifying-glass-plus')+'</button></div></div>'+
      '<div class="up-reason"><div class="reason-top">'+badge(p)+'<span>'+e(c.code)+' #'+e(c.num)+'</span></div><h4>'+e(lead)+'</h4><p>'+e(why)+'</p>'+
      '<div class="up-binder">'+i(s.count?'book':'circle-info')+e(label)+'</div></div>';
  }
  function cardView(n,sign){
    const c=card(n),isAdd=sign==='Add';
    return '<div class="up-full '+(isAdd?'up-add':'up-out')+'"><div><span>'+i(isAdd?'circle-plus':'circle-minus')+sign+'</span><small>'+e(c.code)+' #'+e(c.num)+'</small></div><button class="plain" data-zoom="'+e(n)+'" title="Enlarge '+e(c.card_name)+'"><img src="'+c.image+'" alt="'+e(c.card_name)+'">'+i('magnifying-glass-plus')+'</button></div>';
  }
  function highlight(k,scroll=false){
    focus=k;const p=pairs[k];
    [...rows.querySelectorAll('.up-row')].forEach((row,j)=>{
      row.classList.toggle('up-current',j===k);
      row.querySelector('button').setAttribute('aria-current',String(j===k));
      if(scroll&&j===k)row.scrollIntoView({block:'nearest'});
    });
    $('prev').disabled=k===0;$('next').disabled=k>=pairs.length-1;
    $('index').textContent=p?(k+1)+' of '+pairs.length:'';
    $('inspect').scrollTop=0;
    if(!p){$('inspect').innerHTML='';return}
    if(!cuts()){$('inspect').innerHTML=single(p);return}
    $('inspect').innerHTML='<div class="up-art">'+cardView(p.out,'Remove')+'<div class="up-arrow">'+i('arrow-right')+'</div>'+cardView(p.add,'Add')+'</div>'+
    '<div class="up-reason"><div class="up-tag">'+i(types[p.type])+' '+p.type+'</div>'+(isRemoval()?badge(p):'')+'<h4>'+e(p.title)+'</h4><p>'+e(p.why)+'</p><p class="up-loss"><strong>Trade-off</strong> '+e(p.cost)+'</p></div>';
  }
  function proposed(){
    if(!cuts())return deck().cards;
    const replace=new Map(chosen().map(p=>[p.out,p.add]));
    return deck().cards.flatMap(c=>{
      const add=replace.get(c.printing);
      if(!add||!c.quantity)return [c];
      replace.delete(c.printing);
      return [...(c.quantity>1?[{...c,quantity:c.quantity-1}]:[]),{...card(add),quantity:1}];
    });
  }
  function avg(cards){
    const spells=cards.filter(c=>c.type_line&&!c.type_line.includes('Land'));
    return (spells.reduce((n,c)=>n+c.quantity*c.mana_value,0)/Math.max(1,sum(spells,()=>true))).toFixed(2);
  }
  function check(){
    const cards=proposed();
    const gc=info.gc+(cuts()?chosen().filter(p=>isGC(p.add)).length:0);
    const f=info.fast+(cuts()?chosen().filter(p=>card(p.add).category==='fastmana').length:0);
    return {cards,gc,f,ok:gc<=(info.cap??Infinity)&&f<=(info.fastCap??Infinity)};
  }
  function totals(){
    $('print-result').hidden=true;
    const n=seen.size, {cards,gc,ok}=check();
    $('selected').textContent=n+' selected';
    $('all').checked=n>0&&n===pairs.length;$('all').indeterminate=n>0&&n<pairs.length;
    $('limits').classList.toggle('up-warning',!ok);
    $('limits').innerHTML=i(ok?'circle-check':'triangle-exclamation')+'<strong>'+short()+(ok?'':' over limit')+'</strong><span>'+gc+(isFinite(limit())?' / '+limit():'')+' Game Changers</span>'+i('chevron-up');
    const nr=chosen().filter(p=>isGC(p.add)).length;
    $('metric').innerHTML=!cuts()?'<b>'+sum(deck().cards,()=>true)+'</b> main deck · <b>'+info.sideCount+'</b> sideboard'+(nr?' · '+nr+' new Game Changer'+(nr===1?'':'s'):''):'Avg. mana value <b>'+avg(deck().cards)+'</b> '+i('arrow-right')+' <strong>'+avg(cards)+'</strong>';
    $('print').disabled=printing||busy||!n;$('copy').disabled=!n;$('apply').disabled=busy||(!undo&&(!n||(cuts()&&!ok)));
    $('copy').setAttribute('aria-label',cuts()?'Copy swaps':'Copy list');$('copy').title=cuts()?'Copy swaps':'Copy list';$('copy').innerHTML=i('copy')+(cuts()?' Copy swaps':' Copy list');
    $('apply').innerHTML=undo?i('rotate-left')+' Undo':!cuts()?'Add to Sideboard '+i('arrow-right'):'Apply '+n+' swap'+(n===1?'':'s')+' '+i('arrow-right');
  }
  const selection=()=>({token:info.token,selected:chosen().map(p=>p.idx)});
  const labelPrint=()=>i('print')+' Print Selected';
  async function printSelected(){
    if(printing||!seen.size)return;
    const btn=$('print'), status=$('print-result');
    clearTimeout(timer);$('toast').textContent='';status.hidden=true;
    const cards=chosen().map(p=>card(p.add).printing);
    const oldTicket=ticket;
    printing=true;btn.disabled=true;btn.innerHTML=i('spinner fa-spin')+' Creating run…';
    const pending=window.open('about:blank','_blank');
    if(pending){pending.opener=null;pending.document.title='Deckadence · Print Selected';pending.document.body.style.cssText='font:16px Segoe UI, sans-serif;background:#141921;color:#e8edfa;display:grid;min-height:94vh;place-items:center';pending.document.body.textContent='Creating an editable print run for '+cards.length+' card'+(cards.length===1?'':'s')+'…'}
    let success=false;
    try{
      const info=await request({action:'print',...selection()});
      const link=info.url?'<a href="'+e(info.url)+'" target="_blank" rel="noopener">Open print run '+i('arrow-up-right-from-square')+'</a>':'';
      success=true;
      status.innerHTML=e(info.name)+' · '+cards.length+' selected. '+link;
      if(pending&&!pending.closed)pending.location.replace(info.url);
    }catch(error){status.textContent=error.message}
    finally{
      if(!success&&pending&&!pending.closed)pending.close();
      printing=false;btn.disabled=busy||!seen.size;btn.innerHTML=labelPrint();
      if(oldTicket!==ticket)status.textContent='';
      status.insertAdjacentHTML('beforeend','<button class="plain tiny" aria-label="Dismiss">'+i('xmark')+'</button>');
      status.querySelector('button').onclick=()=>status.hidden=true;status.hidden=oldTicket!==ticket;
    }
  }
  function zoom(name){
    box.className='up-zoom';
    box.innerHTML='<button class="plain" aria-label="Close card" data-dismiss><img src="'+card(name).image+'" alt="'+e(card(name).card_name)+'"></button>';
    box.showModal();
  }
  function rules(){
    const {cards,gc,f}=check();
    const line=(label,n,max)=>'<div class="up-line">'+label+'<b class="'+(n>max?'hot':'')+'">'+n+(isFinite(max)?' / '+max:' · No cap')+'</b></div>';
    box.className='up-rules';
    box.innerHTML='<h3>'+short()+(grade()===6?'':' · '+e(brackets[grade()]))+'<button data-dismiss class="plain tiny" aria-label="Close">'+i('xmark')+'</button></h3>'+
     line('Game Changers',gc,limit())+line('Permanent fast mana',f,fast[grade()])+
     '<div class="up-line">Deck size <b>'+sum(cards,()=>true)+' cards</b></div><p>'+(!limit()?'This bracket excludes all Game Changers.':'Choosing No prevents new Game Changers. Existing ones count toward the limit.')+'</p><p>Sideboard cards do not count toward deck limits. Review play speed and combo intent in Bracket Lab.</p>';
    box.showModal();
  }
  function toast(msg){
    clearTimeout(timer);$('toast').textContent=msg;
    timer=setTimeout(()=>$('toast').textContent='',2200);
  }
  async function apply(){
    if(busy||(!undo&&!seen.size))return;
    const reversing=!!undo;
    busy=true;
    $('form').inert=true;$('list-label').closest('section').inert=true;
    $('close').disabled=true;$('apply').disabled=true;$('print').disabled=true;
    $('apply').innerHTML=i('spinner fa-spin')+(reversing?' Undoing…':' Saving…');
    try{
      const data=reversing?{action:'undo',token:undo}:{action:'apply',...selection()};
      const result=await request({...data,builder:!!config.getCards});
      undo=result.undo||null;
      if(!cuts())info.sideCount+=(reversing?-1:1)*seen.size;
      const n=seen.size;
      $('truncated').hidden=false;
      $('truncated').textContent=reversing?'Changes undone.':n+(cuts()?' swap'+(n===1?'':'s')+' applied.':' added to your sideboard.')+' Close suggestions to return to Deck Analysis.';
      if(result.builder||!config.getCards)await config.onUpgrade?.(result.builder);
    }catch(error){
      $('truncated').hidden=false;$('truncated').textContent=error.message;
    }finally{
      busy=false;$('close').disabled=false;
      $('form').inert=!!undo;$('list-label').closest('section').inert=!!undo;
      totals();
    }
  }
  function open(deckData,endpoint,art){
    current=deckData;url=endpoint;include=false;undo=null;
    $('form').inert=false;$('list-label').closest('section').inert=false;
    target.value='3';count.value=9;mode.value='Auto';
    $('cuts').checked=false;$('only').checked=true;
    $('name').textContent=deck().name||'Untitled deck';
    $('colors').innerHTML=mana(deck().identity);
    $('commander').textContent=current.commander||'Commander';
    dlg.style.setProperty('--art',art?'url("'+art+'")':'none');
    $('print-result').hidden=true;$('toast').textContent='';refresh();
    dlg.showModal();dlg.querySelector('.up-title-block').focus({preventScroll:true});
  }
    target.innerHTML=brackets.slice(1).concat('cEDH').map((b,j)=>'<option value="'+(j+1)+'">'+(j===5?'cEDH':(j+1)+' · '+e(b))+'</option>').join('');
    target.value='3';
    mode.innerHTML=Object.keys(types).map(t=>'<option>'+t+'</option>').join('');
    $('only').onchange=$('cuts').onchange=mode.onchange=target.onchange=()=>refresh();
    count.oninput=()=>{if(count.checkValidity())refresh()};
    count.onchange=()=>{if(!count.checkValidity()){count.value=requested();refresh()}};
    dlg.querySelectorAll('[data-diff]').forEach(b=>b.onclick=()=>{count.value=Math.max(1,Math.min(99,requested()+Number(b.dataset.diff)));refresh()});
    $('yes').onclick=()=>{if(!include){include=true;refresh()}};
    $('no').onclick=()=>{include=false;refresh()};
    $('form').onsubmit=ev=>{ev.preventDefault();page++;refresh(false)};
    $('all').onchange=()=>{
      seen.clear();
      rows.querySelectorAll('input').forEach((input,k)=>{input.checked=$('all').checked;if(input.checked)seen.add(pairs[k].idx)});
      totals();
    };
    rows.onchange=ev=>{
      const cb=ev.target,p=pairs[+cb.dataset.check];if(!p)return;
      if(cb.checked)seen.add(p.idx);else seen.delete(p.idx);
      totals();
    };
    rows.onclick=ev=>{
      const row=ev.target.closest('[data-pair]');if(!row)return;
      highlight(+row.dataset.pair);
      if(matchMedia('(max-width:820px)').matches)dlg.querySelector('.up-detail').scrollIntoView({block:'start',behavior:'smooth'});
    };
    $('inspect').onclick=ev=>{const b=ev.target.closest('[data-zoom]');if(b)zoom(b.dataset.zoom)};
    $('prev').onclick=()=>highlight(focus-1,!matchMedia('(max-width:820px)').matches);
    $('next').onclick=()=>highlight(focus+1,!matchMedia('(max-width:820px)').matches);
    dlg.onkeydown=ev=>{
      if(undo||busy||box.open||ev.target.closest('input,select')||!pairs.length)return;
      if(ev.key==='ArrowDown'||ev.key==='ArrowUp'){
        ev.preventDefault();const k=Math.min(pairs.length-1,Math.max(0,focus+(ev.key==='ArrowUp'?-1:1)));highlight(k,true);
        rows.querySelector('[data-pair="'+k+'"]').focus({preventScroll:true});
      }
    };
    $('limits').onclick=rules;
    $('copy').onclick=async()=>{
      const text=chosen().map(s=>{
        const c=card(s.add);
        return cuts()?name(s.out)+' → '+name(s.add):
          '1 '+c.card_name.split(' // ')[0]+' ('+c.code+') '+c.num+(c.finish===2?' *E*':c.finish?' *F*':'');
      }).join('\n');
      try{await navigator.clipboard.writeText(text);toast(cuts()?'Swaps copied':'List copied')}catch{
        box.className='up-rules';box.innerHTML='<h3>Copy '+(cuts()?'swaps':'list')+'<button class="plain tiny" data-dismiss aria-label="Close">'+i('xmark')+'</button></h3><textarea readonly rows="10">'+e(text)+'</textarea>';box.showModal();box.querySelector('textarea').select();
      }
    };
    $('apply').onclick=apply;$('print').onclick=printSelected;
    $('wide').onclick=()=>{
      const full=dlg.classList.toggle('up-max');
      $('wide').innerHTML=i(full?'compress':'expand');$('wide').setAttribute('aria-label',full?'Restore':'Maximize');
    };
    $('close').onclick=()=>dlg.close();
    box.onclick=ev=>{if(ev.target===box||ev.target.closest('[data-dismiss]'))box.close()};
    dlg.oncancel=ev=>{if(busy)ev.preventDefault()};
    dlg.onclose=()=>{
      ++ticket;query?.abort();
      if(undo)refreshAnalysis();
      else root.getElementById('open-upgrades')?.focus({preventScroll:true});
    };
    return {open,close(){if(box.open)box.close();if(dlg.open)dlg.close()}};
}
return {init};
})();
