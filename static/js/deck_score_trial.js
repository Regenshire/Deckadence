// Read-only comparisons reuse the deck currently open in either Analysis entry point.
(() => {
  'use strict';
  function open({deck, url, dialog, show, esc, axes, rampLabel, payoffEvidence, recoveryEvidence, faceDetails, sagaEvidence, removalEvidence, damageEvidence}) {
    const commanders=deck.scoreTest.commanders;
    const cards=deck.cards;
    const ordered=cards.map((c,i)=>({c,i})).sort((x,y)=>x.c.card_name.localeCompare(y.c.card_name));
    const choices=ordered.filter(({c})=>c.role==='main');
    const options=items=>items.map(({i,c})=>`<option value="${i}">${esc(c.card_name)}${c.quantity>1?' ×'+c.quantity:''}</option>`).join('');
    const leaders=ordered.filter(({i})=>commanders[i]?.length);
    show('Test a change',`<div class="da-trial">
      <p class="explainer">Try a change with Deckadence. Your deck, saved scores and bracket overrides stay untouched.</p>
      ${leaders.length?`<div class="da-switch" role="group" aria-label="Test type">
      <button type="button" data-trial-mode="card" aria-pressed="true">Swap a card</button>
      <button type="button" data-trial-mode="commander" aria-pressed="false">Change commander</button></div>`:''}
      <label><span data-trial-label>Card to replace</span><select data-trial-out>${options(choices)}</select></label>
      <label data-trial-search>Replacement card<input type="search" maxlength="120" placeholder="Search the local card catalog" autocomplete="off" /></label>
      <div data-trial-results></div>
      <div data-trial-info role="status" aria-live="polite">Enter two or more letters to find a card.</div>
      <div data-trial-summary></div>
    </div>`);
    const root=dialog.querySelector('.da-trial');
    const $=s=>root.querySelector(s);
    const out=$('[data-trial-out]'), search=$('input'), results=$('[data-trial-results]');
    const info=$('[data-trial-info]'), area=$('[data-trial-summary]');
    let timer,active,revision=0,mode='card';
    function reset(){
      clearTimeout(timer);
      active?.abort();
      revision++;
      area.replaceChildren();
      info.textContent='';
    }
    dialog.addEventListener('close',reset,{once:true});
    async function request(body,finish){
      active?.abort();
      const token=++revision;
      active=new AbortController();
      try{
        const res=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},
            body:JSON.stringify(body),signal:active.signal});
        const data=await res.json();
        if(token!==revision||!dialog.open||!root.isConnected)return;
        if(!res.ok){ info.textContent=data.error||'This change could not be scored.'; return; }
        finish(data);
      }catch(err){
        if(token===revision&&err.name!=='AbortError')info.textContent='Could not calculate that change. Try again or choose another card.';
      }
    }
    function render({before,after}){
      info.textContent='';
      const row=(key,title,n=2)=>{
        const a=before[key],b=after[key],delta=Number((b-a).toFixed(n));
        const change=delta?(delta>0?'+':'−')+Math.abs(delta).toFixed(n):'—';
        return `<tr><th scope="row">${esc(title)}</th><td>${a.toFixed(n)}</td><td>${b.toFixed(n)}</td>
          <td class="${delta&&key!=='bracket'?(delta>0?'increase':'decrease'):''}">${change}</td></tr>`;
      };
      const evidence=(x)=>`<div class="da-trial-proof"><b>${esc(x.name)}</b>
        ${x.payoff?payoffEvidence(x.payoff):x.matches.length?`<span>${esc(x.matches.join(' · '))}</span>`:''}
        ${sagaEvidence(x.sagaEngine)}
        ${x.removal?`<span>${esc(x.removal.label)} · Interaction weight ${x.removal.weight.toFixed(3)}×</span>${removalEvidence(x.removal)}`:''}
        ${x.damage?damageEvidence(x.damage,true):''}
        ${x.conditionalFace?`<span>After setup · ${esc(x.conditionalFace.name)}</span>${faceDetails(x.conditionalFace)}`:''}
        ${(x.tokenBatches||[]).map(line=>`<small class="da-effect">${esc(line)}</small>`).join('')}
        ${x.engine?`<span>${esc(x.engine.labels.join(' · '))}</span>${recoveryEvidence(x.engine,true)}`:''}
        ${x.response?`<span>${esc(x.response.label)}${x.response.abilities&&x.response.method==='counter'?' · Also counters abilities':''}</span>
          <span>${x.response.name!==x.name?esc(x.response.name)+' · ':''}Response weight ${x.response.weight.toFixed(3)}×</span>`:''}
        ${x.ramp?`<span>${esc(x.ramp.limited?x.ramp.reason:rampLabel(x.ramp))} · Ramp weight ${x.ramp.weight.toFixed(3)}×</span>
          ${x.ramp.limited?`<span>${x.ramp.matches} matching library ${x.ramp.matches===1?'spell':'spells'} · ${esc(rampLabel(x.ramp))}</span>`:''}`:''}
        ${!x.land&&Number.isFinite(x.weight)&&x.weight!==x.response?.weight&&x.weight!==x.removal?.weight&&x.weight!==x.ramp?.weight?`<span>${x.engine?.recovery?'Recursion weight':x.ramp||x.response||x.removal||x.engine?'Other roles':'Role weight'} ${x.weight.toFixed(3)}×</span>`:''}</div>`;
      const support=`<p>Mana-adjusted commander support · ${before.effectiveSupport.toFixed(1)} → ${after.effectiveSupport.toFixed(1)} cards</p>`;
      const shared=after.shared;
      const coverage=shared?`<p>${after.engines.map(esc).join(', ')} and ${shared.slots} other cards work together through ${esc(shared.resource)}. That reduces the penalty for having fewer widely played cards.</p>`:'';
      area.innerHTML=`<div class="da-trial-names"><span>${esc(before.name)}</span><span>→</span><b>${esc(after.name)}</b></div>
        <table aria-label="Deckadence before and after"><thead><tr><th>Deckadence</th><th>Current</th><th>Trial</th><th>Change</th></tr></thead><tbody>
        ${row('power','Power')}${row('bracket','Auto bracket',0)}
        ${before.competitiveDelta||after.competitiveDelta?row('basePower','Base power')+row('competitiveDelta','Early access'):''}
        ${before.gameChangerDelta||after.gameChangerDelta?row('gameChangerDelta','Game Changer bonus in total'):''}
        ${axes.map(([key,label])=>row(key,label)).join('')}${before.manaRating!=null&&after.manaRating!=null?row('manaRating','Mana base'):''}</tbody></table>
        ${support}${coverage}
        ${before.payoff||after.payoff?`<p>Chance of drawing and affording a payoff or support card by turn seven · ${(100*before.payoffAccess).toFixed(1)}% → ${(100*after.payoffAccess).toFixed(1)}%</p>`:''}
        ${mode==='card'?`<div class="da-trial-proof-row">${evidence(before)}${evidence(after)}</div>`:''}
        <h3>Trial bracket</h3>${after.restrictions.map(s=>`<p>${esc(s)}</p>`).join('')}`;
    }
    function compare(change){
      reset();
      results.replaceChildren();
      info.textContent='Recalculating both lists…';
      const payload=cards.map(c=>({printing:c.printing,role:c.role,quantity:c.quantity}));
      request({cards:payload,remove:Number(out.value),...change},render);
    }
    function lookup(){
      reset();
      results.replaceChildren();
      const query=search.value.trim();
      if(query.length<2){info.textContent='Enter two or more letters to find a card.';return;}
      info.textContent='Searching…';
      timer=setTimeout(()=>request({query},data=>{
        info.textContent=data.cards.length?'Select a card to compare scores.':'No matching Commander cards found.';
        data.cards.forEach(card=>{
          const button=document.createElement('button');
          button.type='button'; button.className='plain';
          const identity=card.identity.join('')||'Colorless';
          button.innerHTML=`<span>${esc(card.name)}</span><small>${esc(identity)} · ${esc(card.type)}</small>`;
          button.addEventListener('click',()=>{search.value=card.name;compare({add:card.uuid});});
          results.append(button);
        });
      }),180);
    }
    function run(){
      reset();
      results.replaceChildren();
      if(mode==='card'){lookup();return;}
      const eligible=ordered.filter(({i})=>commanders[out.value]?.includes(i));
      results.innerHTML=`<label>Move from the library to the command zone<select>${options(eligible)}</select></label>`;
      const select=results.querySelector('select');
      function promote(){
        reset();
        info.textContent='Recalculating with the same 100 cards…';
        const payload=cards.map(c=>({printing:c.printing,role:c.role,quantity:c.quantity}));
        request({cards:payload,remove:Number(out.value),promote:Number(select.value)},render);
      }
      select.addEventListener('change',promote);
      promote();
    }
    for(const button of root.querySelectorAll('[data-trial-mode]')){
      button.addEventListener('click',()=>{
        if(mode===button.dataset.trialMode)return;
        mode=button.dataset.trialMode;
        for(const b of root.querySelectorAll('[data-trial-mode]'))b.setAttribute('aria-pressed',String(b===button));
        const leader=mode==='commander';
        $('[data-trial-search]').hidden=leader;
        $('[data-trial-label]').textContent=leader?'Move to the library':'Card to replace';
        out.innerHTML=options(leader?leaders:choices);
        run();
      });
    }
    out.addEventListener('change',run);
    search.addEventListener('input',lookup);
    search.addEventListener('focus',()=>{
      if(mode==='card'&&!results.childElementCount&&search.value.trim().length>=2)lookup();
    });
    out.focus({preventScroll:true});
  }
  window.DeckScoreTrial={open};
})();
