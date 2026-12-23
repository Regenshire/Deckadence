/* Commander-only views for the shared Deck Analysis modal. */
(() => {
"use strict";
const workerUrl=new URL('deck_opening_worker.js?v=1',document.currentScript.src);
const {escapeText:esc,icon,mana,colors,join}=window.CommanderCards;

function createOpeningAnalysis({deck,library,leaders,panel,dialog,heading,plural,art,rulesText,show,overview,isVisible,practice}){
  const sim={page:'mana',settings:{lo:2,hi:4,early:false,ramp:false,required:[]},trial:[],flip:false,
    filter:'redraw',index:0,turn:3,leaderIndex:0,manaNeeded:null};
  const identity=deck.identity||'';
  const leader=()=>leaders[sim.leaderIndex];
  const shortName=()=>esc(leader()?.name.split('//')[0].split(',')[0].trim());
  const unavailable=library.length<7?'Add cards to reach a seven-card opening hand.':
    library.some(c=>c.raw.unknown)?'Identify the remaining library cards to test opening hands.':'';
  const $=selector=>panel.getRootNode().querySelector(selector);
  let worker;
  function dispose(){
    worker?.terminate();
    worker=null;
  }
  function render(){
    if(isVisible())panel.innerHTML=view();
  }
  function run(same=false){
    if(sim.busy||unavailable)return;
    const started=performance.now();
    sim.busy=true;
    sim.error=false;
    sim.flip=false;
    sim.trial=[];
    if(!same||sim.seed==null)sim.seed=Math.floor(Math.random()*2**32);
    render();
    function failed(){
      dispose();
      sim.busy=false;
      sim.error=true;
      render();
    }
    try{
      worker??=new Worker(workerUrl);
      const active=worker;
      active.onmessage=({data})=>{
        if(active!==worker)return;
        sim.trial=data.trials;
        sim.manaNeeded=data.manaNeeded;
        sim.calc=data.elapsed;
        sim.duration=performance.now()-started;
        sim.busy=false;
        sim.index=0;
        ensureSample();
        render();
        sim.duration=performance.now()-started;
        const time=panel.querySelector('#sim-time');
        if(time)time.textContent=measured(sim.duration);
      };
      active.onerror=active.onmessageerror=()=>{if(worker===active)failed()};
      const strip=({land,types,sub,manaCost,mv,name,roles,raw})=>({
        land,types,sub,manaCost,mv,name,roles,raw:{text:raw.text,toughness:raw.toughness,
          type_line:raw.type_line,layout:raw.layout,faces_json:raw.faces_json,unknown:raw.unknown}
      });
      active.postMessage({cards:library.map(strip),leaders:leaders.map(strip),leaderIndex:sim.leaderIndex,
        identity,settings:sim.settings,seed:sim.seed});
    }catch(error){
      console.error('Opening simulation',error);
      failed();
    }
  }
  const simPct=(n,total)=>total?(100*n/total).toFixed(1)+'%':'—';
  const hit=(items,fn)=>items.filter(fn).length;
  const measured=t=>Math.max(1,Math.round(t))+' ms';
  const groupNames={first:'Play this hand',redraw:'Draw a new hand',free:'Play the new hand',again:'Mulligan again'};
  const tone={first:'mint',redraw:'sky',free:'mint',again:'amber'};
  const landRange=({lo,hi}=sim.settings)=>lo===hi?plural(lo,'land'):lo+'–'+hi+' lands';
  function keepLabel(settings=sim.settings){
    const {lo,hi,early,ramp,required}=settings;
    return [landRange(settings),early?'board play at 2 mana or less':'',ramp?'ramp':'',required.join('')].filter(Boolean).join(' + ');
  }
  function simNav(){
    const items=[['mana','Mana overview'],['starts','Opening consistency'],['timing','Mana by turn']];
    return `<div class="sim-toolbar"><div class="scorers" role="group" aria-label="Mana views">
      ${join(items,([key,text])=>`<button data-sim="page" data-key="${key}" aria-pressed="${sim.page===key}">${text}</button>`)}
    </div>${sim.page==='mana'||unavailable?'':`<div class="sim-tools">
       ${sim.trial.length?`<button class="plain sim-runtime" data-sim="method" title="How this works" aria-label="Simulation time and method">${icon("stopwatch")} <b id="sim-time">${measured(sim.duration)}</b></button>`:""}
       <button class="plain text" data-sim="settings" title="Choose what you want in an opening hand">${icon('sliders')} Looking for ${keepLabel()}</button>
       <button class="primary" data-sim="run" ${sim.busy?'disabled':''}>${icon(sim.busy?'spinner fa-spin':'rotate')} ${sim.busy?'Running…':'Run 500 starts'}</button>
    </div>`}</div>`;
  }
  function view(){
    if(sim.page==='mana')return simNav()+overview();
    if(unavailable)return simNav()+'<section class="metric"><p class="da-note">'+unavailable+'</p><button class="plain text" data-section="data">Deck data</button></section>';
    if(!sim.trial.length)return simNav()+`<div class="metric sim-loading" role="status">${sim.error?'Could not run this sample. Select Run 500 starts to retry.':icon('spinner fa-spin')+' Testing 500 starts…'}</div>`;
    const kept=sim.trial.filter(x=>x.result);
    const timing=sim.page==='timing';
    if(timing&&!kept.length)return simNav()+`<section class="metric sim-none">
      <h2>All 500 games needed a second mulligan</h2>
      <button data-sim="settings">Change opening hand requirements</button>
    </section>`;
    return simNav()+`<div class="simul">${timing?turnSelector(kept):''}
       <div class="sim-pair">${timing?manaChart(kept)+sourcesPanel(kept):outcomePanel(kept)+landChart()}</div>
       ${timing?otherPlays(kept):''}${handSamples()}
       <div class="sim-foot">
        <span role="status">${sim.page==='timing'?'T1 and T2 count plays that add to your board. Land drops and interaction are excluded.':kept.length+' of '+sim.trial.length+' games started after at most one mulligan.'}</span>
        <button data-sim="method" class="plain text">${icon('circle-info')} How this works</button>
       </div>
    </div>`;
  }
  function outcomePanel(kept){
    const n=sim.trial.length,first=hit(sim.trial,x=>x.group==='first');
    const redraw=n-first;
    const result=(g,count)=>`<button class="plain sim-out ${tone[g]}" data-sim="example" data-key="${g}" aria-pressed="${sim.filter===g}" ${count?'':'disabled'}>
      ${icon(g==='first'||g==='free'?'circle-check':'rotate')} <span>${groupNames[g]}</span><b>${count}</b>${icon('chevron-right')}</button>`;
    return `<section class="metric sim-outcome">
      ${heading('hand','How often would I mulligan?')}
      <div class="sim-answer"><strong>${simPct(redraw,n)}</strong> <span>You’d redraw in <b>${redraw} of ${n} games</b>.</span></div>
      <div class="sim-step"><b>First hand</b><span>${n} games</span></div>
      <div class="sim-decisions">${result('first',first)}${result('redraw',redraw)}</div>
      ${redraw?`<div class="sim-step"><b>After the free mulligan</b><span>${plural(redraw,'new hand')}</span></div>
      <div class="sim-decisions">${result('free',kept.length-first)}${result('again',n-kept.length)}</div>`:'<div class="sim-caption">Every first hand matched what you wanted.</div>'}
    </section>`;
  }
  function landChart(){
    const buckets=Array.from({length:8},(_,n)=>hit(sim.trial,x=>x.n===n));
    const peak=Math.max(1,...buckets);
    const inside=hit(sim.trial,x=>x.n>=sim.settings.lo&&x.n<=sim.settings.hi);
    return `<section class="metric sim-lands">
       ${heading('mountain-sun','Lands in your first hand','<small>Before any mulligans</small>')}
       <div class="sim-hist">${join(buckets,(count,i)=>{
        const filter='first'+i;
        const hint=plural(count,'hand')+' with '+plural(i,'land');
        return `<button class="plain ${i>=sim.settings.lo&&i<=sim.settings.hi?'mint':'slate'}" data-sim="example" data-key="${filter}" aria-pressed="${sim.filter===filter}" aria-label="${hint}" title="${hint} · ${simPct(count,sim.trial.length)}" ${!count?'disabled':''}>
          <span style="--v:${count/peak}"><b>${count}</b></span>
          <em>${i}</em>
        </button>`;
       })}</div>
       <div class="sim-caption"><strong>${inside} of ${sim.trial.length} hands</strong> had ${landRange()}. Select a bar to see examples.</div>
    </section>`;
  }
  function displayingFirst(){
    return (sim.filter==='redraw'||sim.filter.startsWith('first'))!==sim.flip;
  }

  function turnSelector(kept){
    const again=sim.trial.length-kept.length;
    return `<div class="sim-turn-select"><div class="sim-period" role="group" aria-label="Show results by turn">
      <b>By turn</b><div class="scorers">${join([1,2,3,4,5],t=>`<button data-sim="turn" data-key="${t}" aria-label="By turn ${t}" aria-pressed="${sim.turn===t}">${t}</button>`)}</div>
      </div><span><b>${plural(kept.length,'game')} played</b>${again?' · '+again+' needed another mulligan':''}</span></div>`;
  }
  function manaChart(kept){
    const n=kept.length,t=sim.turn;
    const counts=Array(t+1).fill(0);
    for(const x of kept)counts[x.result.rows[t-1].played]++;
    const missed=n-counts[t];
    const bars=counts.map((games,num)=>({games,num})).reverse();
    return `<section class="metric sim-times">
      ${heading('chart-column','Lands played by turn '+t)}
      <div class="sim-land-labels"><span>Lands played</span><span>Land drops missed</span><span>Games</span></div>
      <div class="sim-bars">${join(bars,({games,num})=>{
        const f='lands'+num, misses=t-num;
        const hint=plural(games,'game')+' with '+plural(num,'land')+' played by turn '+t;
        return `<button class="plain ${misses?'coral':'sky'}" data-sim="example" data-key="${f}" aria-label="${hint}, ${misses} missed" title="${hint} · ${simPct(games,n)}" aria-pressed="${sim.filter===f}" ${games?'':'disabled'}>
          <b>${plural(num,'land')}</b><span>${misses}</span><i><em style="width:${simPct(games,n)}"></em></i><strong>${games}</strong>
        </button>`;
      })}</div>
      <div class="sim-caption">${missed?`<strong class="sim-missed">${missed} of ${n} games</strong> missed at least one land drop.`:`<strong>${plural(n,'game')}</strong> played a land each turn.`}</div></section>`;
  }
  function commanderStatus(result,t){
    if(result.by&&result.by<=t)return 'ready';
    if(result.enough&&result.enough<=t)return 'colors';
    return 'low';
  }
  function matchesCommander(result,t,key){
    const status=commanderStatus(result,t);
    return key==='short'?status!=='ready':status===key;
  }
  function sourcesPanel(kept){
    const n=kept.length,t=sim.turn,cost=sim.manaNeeded;
    const pick=leaders.length>1?`<div class="scorers sim-partners">${join(leaders,(c,i)=>
      `<button data-sim="leader" data-key="${i}" aria-pressed="${sim.leaderIndex===i}">${esc(c.name.split(',')[0])}</button>`)}</div>`:'';
    const access=`<div class="sim-caption sim-access"><span>Games missing ${identity==='C'?'colorless mana':'a color'}</span>${join([...identity],k=>{
      const count=hit(kept,x=>!x.result.access[k]||x.result.access[k]>t);
      const hint=plural(count,'game')+' without '+colors[k].toLowerCase()+' mana by turn '+t;
      return `<button class="plain" aria-label="${hint}" title="${hint}" data-sim="example" data-key="miss${k}" ${count?'':'disabled'} aria-pressed="${sim.filter==='miss'+k}">${mana(k)}${count}</button>`;
    })}</div>`;
    if(cost==null){
      return `<section class="metric sim-colors">${heading('droplet','Mana by turn '+t)}${pick}
        <p class="da-note">${leader()?'Commander timing requires a known casting cost.':'Choose a commander in Deck Builder to check its casting cost.'}</p>${access}</section>`;
    }
    const outcomes=[
      ['ready','Can cast '+shortName(),'mint','circle-check'],
      ['short','Mana Starved','amber','circle-minus']
    ];
    const reasons=[['low','Less than '+cost+' mana'],['colors',cost+'+ mana, wrong colors']];
    return `<section class="metric sim-colors">
      ${heading('crown','Can I cast '+shortName()+' by turn '+t+'?',`<span class="sim-price">${rulesText(leader().manaCost)}</span>`)}
      ${pick}
      <div class="sim-costs">${join(outcomes,([key,label,tone,glyph])=>{
        const count=hit(kept,x=>matchesCommander(x.result,t,key));
        return `<button class="plain ${tone}" data-sim="example" data-key="${key}" aria-pressed="${sim.filter===key}" title="${plural(count,'game')} · ${simPct(count,n)}" ${!count?'disabled':''}>
          ${icon(glyph)}<span>${label}</span><i><em style="width:${simPct(count,n)}"></em></i><strong>${plural(count,'game')}</strong></button>`;
      })}</div>
      <div class="sim-reasons">${join(reasons,([key,reason])=>{
        const count=hit(kept,x=>matchesCommander(x.result,t,key));
        return count?`<button class="plain" data-sim="example" data-key="${key}" aria-pressed="${sim.filter===key}"><b>${count}</b> ${reason}</button>`:'';
      })}</div>
      ${access}</section>`;
  }
  function otherPlays(kept){
    return `<div class="sim-plays" aria-label="Plays that add to your board">${join([1,2],t=>{
      const n=hit(kept,x=>x.result.rows[t-1].play);
      const filter='spell'+t;
      return `<button class="metric plain sim-play-rate" data-sim="example" data-key="${filter}" aria-pressed="${sim.filter===filter}" title="Added to your board on turn ${t} · ${simPct(n,kept.length)}" ${n?'':'disabled'}>
        <b>${icon('bolt')} T${t} Play</b><span class="rate-track"><em style="width:${simPct(n,kept.length)}"></em></span><span><strong>${n}</strong> of ${kept.length} games</span>${icon('chevron-right')}</button>`;
    })}</div>`;
  }
  function matchingSamples(){
    const f=sim.filter,t=sim.turn;
    return sim.trial.filter(x=>{
      if(f==='redraw')return x.group!=='first';
      if(groupNames[f])return x.group===f;
      if(f.startsWith('first'))return x.n===+f.slice(-1);
      if(!x.result)return false;
      if(f.startsWith('miss')){const by=x.result.access[f.slice(-1)];return !by||by>t}
      if(f.startsWith('lands'))return x.result.rows[t-1].played===+f.slice(-1);
      if(f.startsWith('spell'))return x.result.rows[Number(f.slice(-1))-1].play;
      return matchesCommander(x.result,t,f);
    });
  }
  function handSamples(){
    const samples=matchingSamples(), f=sim.filter,t=sim.turn;
    const label=({ready:'Opening hand',short:'Mana Starved',low:'Mana Starved',colors:'Mana Starved',spell1:'T1 Play',spell2:'T2 Play'})[f]||
      (f.startsWith('lands')?plural(Number(f.slice(-1)),'land')+' played by turn '+t:
        f.startsWith('miss')?'Missing '+colors[f.slice(-1)].toLowerCase()+' by turn '+t:
        '');
    const x=samples[sim.index];
    if(!x)return `<section class="metric"><p>Try a broader keep rule to see sample hands.</p></section>`;
    const first=displayingFirst();
    const game=sim.trial.indexOf(x)+1;
    const shown=first?x.first:x.hand;
    const issues=first?x.before:x.issues;
    const example=sim.page==='timing'&&x.result&&!first;
    const ready=x.result?.by;
    let desc='Play this hand',tone='mint',glyph='circle-check';
    if(issues.length){
      desc=issues.join(' · ')+(first?' · Take the free mulligan':' · Mulligan again');
      tone='amber';glyph='rotate';
    }else if(example){
      if(f.startsWith('spell'))desc='Added to your board on turn '+f.slice(-1);
      else if(ready&&ready<=t)desc='Can cast '+shortName()+' on turn '+ready;
      else{
        tone='sky';glyph='circle-info';
        if(sim.manaNeeded==null)desc=plural(x.result.rows[t-1].played,'land')+' played';
        else desc=commanderStatus(x.result,t)==='low'?'Less than '+sim.manaNeeded+' mana by turn '+t:'Can’t produce the required colors together';
      }
    }
    const item=id=>{
      const c=library[id];
      return `<button class="plain sim-card" data-inspect="${c.id}" title="${esc(c.name)}">
       ${art(c,true)}<span>${esc(c.name)}</span></button>`;
    };
    return `<section class="metric sim-samples">
      <div class="panel-heading"><h2>${icon('clone')}Game ${game} <span class="sim-rule">${sim.page==='starts'?(first||x.group==='first'?'First hand':'After a mulligan'):esc(label)}</span></h2>
        <div class="sim-steps"><button class="plain tiny" data-sim="prev" aria-label="Previous example">${icon('chevron-left')}</button>
        <span>${sim.index+1} of ${samples.length}</span><button class="plain tiny" data-sim="next" aria-label="Next example">${icon('chevron-right')}</button>
        <button class="sim-play" data-sim="practice">${icon('play')} Practice hand</button></div>
      </div>
      <div class="sim-explain"><b>${plural(first?x.n:x.lands,'land')} in ${example?'opening hand':'hand'}</b><span class="${tone}">${icon(glyph)} ${desc}</span>
        ${sim.page==='starts'&&x.group!=='first'?`<button class="plain text" data-sim="original">${first?'See the new hand':'See the first hand'} ${icon('arrow-right-arrow-left')}</button>`:''}</div>
      <div class="sim-cards">${join(shown,item)}</div>
      ${example?`<div class="sim-turns">${join(x.result.rows.slice(0,t),(r,i)=>{
        const card=id=>id!=null?`<button class="plain text" data-inspect="${library[id].id}">${esc(library[id].name)}</button>`:'';
        return `<div><b>Turn ${i+1}</b> <span>${r.draw==null?'': 'Drew '+card(r.draw)}</span><span>${r.land==null?'<strong class="sim-missed">Missed land drop</strong>':'Played '+card(r.land)}${r.tapped?' · tapped':''}${r.choice?' · '+(colors[r.choice]||esc(r.choice)):''}${r.rock!=null?' + '+card(r.rock):''}</span><span>${plural(r.played,'land')} played${i+1>r.played?' · <b class="sim-missed">'+(i+1-r.played)+' missed</b>':''}</span></div>`
      })}</div>`:''}
    </section>`;
  }

  function selectExample(key){
    sim.index=0;sim.flip=false;sim.filter=key;
  }
  function ensureSample(){
    if(matchingSamples().length)return;
    const x=sim.trial.find(x=>x.result);
    if(x)selectExample(sim.page==='timing'?'lands'+x.result.rows[sim.turn-1].played:x.group);
    else if(sim.trial.length)selectExample(sim.trial[0].group);
  }
  function simSettings(){
    const s=sim.settings;
    const options=n=>join([0,1,2,3,4,5,6,7],i=>`<option ${i===n?'selected':''}>${i}</option>`);
    show('What do you want in your opening hand?',`<form id="keep-form">
      <p>Choose what you want in your first seven cards. If a hand misses any requirement, the simulator shuffles and draws seven new cards.</p>
      <div class="sim-bounds"><label>Minimum lands<select name="lo">${options(s.lo)}</select></label><label>Maximum lands<select name="hi">${options(s.hi)}</select></label></div>
      <label><input type="checkbox" name="early" ${s.early?'checked':''}> Includes a card that adds to your board for 2 mana or less</label>
      <label><input type="checkbox" name="ramp" ${s.ramp?'checked':''}> Includes a ramp card with mana value 2 or less</label>
      <fieldset><legend>Mana from opening lands</legend>
      ${join([...identity],k=>`<label><input type="checkbox" name="color" value="${k}" ${s.required.includes(k)?'checked':''}>${mana(k)} ${colors[k]}</label>`)}
      </fieldset>
      <small>Each color needs a potential land source. One land can cover several options. The mana view checks whether the costs can actually be paid together.</small>
      <p id="sim-error" role="alert"></p>
      <div class="sim-actions"><button type="button" id="sim-default">Reset</button><button class="primary" type="submit">Apply to 500 starts</button></div>
    </form>`);
    const form=$('#keep-form');
    $('#sim-default').onclick=()=>{
      form.elements.lo.value=2;form.elements.hi.value=4;
      form.querySelectorAll('input').forEach(b=>b.checked=false);
      $('#sim-error').textContent='';
    };
    form.onsubmit=e=>{
      e.preventDefault();
      const data=new FormData(form);
      const lo=Number(data.get('lo')),hi=Number(data.get('hi'));
      if(lo>hi){$('#sim-error').textContent='Minimum lands must be at most the maximum.';return}
      sim.settings={lo,hi,early:data.has('early'),ramp:data.has('ramp'),required:data.getAll('color')};
      dialog.close();
      selectExample(sim.page==='starts'?'redraw':'lands'+sim.turn);
      run(true);
    };
  }
  function simAction(btn){
    const {sim:act,key}=btn.dataset;
    if(sim.busy&&act!=='page')return;
    if(act==='page'){
      sim.page=key;
      selectExample(key==='timing'?'lands'+sim.turn:'redraw');
      ensureSample();
      if(key!=='mana'&&!sim.trial.length&&!sim.busy&&!unavailable)run();
      else render();
      panel.querySelector('[data-sim=page][aria-pressed=true]')?.focus({preventScroll:true});
      return;
    }
    if(act==='leader'){
      sim.leaderIndex=Number(key);
      selectExample('lands'+sim.turn);
      return run(true);
    }
    if(act==='settings')return simSettings();
    if(act==='run')return run();
    if(act==='method'){
      show('How the simulation works',`<div class="sim-method">
        <h3>500 independent starts</h3>
        <p>Each game shuffles the ${library.length} cards in your library. Commanders stay in the command zone. A card with a playable land on its reverse face counts as a land option. You’re looking for <b>${keepLabel()}</b>. If your first seven cards don’t match, we shuffle and draw seven new cards. If those don’t match either, we count that game under “Mulligan again” and stop there.</p>
        <h3>Comparing rules</h3><p>Changing the rule reuses the same shuffles. Run 500 starts draws a fresh sample. Results vary with each shuffle.</p>
        <h3>Mana through turn five</h3>
        <p>We draw one card each turn, starting on turn one. We only test mana in games where one of the first two hands met your requirements. We play one land per turn if possible. A tapped land counts. We check the commander’s cost before spending mana. “Mana Starved” counts games where you couldn’t pay that cost by the selected turn.</p>
        <h3>T1 Play and T2 Play</h3><p>Each counts games where a play added to your board on that turn. Permanents, token makers and the commander qualify. We exclude land drops, interaction, board wipes and spells that only draw cards. We choose one play per turn, favoring mana sources. Each card can be played only once. The model skips special costs and spells that require a target. It allows X to be zero for creatures that survive without counters.</p>
        <h3>What the estimates cover</h3>
        <p>We use common tapped lands, fetch lands, mana rocks, mana creatures and one filter per payment. We assume you pay life to untap a land when possible. Opponents, scry, extra draws and special costs can change the outcome.</p>
        <h3>Run time</h3><p>The background calculation took ${measured(sim.calc)}. The time shown next to your settings also covers worker startup, message delivery and updating the result panels. Card images load separately.</p>
      </div>`);
      return;
    }
    if(act==='practice'){
      const x=matchingSamples()[sim.index];
      return practice(x.key,!displayingFirst()&&x.group!=='first');
    }
    if(act==='example'){
      if(key==='spell2'&&sim.turn===1)sim.turn=2;
      selectExample(key);
    }
    if(act==='turn'){
      sim.turn=+key;selectExample('lands'+sim.turn);
      ensureSample();
    }
    if(act==='original')sim.flip=!sim.flip;
    if(act==='prev'||act==='next'){
      const n=matchingSamples().length;
      sim.index=(sim.index+n+(act==='next'?1:-1))%n;sim.flip=false;
    }
    render();
    panel.querySelector('[data-sim="'+act+'"]'+(key?'[data-key="'+key+'"]':''))?.focus({preventScroll:true});
  }

  return {view,click:simAction,dispose};
}
window.DeckAnalysisModel.createOpeningAnalysis=createOpeningAnalysis;
})();
