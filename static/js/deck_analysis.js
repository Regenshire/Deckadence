/* Shared read-only deck analysis. */
(() => {
"use strict";
const {escapeText:esc,icon,mana,brackets,colors,join}=window.CommanderCards;
const {compile,library:libraryCards,sum,choose,probabilities,openingPlans}=window.DeckAnalysisModel;
const {coloredPips}=window.DeckadenceAnalysisModel;
const symbolBase=new URL('../img/symbols/',document.currentScript.src).href;
const categories = {advantage:'Resource Advantage',fastmana:'Permanent Fast Mana',disruption:'Disruption',combo:'Combo Pieces',tutor:'Tutors'};
const categoryIcon = {advantage:'layer-group',fastmana:'bolt',disruption:'shield-halved',combo:'puzzle-piece',tutor:'magnifying-glass'};

const plural = (n,word) => `${n} ${word}${n===1?'':'s'}`;

const segment = (name,items,active)=>`<div class="scorers">${join(items,x=>`<button data-${name}="${x}" aria-pressed="${active===x}">${x}</button>`)}</div>`;

function oracleRules(c,className){
  const text=c.raw.text?.trim();
  return text?`<p class="${className}">${rulesText(text)}</p>`:'';
}

function rulesText(text){
  return esc(text).replace(/\{([WUBRG]\/[WUBRG]|[WUBRGCT]|\d{1,2}|X)\}/g,(raw,s)=>{
    if(s.includes('/'))return `<span class="oracle-symbol da-hybrid" role="img" title="${raw}" aria-label="${raw}"><img src="${symbolBase}${s[0]}.svg" alt=""><img src="${symbolBase}${s[2]}.svg" alt=""></span>`;
    const glyph=s==='T'?'<i class="tap-glyph">&#xe61a;</i>':/^[WUBRGC]$/.test(s)?`<img src="${symbolBase}${s}.svg" alt="">`:s;
    return `<span class="oracle-symbol" role="img" title="${raw}" aria-label="${raw}"><span aria-hidden="true">${glyph}</span></span>`;
  });
}

function init(config) {
  const host=document.getElementById('deck-analysis-host');
  const template=host.querySelector('template');
  const root=host.shadowRoot||host.attachShadow({mode:'open'});
  if(template)root.append(template.content);
  const $=selector=>root.querySelector(selector);
  const modal=$('#deckAnalysis'), dialog=$('#details');
  const state={group:'Types'};
  const chartRoot=$('#statsModal');
  chartRoot.querySelector('.an-window').removeAttribute('aria-modal');
  chartRoot.querySelector('.an-window').setAttribute('role','region');
  const nativeAnalysis = window.DeckadenceAnalysis.init({
    context:'Deck',root:chartRoot,embedded:true,allowFiltered:Boolean(config.getCards),
    getCards:()=>a.all.filter(c=>!c.raw.unknown||c.raw.chart)
      .map(c=>({...c.raw,...c.raw.chart,entryId:c.id})),
    getSubtitle:()=>d.name
  });
  const imageUrl=uuid=>uuid?host.dataset.image.replace('CARD_UUID',encodeURIComponent(uuid)):'';
  const providers={local:'Deckadence',arcmind:'ArcMind',edh:'EDHPowerLevel',scrycheck:'ScryCheck'};
  let sequence=0,controller=null,deckId;
  const panel=$('#da-panel'), scroll=$('#da-scroll'), charts=$('#da-chart-host');
  const tabs={
    overview:['chart-simple','Overview'], mana:['droplet','Mana & draws'], roles:['layer-group','Card roles'],
    wins:['chess-knight','Deck Strategy'], cards:['magnifying-glass','Card explorer'], power:['gauge-high','Power & bracket'],
    lab:['flask','Bracket Lab'], charts:['chart-pie','Detailed charts'], data:['database','Deck data']
  };
  const roles=[
    ['Ramp','bolt','#ebbe6d','Nonland mana sources, land searches on spells, extra land plays and cost reductions.'],
    ['Card draw','book-open','#78acf8','Cards that draw, including repeatable engines, one-time effects and looting.'],
    ['Interaction','hand-sparkles','#be9bf5','Answers such as targeted removal, counters and disruption.'],
    ['Board wipes','burst','#f28f83','Effects that can remove several permanents, including one-sided and conditional effects.'],
    ['Protection','shield-halved','#6bdab9','Effects that protect you or other permanents. A card’s own defensive keywords don’t count.'],
    ['Tutors','magnifying-glass','#d294ed','Searches for specific cards or card types, excluding routine land searches.'],
    ['Recursion','rotate-left','#7bcbdc','Returning cards from a graveyard or playing them again.'],
    ['Tokens','clone','#abc78b','Token creators and effects that increase how many tokens you make.']
  ];
  const axes=[
    ['speed','Speed','How quickly the deck can develop its board and start making plays.','Ramp'],
    ['consistency','Consistency','How reliably the deck can find the cards it needs.','Card draw'],
    ['interaction','Interaction','How well the deck can respond to other players’ plans.','Interaction'],
    ['resilience','Resilience','How well the deck can protect its board and rebuild after disruption.','Protection'],
    ['winCondition','Win condition','How effectively the deck can turn an advantage into a win.',null]
  ];

  let a,d,provider,pattern,wins,strategy,tab='overview',axis=0,seen=7,role=0,hand=[],handIndex=0;
  let query='',facet='',sort='Name',focusCard='',previousOverflow='';

  const filterRole=r=>a.known.filter(c=>c.roles.includes(r));

  const pct=n=>(100*n).toFixed(1)+'%';
  const link=(title,target)=>`<button class="plain text da-link" data-section="${target}">${title} ${icon('chevron-right')}</button>`;
  const heading=(name,title,more='')=>`<div class="panel-heading"><h2>${icon(name)}${title}</h2>${more}</div>`;

  const library=()=>libraryCards(a.all);
  const providerName=()=>providers[provider]||'Power';
  const providerData=()=>d.providers[provider];

  const buckets = (values=a.priced)=>Array.from({length:8},(_,i)=>values.filter(c=>Math.min(7,Math.floor(c.mv))===i));
  const bucketName = i => Number(i)===7?'7+':i;
  function curve() {
    const groups=buckets(), high=Math.max(1,...groups.map(sum));
    return `<section class="metric curve">
      <div class="panel-heading"><h2>${icon('chart-simple')} Mana curve</h2>
        <button class="plain average" data-detail="curve"><b>${a.avg}</b> avg. mana value ${icon('circle-info')}</button>
      </div>
      <div class="plot">${groups.map((cards,i)=>{
        const count=sum(cards), creatures=sum(cards.filter(c=>c.types.includes('Creature')));
        const label=`Mana value ${bucketName(i)} · ${plural(count,'card')} · ${plural(creatures,'creature')}, ${plural(count-creatures,'other spell')}`;
        return `<button class="plain column" data-cost="${i}" aria-label="${label}" title="${label}" ${!count?'disabled':''}>
          <span class="stackwrap"><span class="stack" style="height:${100*count/high}%">
            <b>${count}</b><span class="spells" style="flex:${count-creatures}"></span><span class="creatures" style="flex:${creatures}"></span>
          </span></span><span class="cost">${bucketName(i)}</span></button>`;
      }).join('')}</div>
      <div class="metric-foot"><span><i class="dot creatures"></i>Creatures</span><span><i class="dot spells"></i>Other spells</span>
        <button class="plain subtle" data-detail="curve">${a.count===sum(a.spells)?a.count:a.count+' of '+sum(a.spells)} nonlands ${icon('chevron-right')}</button></div>
    </section>`;
  }
  const palette=['#72a6ff','#60d3bb','#b095f5','#edb563','#eb85a5','#6bc4eb','#b4d87e','#c7b8a7','#a0b4d1','#7c8592'];
  const typeNames={Land:'Lands',Creature:'Creatures',Instant:'Instants',Sorcery:'Sorceries',Enchantment:'Enchantments',Artifact:'Artifacts',Planeswalker:'Planeswalkers',Battle:'Battles',Kindred:'Kindred',Other:'Other'};
  function breakdown(group) {
    const values=new Map();
    let rows=group==='Colors'?a.spells:group==='Subtypes'?a.known.filter(c=>c.types.includes('Creature')):a.known;
    for(const c of rows) {
      const keys=group==='Types'?c.types.map(t=>typeNames[t]):group==='Subtypes'?(c.sub.length?c.sub:['No subtype']):c.raw.colors.length>1?['Multicolor']:[colors[c.raw.colors[0]||'C']];
      keys.forEach(k=>{ if(!values.has(k)) values.set(k,[]); values.get(k).push(c); });
    }
    const hues={White:'#f1e6c0',Blue:'#70b6e9',Black:'#b4a4ba',Red:'#ee8876',Green:'#75be8e',Multicolor:'#eac062',Colorless:'#a4b0bf'};
    const parts=[...values].sort((a,b)=>sum(b[1])-sum(a[1])||a[0].localeCompare(b[0])).map(([label,cards],i)=>({label,cards,n:sum(cards),color:hues[label]||palette[i%palette.length]}));
    return {rows,parts};
  }
  function composition() {
    const group=state.group;
    const {rows,parts}=breakdown(group);
    const total=parts.reduce((n,p)=>n+p.n,0);
    const detail=group==='Types'?'Cards can have more than one type':group==='Subtypes'?'Creature subtypes can overlap':'Nonland card colors';
    let end=0;
    const stops=parts.map(p=>{const start=end;end+=p.n/total*100;return `${p.color} ${start}% ${Math.max(start,end-.42)}% , var(--panel) ${Math.max(start,end-.42)}% ${end}%`});
    const overflow=parts.length>6;
    return `<section class="metric compose">
      <div class="panel-heading"><h2>${icon('chart-pie')} Card composition</h2>${segment('group',['Types','Subtypes','Colors'],group)}</div>
      <div class="comp-body">
        <button class="plain ring" style="--donut:${total?'conic-gradient('+stops.join(',')+')':'#333a45'}" data-detail="parts" aria-label="View all ${group.toLowerCase()}">
          <b>${sum(rows)}</b><span>${group==='Types'?'Cards':group==='Subtypes'?'Creatures':'Nonlands'}</span></button>
        <div class="parts">${parts.slice(0,overflow?5:6).map((p,i)=>partButton(p,i,group)).join('')||'No matching cards'}
        ${overflow?`<button class="plain text" data-detail="parts">+ ${parts.length-5} more ${group.toLowerCase()}</button>`:''}</div>
      </div>
      <div class="metric-foot"><span>${detail}</span><button class="plain text" data-detail="parts">View all ${icon('chevron-right')}</button></div>
    </section>`;
  }
  function partButton(p,i,group) {
    return `<button class="plain part" data-part="${i}" data-kind="${group}"><i class="dot" style="background:${p.color}"></i>${esc(p.label)}<b>${p.n}</b></button>`;
  }
  function changes() {
    const fast=a.changes.filter(c=>c.raw.category==='fastmana');
    const bonus=provider==='local'&&providerData()?.gameChangerBonus;
    return `<section class="metric changes"><div class="panel-heading">
        <h2>${icon('bolt')} Game Changers <span class="amount">${sum(a.changes)}</span></h2>
        <button class="plain text" data-detail="changes" aria-label="View Game Changer details">View details ${icon('chevron-right')}</button>
      </div>
      ${bonus?.count?`<p class="da-note da-gc-credit">Power from Game Changer status <b>+${bonus.delta.toFixed(2)}</b> · Already included</p>`:''}
      ${a.changes.length?join(a.changes,c=>`<button class="plain change" data-card="${c.id}">
        <span class="crop"><img src="${esc(c.raw.image)}" alt=""></span>
        <b>${c.qty>1?c.qty+'× ':''}${esc(c.name)}</b>
        <span class="tag ${esc(c.raw.category)}">${icon(categoryIcon[c.raw.category])}${categories[c.raw.category]}</span>${icon('chevron-right')}</button>`):`<p class="empty">No Game Changers found in ${sum(a.known)} identified cards.</p>`}
      <div class="metric-foot"><span>${a.unknown.length?sum(a.unknown)+' unidentified · count may change':sum(fast)+' Permanent Fast Mana included'}</span><button class="plain text" data-facet="Game Changers">Inspect cards ${icon("chevron-right")}</button></div>
    </section>`;
  }
  const marker=bad=>icon(bad?'circle-info':'circle-check');
  function checks() {
    const n=a.notes.length;
    return `<section class="metric checks"><div class="panel-heading"><h2>${icon('database')} Deck data
      ${n?'<span class="amount notice">'+plural(n,'note')+'</span>':''}</h2>
      <button class="plain text" data-detail="checks" aria-label="View deck data details">View details ${icon('chevron-right')}</button></div>
      ${a.issues.map((x,i)=>`<button class="plain checkline ${x.bad?'notice':''}" data-check="${i}">
        ${marker(x.bad)}${esc(x.title)}<b>${x.value}</b>${icon('chevron-right')}</button>`).join('')}
      <div class="metric-foot"><span>${icon('circle-info')} ${n?'You can still edit and save this deck.':'Main deck only'}</span></div>
    </section>`;
  }
  function show(title,content,footer=''){
    dialog.innerHTML=`<div class="panel-head"><h2 id="detail-title">${esc(title)}</h2><button class="plain tiny" aria-label="Close" data-op="close">${icon('xmark')}</button></div>
      <div class="detail-body">${content}</div>${footer?'<div class="dialog-foot">'+footer+'</div>':''}`;
    if(!dialog.open) dialog.showModal();
    dialog.querySelector('[data-op=close]').focus();
    dialog.querySelector('.detail-body').scrollTop=0;
  }
  const note=(text)=>`<p class="explainer">${text}</p>`;
  function cardRows(rows){
    return join([...rows].sort((x,y)=>x.name.localeCompare(y.name)),c=>`<div class="match"><span>${c.qty}×</span>
      <div><b>${esc(c.name)}</b><small>${esc(c.raw.type_line||'Unidentified card')}</small></div>
      <span>${c.land?'Land':c.mv==null?'Unknown':'MV '+c.mv}</span></div>`);
  }
  function inspect(title,rows,detail=''){
    show(title,note(plural(sum(rows),'card')+' · '+esc(d.name))+detail+cardRows(rows));
  }
  function dataDetail(i){
    const issues=i==null?a.issues:[a.issues[i]];
    show(i==null?'Deck data':a.issues[i].title, note('These notes are informational. You can always make changes and save.')+
      join(issues,x=>`<div class="issue ${x.bad?'notice':''}"><strong>${marker(x.bad)} ${esc(x.title)}<span>${x.value}</span></strong>
        <p>${x.bad||!x.rows?esc(x.note):['','All cards identified.','Each card has a matching printing.','Every identified nonland has a mana value.'][a.issues.indexOf(x)]}</p>
        ${cardRows(x.rows||[])}</div>`)+note('Sideboards and maybeboards are excluded.'),
      `<button class="primary" data-page="builder">${icon('pen')} ${config.openBuilder?'Open in Builder':'Back to deck'}</button>`);
  }
  function gcDetail(id){
    const rows=id==null?a.changes:a.changes.filter(c=>c.id===id);
    if(!rows.length&&id!=null)return;
    const summary=id==null?note(`${plural(sum(rows),'Game Changer')} in ${sum(a.known)} identified cards.`):'';
    show(id==null?'Game Changers':rows[0].name, summary+join(rows,c=>`<article class="gc-entry">
      <div class="gc-detail"><span class="crop"><img src="${esc(c.raw.image)}" alt=""></span><div>
        <b>${esc(c.name)}${c.qty>1?' × '+c.qty:''}</b><small>${esc(c.raw.type_line)}</small>
        <span class="tag ${esc(c.raw.category)}">${icon(categoryIcon[c.raw.category])}${categories[c.raw.category]}</span>
      </div></div>
      ${oracleRules(c,'gc-oracle')}</article>`));
  }
  function detail(kind) {
    if(kind==='checks')dataDetail();
    if(kind==='changes')gcDetail();
    if(kind==='parts'||kind==='types') {
      const g=kind==='types'?'Types':state.group;
      const {parts}=breakdown(g);
      show(g==='Subtypes'?'Creature subtypes':'Card '+g.toLowerCase(),note(g==='Colors'?'Each identified nonland appears in one color group. Multicolor cards are grouped together.':'A card can appear in multiple groups. Select a row to see the cards.')+
        parts.map((p,i)=>partButton(p,i,g)).join(''));
    }
    if(kind==='curve'){
      show('Mana curve',note(`Average mana value · ${a.avg} across ${a.count} nonlands${a.leaders.length?', including designated commanders':''}. Lands and missing mana values are excluded.`)+
        (a.priced.length!==a.spells.length||a.unknown.length?note(`${sum(a.spells)-a.count} missing mana values · ${sum(a.unknown)} unidentified cards`):'')+
        buckets().map((r,i)=>`<button class="plain part" data-cost="${i}">Mana value ${bucketName(i)}<b>${plural(sum(r),'card')}</b>${icon('chevron-right')}</button>`).join(''),
        `<button data-op="charts">${icon('chart-pie')} More charts</button>`);
    }
  }

  const unknown=()=>sum(a.unknown);
  const libraryUnknown=()=>a.unknown.some(c=>!a.leaders.includes(c));
  const bracketBadge=n=>Number.isInteger(n)&&n>=1&&n<=5
    ? `<strong class="grade b${n}">${n}</strong> ${brackets[n]}` : 'Unrated';
  function banner(){
    const s=providerData();
    const result=d.isCommander?`<button class="da-result" data-section="power">
      <span>${providerName()}<b>${s?s.power.toFixed(2):'—'}<small> / 10</small></b></span>
      <span>${d.bracketOverride?'Bracket · Override':'Bracket'}<b>${bracketBadge(d.bracketOverride||s?.bracket)}</b></span>${icon('chevron-right')}</button>`:'';
    const banner=$('#da-banner');
    const art=d.art?host.dataset.art+d.art:a.leaders[0]?.raw.image;
    banner.style.setProperty('--da-art',art?`url("${art}")`:'none');
    banner.style.setProperty('--da-focus',d.art?'24%':'29%');
    banner.innerHTML=`<div class="da-name">
      <div class="da-label" id="da-title">${icon('chart-simple')} Deck Analysis</div>
      <h2>${esc(d.name||'Untitled deck')} ${mana(d.identity)}</h2>
      <div class="da-byline">${esc([d.commander,d.type].filter(Boolean).join(' · '))}</div></div>
      ${result}
      ${d.isCommander&&upgrades?'<button class="primary" id="open-upgrades" data-da="upgrades">'+icon('wand-magic-sparkles')+' Suggest Upgrades</button>':''}
      <div class="da-controls"><button class="tiny plain" aria-label="Maximize analysis" data-da="expand">${icon('expand')}</button>
      <button class="tiny plain" aria-label="Close analysis" data-da="close" autofocus>${icon('xmark')}</button></div>`;
  }
  function footer(){
    $('#da-footer').innerHTML=`<span>${icon('layer-group')} <b>${a.total} cards</b> <span>· ${sum(a.lands)} lands · ${sum(a.spells)} nonlands${unknown()?' · '+unknown()+' unknown':''}</span></span>
      <button class="plain da-quality" data-section="data">${a.notes.length?icon('circle-info')+' '+a.notes.length+' data '+(a.notes.length===1?'note':'notes'):icon('circle-check')+' Data complete'}</button>
      <div class="da-grow"></div>
      <button data-page="builder" class="plain text">${icon('pen')} ${!config.openBuilder?'Back to deck':'Open in Builder'}</button>
      <button data-da="close" class="primary">Done</button>`;
  }
  let inHand=false, beforeScroll=0, backTo='', history=[], routes=[], route=0, activeTurn=1, curveScope='Deck';
  const currentPlan=()=>routes[route];
  const plays=()=>currentPlan().rows;
  let session,game,openingAnalysis;
  function updateHand(){
    game=session.state();
    hand=game.held.map(i=>game.cards[i]);
    routes=openingPlans(hand,a.leaders,d.identity,[],game.kept?game:null);
    route=0;
    activeTurn=game.kept?Math.min(plays().length,game.turn||1):currentPlan().first+1;
  }
  function draw(random=Math.random,mulligan=false){
    if(session){
      history.push(session);
      if(history.length>20)history.shift();
    }
    const mode=d.isCommander?'multiplayer':game?.mode||'play';
    session=window.DeckAnalysisModel.openingSession(library(),mode,random,a.leaders,game?.seat);
    if(mulligan)session.mulligan();
    updateHand();
    handIndex++;
  }
  function proxy(c){
    return `<span class="da-proxy">${mana(c.raw.colors?.join('')||'C')}<b>${esc(c.name)}</b></span>`;
  }
  function art(c,large=false){
    const img=c.raw.image;
    return img?`<img src="${esc(img)}" data-art="${c.id}" alt="" ${large?'':'loading="lazy"'}>`:proxy(c);
  }
  root.addEventListener('error',event=>{
    const image=event.target;
    if(!image.matches?.('img'))return;
    if(image.matches('.da-combo-print')){image.parentElement.remove();return}
    const card=a?.all.find(c=>c.id===image.dataset.art);
    if(card)card.raw.image='';
    image.outerHTML=card&&!image.closest('.da-thumb')?proxy(card):icon('image');
  },true);
  function thumb(c){
    return `<span class="da-thumb">${c.raw.image?art(c):icon('layer-group')}</span>`;
  }
  function radar(values){
    const point=(i,r)=>[110+Math.sin(i*2*Math.PI/5)*r,102-Math.cos(i*2*Math.PI/5)*r];
    const shape=arr=>arr.map((v,i)=>point(i,v*7.4).join(',')).join(' ');
    return `<svg class="radar" viewBox="0 0 220 205" role="img" aria-label="${esc(providerName())} five-axis profile">
      ${join([10,8,6,4,2],r=>`<polygon points="${shape(values.map(()=>r))}" fill="#23303f" fill-opacity=".25" stroke="#39485b"/>`)}
      ${join(values,(_,i)=>`<line x1="110" y1="102" x2="${point(i,74)[0]}" y2="${point(i,74)[1]}" stroke="#425067"/>`)}
      <polygon points="${shape(values)}" fill="#52d7bb" fill-opacity=".23" stroke="#6ee4c5" stroke-width="2.2" stroke-linejoin="round"/>
      ${join(values,(v,i)=>`<circle cx="${point(i,v*7.4)[0]}" cy="${point(i,v*7.4)[1]}" r="${i===axis?5:3}" fill="${i===axis?'#fff':'#73e6cf'}" stroke="#23554a"/>`)}
      ${join(['Speed','Consistency','Interaction','Resilience','Win con'],(t,i)=>`<text x="${[110,184,162,57,37][i]}" y="${[16,64,182,182,64][i]}" text-anchor="middle" fill="${i===axis?'#fff':'#b5c5da'}" font-size="11.5">${t}</text>`)}
    </svg>`;
  }
  const proofGroups = {
    speed:{ramp:'Ramp',early:'Mana value ≤ 2',fast:'Fast mana',reducer:'Cost reduction',fetch:'Land search',casting:'Copies, free casts or reanimation',burst:'Multipliers'},
    consistency:{engine:'Draw engine',draw:'Card draw',dig:'Card access',tutor:'Nonland tutor',top:'Library setup',replay:'Replay',payoff:'Payoff',fix:'Fixing'},
    interaction:{counter:'Counterspell',stack:'Return spell to hand',otherStack:'Other stack response',wipe:'Board wipe',spot:'Targeted interaction',hate:'Graveyard hate',tax:'Tax or restriction',modes:'Multiple modes',broadCounter:'Broad counter',abilityCounter:'Counters abilities',alternative:'Conditional free cast'},
    resilience:{counter:'Counterspell',stack:'Return spell to hand',otherStack:'Other stack response',protect:'Protection',recur:'Recursion',replay:'Replay',tax:'Tax or restriction',life:'Life gain'},
    winCondition:{sagaEngine:'Repeat chapter I',spell:'Spell payoff',army:'Token production',magecraft:'Magecraft',burn:'Damage or life loss',team:'Team buff',beater:'Large creature',turns:'Extra turn or combat',alternate:'Alternate win',payoff:'Payoff',conditional:'Conditional pressure',combo:'Combo piece'}
  };
  function commanderInclusion(){
    const name=a.leaders.length===1?a.leaders[0].name.split(' // ')[0]:'';
    const slug=name.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase()
      .replace(/['’.,"]/g,'').replace(/[^a-z0-9]+/g,'-').replace(/^-|-$/g,'');
    const path=slug?'commanders/'+slug:'commanders';
    const label=slug?'View '+esc(name)+' on EDHREC':'Find commanders on EDHREC';
    return `<a class="da-external" href="https://edhrec.com/${path}" target="_blank" rel="noopener noreferrer">${label} ${icon('arrow-up-right-from-square')}</a>`;
  }
  function responseFace(card,action){
    const face=card.faces_json[action.face];
    return face?`<small>Response · ${esc(face.face_name)} ${rulesText(face.mana_cost||'')}</small>`:'';
  }
  function rampLabel(r){
    if(r.limited){
      if(r.leaders.length)return 'Helps cast '+r.leaders.join(' and ');
      if(!r.matches)return 'No eligible spells found';
      return r.reason==='Cost reduction'?'Discount applies to library spells only':'Mana usable for library spells only';
    }
    const labels={
      'Net mana':'Adds mana after activation costs',
      'Extra land from hand':'Needs another land in hand',
      'Variable or unknown cost':'No fixed mana cost for the estimate',
      'No eligible land':'No eligible land found · No ramp credit',
      'Other setup':'Requires additional setup',
      'Combat':'Requires combat',
      'Ritual':'One-time mana',
      'Kicked once':'First mana available after paying for one kick',
      'Charge mana':'First charge requires paying for every X',
      'Stored X counter':'Spend a stored counter for one mana',
      'Own colors':'Counts only this permanent’s colors',
      'Counts itself':'Can use its own creature type or ability',
      'Restricted or scaling mana':'Mana depends on the board or spell type',
      'Cost reduction':'Discount requires additional setup'
    };
    return labels[r.reason]||r.reason;
  }
  function rampEvidence(r){
    if(['Discard a land','Imprint a colored nonartifact, nonland card'].includes(r.reason)){
      const need=r.reason==='Discard a land'?'two lands, including one to discard':'an eligible card to exile';
      return `<small>${esc(r.reason)} · Given this source, ${pct(r.coverage)} chance of also seeing ${need} in the first ten cards.</small>`;
    }
    const boardCost=['Colored legendary creature or planeswalker','Two other artifacts'];
    if(boardCost.includes(r.reason)){
      return `<small>${esc(r.reason)} · ${pct(r.coverage)} chance of meeting the card requirement given this source in the first ten cards. Includes eligible commanders and permanents costing up to two mana. The mana base checks whether you can play them.</small>`;
    }
    if(!r.limited)return `<small>${esc(rampLabel(r))}</small>`;
    const ids=new Set(r.targets);
    const matches=a.all.filter(c=>c.raw.role==='main'&&ids.has(c.raw.oracleId)).sort((x,y)=>x.name.localeCompare(y.name));
    const leaders=rampLabel(r);
    const label=`${plural(r.matches,'matching spell')} in the library`;
    if(!r.matches)return `<small class="da-commander-fit">${esc(leaders)}</small>`;
    const odds=r.leaders.length?'The commander is available from the command zone.':
      `Given this source, the chance of seeing a matching spell by turn seven is ${(r.coverage*100).toFixed(1)}%.`;
    return `<small class="da-commander-fit">${esc(leaders)}</small>
      <details class="da-ramp-matches"><summary>${label}</summary>
        <small>${odds}</small>
        <ul>${join(matches,c=>`<li>${esc(c.name)}${c.raw.quantity>1?' ×'+c.raw.quantity:''}</li>`)}</ul>
      </details>`;
  }
  function payoffEvidence(effect,showSource=true){
    if(!effect)return '';
    const fee=effect.payment?` Pay {${effect.payment}} for this trigger.`:'';
    return `<small class="da-effect">${rulesText(effect.description+fee)}</small>`+
      (showSource?join(effect.sources,s=>`<small class="da-commander-fit">${esc(s.name)} ${rulesText(s.detail)}</small>`):'');
  }
  function recoveryEvidence(engine,compact=false){
    const r=engine?.recovery;
    if(!r)return '';
    const scope=r.scope==='each player'?'Each player can get cards back.':
      r.scope==='all'?'Can use all graveyards.':r.scope==='a'?'Can use any graveyard.':'Uses your graveyard.';
    const limit=r.maximum!=null?' · Mana value ≤ '+r.maximum:r.powerLimit!=null?' · Power ≤ '+r.powerLimit:'';
    const kind=(r.qualifier?r.qualifier+' ':'')+r.kinds.join(' or ');
    const timing=esc((r.face?r.face+' · ':'')+r.timing+limit);
    const title=plural(r.matches,'matching nonland card');
    const percent=x=>(100*x).toFixed(1)+'%';
    const context=`<small class="da-effect">${timing} · ${r.mass?'Mass return · ':''}${esc(kind)}</small>`;
    if(!r.matches)return context+'<small class="da-effect">No matching nonland cards in your library.</small>';
    const setup=r.access==null?'':r.access>0?
      `<small class="da-effect">By turn seven with this in your opening hand</small>
       <small class="da-effect">Land mana and a matching card · <b>${percent(r.access)}</b></small>`:
      '<small class="da-effect">With land drops alone, the normal cost or delay puts this beyond turn seven.</small>';
    const discard=r.discard>0?`<small class="da-commander-fit">Also able to discard it earlier · <b>${percent(r.discard)}</b></small>
       <small class="da-effect">Discard options · ${esc(r.outlets.join(' · '))}</small>`:
       r.access>0?'<small class="da-effect">You still need a way to get the card into the graveyard.</small>':'';
    if(compact)return context+`<small class="da-effect">${title}. ${scope}</small>`+setup+discard;
    const ids=new Set(r.targets);
    const matches=a.all.filter(c=>c.raw.role==='main'&&ids.has(c.raw.oracleId)).sort((x,y)=>x.name.localeCompare(y.name));
    return context+`<details class="da-ramp-matches"><summary>${title}</summary>
      <small class="da-effect">${scope} Only your library is counted. Returning a card to play skips cast triggers.</small>
      ${setup}${discard}
      <ul>${join(matches,c=>`<li>${esc(c.name)}${c.raw.quantity>1?' ×'+c.raw.quantity:''}</li>`)}</ul>
    </details>`;
  }
  function sagaEvidence(engine){
    if(!engine)return '';
    const text={blink:'Attack to blink a Saga. It returns at the next end step.',
      copy:'Hit a player to copy a nonlegendary Saga.',
      harness:`Pay ${engine.fee} mana and tap to harness it, then blink a Saga at your end step.`};
    return `<small class="da-effect">${esc(text[engine.kind])}</small>
      <small class="da-commander-fit">${(100*engine.chance).toFixed(1)}% setup by turn seven without the commander</small>`;
  }
  function faceDetails(face){
    if(!face)return '';
    return `<small class="da-effect">${rulesText(face.condition)}${face.cost?' Cast the copy for '+rulesText(face.cost)+'.':''}</small>`;
  }
  function damageEvidence(r,compact=false,inTiming=false){
    if(!r)return '';
    const count=r.sources.length;
    const support=r.kind==='boast'?'creatures or artifacts with mana value '+r.minimum+' or more':
      r.kind==='spell'?'instant or sorcery spells':r.kind==='grave'?'possible ways to return creatures':
      'creatures with printed power '+r.minimum+' or more';
    const threshold=['boast','sweep','enter'].includes(r.kind)?' The estimate checks for at least 5 damage.':'';
    const payment=r.chances?`<small>By turn seven · ${(100*r.bySeven).toFixed(1)}% to draw and pay for both cards.${threshold}</small>`:'';
    const detail=r.units?`<small class="da-commander-fit">If you draw this card by turn seven · ${(100*r.access).toFixed(1)}% setup · ${r.units.toFixed(3)} payoff units</small>`:
      r.accounted?'<small>Already counted as a threat.</small>':'<small>No extra payoff credit without a fully priced setup.</small>';
    const list=count&&!compact?`<details class="da-evidence"><summary>${count} ${esc(support)}</summary>
      <p>${esc(r.sources.join(' · '))}</p></details>`:'';
    return `${inTiming?'':`<small class="da-effect">${esc(r.label)}</small>`}${compact?'':`<small>${rulesText(r.rule)}</small>`}${payment}${detail}${list}`;
  }
  function removalEvidence(r){
    if(!r)return '';
    const parts=[];
    if(r.kind==='optional')parts.push('Excluded from removal');
    else if(r.kind==='land')parts.push(r.fee+' land'+(r.fee===1?'':'s')+' in play');
    else if(r.price!=null){
      if(r.kind==='morph')parts.push(r.price+' face down + '+r.fee+' to turn face up');
      else if(r.kind==='activation')parts.push(r.price+' to cast + '+r.fee+' to activate');
      else if(r.kind==='condition'||r.kind==='loyalty')parts.push(r.price+' to cast');
      else parts.push(r.price+' mana');
    }
    if(r.x)parts.push('X = 1');
    if(r.first!=null)parts.push('Mana by turn '+r.first+' with one land per turn');
    if(r.wait)parts.push('Must untap first');
    if(r.land_only)parts.push('Targets lands only');
    else if(r.limited)parts.push('Cannot hit creatures');
    if(r.note)parts.push(r.note);
    return `<small class="da-effect">${rulesText(r.rule)}</small><small>${esc(parts.join(' · '))}</small>`;
  }
  function drawEvidence(data){
    if(!data?.cards)return '';
    const entries=Object.entries(data.cards).map(([id,entry])=>{
      const card=a.all.find(c=>c.raw.oracleId===id);
      return card?{card,entry}:null;
    }).filter(Boolean).sort((x,y)=>y.entry.byFive-x.entry.byFive);
    if(!entries.length)return '';
    const pct=x=>(100*x).toFixed(1)+'%';
    return `<details class="da-evidence da-clock da-repeat-draw">
      <summary>Repeatable draw · ${data.extra.toFixed(2)} extra cards per start</summary>
      <p>We test two rounds with three opponents. A card must be available and affordable by turn five to work for both rounds. A turn-six play gets one round. The first card drawn replaces the engine and earns no extra credit.</p>
      <p><b>One spell each · ${data.quiet.toFixed(2)} extra cards per start.</b> Two opponents cast noncreature spells and one casts a creature. Each opponent can pay one mana to prevent a draw.</p>
      <p><b>Two spells each · ${data.busy.toFixed(2)} extra cards per start.</b> Each opponent casts a creature and a noncreature spell, with no mana left for taxes. One opponent draws a second card.</p>
      <div class="da-clock-scroll" tabindex="0"><table aria-label="Repeatable draw access and two-round output">
      <thead><tr><th scope="col">Engine</th><th scope="col">Ready by turn 5</th><th scope="col">Ready by turn 6</th><th scope="col">One spell each</th><th scope="col">Two spells each</th></tr></thead>
      <tbody>${join(entries,({card,entry:r})=>`<tr><th scope="row">${esc(card.name)}</th><td>${pct(r.byFive)}</td><td>${pct(r.bySix)}</td><td>${r.quiet}</td><td>${r.busy}</td></tr>`)}</tbody>
      </table></div>
      <p>The last two columns show total draws if the card stays in play for both rounds. The score takes the best single engine available in each of ${data.trials.toLocaleString()} starts, then averages the two scenarios equally. These scenarios are examples, not predicted opponents.</p>
      ${join(entries,({card,entry:r})=>`<p><b>${esc(card.name)}</b> · ${esc(r.trigger)}${r.tax?' · Opponent can pay '+r.tax+' to prevent each draw':''}${r.upkeep?' · With '+r.upkeep+' mana for upkeep, both rounds are possible in '+pct(r.repeat)+' of starts':''}${r.tap?' · Assumes it can untap. Life costs still apply.':''}</p>`)}
    </details>`;
  }
  function boardRecoveryEvidence(data){
    if(!data?.cards)return '';
    const rows=Object.entries(data.cards).map(([id,r])=>({card:a.known.find(c=>c.raw.oracleId===id),r}))
      .filter(x=>x.card).sort((a,b)=>Number(a.r.shared)-Number(b.r.shared)||b.r.seven-a.r.seven||a.card.name.localeCompare(b.card.name));
    if(!rows.length)return '';
    const odds=x=>x>0&&x<.001?'&lt;0.1%':(100*x).toFixed(1)+'%';
    return `<details class="da-evidence da-clock da-rebuild">
      <summary>Can you get a creature back after a board wipe?</summary>
      <p>Suppose all creatures are destroyed after turn five. In ${odds(data.lost)} of ${data.trials.toLocaleString()} starts, you lost a creature from the library. In <b>${odds(data.six)} of all starts</b> you could get at least one back by turn six, rising to <b>${odds(data.seven)} by turn seven</b>.</p>
      ${rows.some(x=>x.r.shared)?`<p>Effects that also rebuild opposing boards worked in ${odds(data.shared)} of starts. They are shown separately and earn no extra replay credit here.</p>`:''}
      <div class="da-clock-scroll" tabindex="0"><table aria-label="Recovery after a board wipe">
      <thead><tr><th scope="col">Card</th><th scope="col">How it returns a creature</th><th scope="col">By turn 6</th><th scope="col">By turn 7</th></tr></thead>
      <tbody>${join(rows,({card,r})=>`<tr><th scope="row">${esc(card.name)}</th><td>${esc(r.method)}${r.credited&&!r.shared?'<br><small>Already counted in another role</small>':''}</td><td>${odds(r.six)}</td><td>${odds(r.seven)}</td></tr>`)}</tbody>
      </table></div>
      <p>Each start counts once. After excluding starts already covered by another role, ${odds(data.new)} have an additional recovery option by turn seven. The two turns average ${data.units.toFixed(2)} equivalent replay slots.${data.replaced?' This replaces full credit for '+data.replaced+' self-return '+(data.replaced===1?'card.':'cards.'):''}</p>
      <p>Uses land mana and up to one creature cast per turn before the wipe. A return to hand still needs mana to recast. Assumes enough life to pay life costs. Excludes commanders, tokens, extra draws, earlier milling, exile and opposing responses.</p>
    </details>`;
  }
  function defenseEvidence(data){
    if(!data?.windows?.length)return '';
    const odds=x=>x>0&&x<.001?'&lt;0.1%':(100*x).toFixed(x===0?0:1)+'%';
    return `<details class="da-evidence da-clock da-defense">
      <summary>Can you cast and protect your commander?</summary>
      <p>Each percentage is the share of ${data.trials.toLocaleString()} starts that can cast the commander and use a dedicated save on that turn. Each column tests a different removal spell.</p>
      <div class="da-clock-scroll" tabindex="0"><table aria-label="Cast and protect the commander">
      <thead><tr><th scope="col">Commander</th><th scope="col">Turn</th><th scope="col">Destroy · black</th><th scope="col">Exile · white</th><th scope="col">Destroy all</th></tr></thead>
      <tbody>${join(data.windows,w=>`<tr><th scope="row">${esc(w.leader)}</th><td>${w.turn}</td>${join(['destroy','exile','sweep'],key=>`<td style="--fill:${100*w[key]}%">${odds(w[key])}</td>`)}</tr>`)}</tbody>
      </table></div>
      <p>We test Murder, Swords to Plowshares and Wrath of God equally. A start counts once per test, even with several saves. Equipment helps only after equip resolves. We give equal weight to removal before and after that point.</p>
      <p>Across these turns and commanders, this covers ${data.units.toFixed(2)} equivalent answer slots. ${data.cheap.toFixed(2)} slots need at most two mana left over. These are tests of this deck’s mana and draws. They do not predict opponents’ cards.</p>
    </details>`;
  }
  function guardEvidence(guard){
    if(!guard)return '';
    const timing=guard.mode==='hand'?(guard.fee?`Hold up ${guard.fee} mana`:'Free after the commander resolves'):
      `Pay ${guard.setup} mana on an earlier turn, then ${guard.fee} to ${guard.mode==='equip'?'equip and use':'activate'}`;
    return `<small class="da-effect">${esc(guard.benefit)} · ${timing}</small>`+
      join(Object.entries(guard.targets),([name,stops])=>`<small class="da-effect">${esc(name)} · ${esc(stops.join(' · '))}</small>`);
  }
  function showScoreCards(index){
    const s=providerData(), [key,label]=axes[index]||[];
    if(provider!=='local'||!s?.evidence||!proofGroups[key])return;
    const rows=a.all.map(c=>{
      const id=c.raw.oracleId;
      const action=['interaction','resilience'].includes(key)&&s.responses?.[id];
      const answer=key==='interaction'&&s.removalActions?.[id];
      const guard=key==='interaction'&&s.commanderDefense?.cards?.[id];
      const ramp=key==='speed'&&s.rampSources?.[id];
      const damage=key==='winCondition'&&s.damageRoutes?.[id];
      const effect=key==='winCondition'&&s.payoffEffects?.[id];
      const windowInfo=key==='winCondition'&&s.finishWindows?.[id];
      const batches=key==='winCondition'&&s.tokenBatches?.[id];
      const lands=key==='winCondition'&&s.manaBase?.landTriggers?.[id];
      const saga=key==='winCondition'&&s.sagaEngines?.[id];
      const engine=(key==='speed'&&s.evidence.casting?.includes(id)||key==='resilience'&&s.engines?.[id]?.recovery)
        ?s.engines?.[id]:null;
      const uses=Object.entries(proofGroups[key]).filter(([name])=>s.evidence[name]?.includes(id)&&
        !(engine&&['casting','recur'].includes(name))&&!(answer&&name==='spot')&&
        !(action&&['stack','otherStack','broadCounter','abilityCounter'].includes(name))).map(([,name])=>name);
      if(action){
        uses.push(action.label);
        if(action.method==='counter'&&s.evidence.abilityCounter?.includes(id))uses.push('Also counters abilities');
      }
      const fit=s.commanderSupport?.[id];
      if(answer)uses.push(answer.label);
      if(guard)uses.push('Commander protection');
      if(engine)uses.push(...engine.labels);
      if(effect&&!uses.length)uses.push('Payoff');
      if(damage&&!uses.length)uses.push(damage.chances?'Damage setup':'Conditional damage');
      if(!uses.length&&fit&&['consistency','winCondition'].includes(key))uses.push('Commander support');
      return {c,uses,guard,answer,damage,lands,unit:guard?null:lands?.coverage??answer?.weight??windowInfo?.weight??action?.weight??ramp?.weight??(key==='speed'?engine?.weight:null)??s.roleWeights?.[id],fit,action,ramp,effect,engine,batches,saga,windowInfo};
    }).filter(row=>row.uses.length).sort((a,b)=>Number(!!b.effect)-Number(!!a.effect)||(b.unit??0)-(a.unit??0)||a.c.name.localeCompare(b.c.name));
    const blurb=key==='resilience'?'These are the direct recovery roles. Early draw, tutors, library setup and commander cost also affect the rating. ':'';
    const support=['consistency','winCondition'].includes(key)&&s.effectiveSupport>0?
      note(`Commander support accounts for ${s.effectiveSupport.toFixed(2)} effective cards after mana costs. The stronger of commander support and other matched themes contributes to this rating. Each slot counts once toward commander support.`):'';
    const later=a.all.filter(c=>s.conditionalFaces?.[c.raw.oracleId]?.axes.includes(key));
    const setup=later.length?`<details class="da-evidence da-later">
      <summary>Effects that need setup · ${later.length}</summary>
      <p>These effects become available later. The score uses the front face for immediate roles.</p>
      ${join(later,c=>{
        const next=s.conditionalFaces[c.raw.oracleId], faces=c.raw.faces_json;
        return `<div><b>${esc(faces?.[0]?.face_name||c.name)}</b> → ${esc(next.name)}
          ${faceDetails(next)}
          <small>${rulesText((faces?.[1]?.oracle_text||'').replace(/\s*\([^()]*\)/g,'').trim())}</small></div>`;
      })}</details>`:'';
    const drawRows=rows.filter(row=>row.effect?.sources?.length);
    const source=drawRows[0]?.effect.sources[0];
    const shared=drawRows.length>1&&drawRows.every(({effect})=>effect.sources.length===1&&
      effect.sources[0].name===source.name&&effect.sources[0].detail===source.detail);
    const slots=(list,showSource=true)=>join(list,({c,uses,unit,fit,action,ramp,effect,engine,batches,saga,windowInfo,answer,damage,guard,lands})=>`<div class="match da-slot"><span>${c.land?'—':c.raw.edhrec_rank>0?'#'+Number(c.raw.edhrec_rank).toLocaleString():'Unknown'}</span>
        <div><b>${esc(c.name)}</b>${(action||answer)&&c.raw.faces_json?.length>1?responseFace(c.raw,action||answer):''}<small>${esc(uses.join(' · '))}</small>${removalEvidence(answer)}${guardEvidence(guard)}
        ${ramp?rampEvidence(ramp):''}${payoffEvidence(effect,showSource)}${damageEvidence(damage)}${recoveryEvidence(engine)}${sagaEvidence(saga)}
        ${windowInfo?`<small class="da-effect">${esc(windowInfo.label)} · ${rulesText(windowInfo.rule)}</small>
          <small>${windowInfo.early?'This card also contributes to early pressure.':'The early pressure calculation excludes this card.'}</small>`:''}
        ${lands?`<small class="da-effect da-land-names">Needs ${lands.needed} different land names · ${lands.names} modeled.
          With this land played first, the token trigger was available by turn 6 in ${pct(lands.bySix)}, by turn 7 in ${pct(lands.bySeven)}, by turn 8 in ${pct(lands.byEight)} and by turn 9 in ${pct(lands.byNine)} of ${lands.trials.toLocaleString()} deals.
          The role weight is the average of these chances, allowing a turn before attacking.
          Average qualifying entries by turn 9 · ${lands.entries.toFixed(2)}, including ${lands.fromSearch.toFixed(2)} from search targets.
          Tests natural draws, fetches, bounce lands and up to one paid extra land or graveyard permission.</small>`:''}
        ${batches?join(batches,row=>`<small class="da-effect">${esc(row)}</small>`):''}
        ${fit&&!effect?`<small class="da-commander-fit">${esc(fit.reasons.join(' · '))}${!action&&!answer&&!ramp&&unit-fit.base>.0005?' · '+fit.base.toFixed(3)+'× → '+unit.toFixed(3)+'×':''}</small>`:''}</div><span>${(c.land&&!answer&&!lands)||(damage&&!damage.accounted&&!damage.units)||!Number.isFinite(unit)?'—':unit.toFixed(3)+'×'}</span></div>`);
    let body;
    if(rows.some(r=>r.saga)&&!shared){
      const other=rows.filter(r=>!r.saga);
      body='<div class="da-draw-group"><b>Chapter I without the commander</b></div>'+
        slots(rows.filter(r=>r.saga))+(other.length?'<div class="da-draw-group"><b>Other cards</b></div>'+slots(other):'');
    }else if(shared){
      const other=rows.filter(row=>!row.effect?.sources?.length);
      body=`<div class="da-draw-group"><b>${plural(drawRows.length,'draw payoff')}</b> · ${esc(source.name)} ${rulesText(source.detail)}</div>`+
        slots(drawRows,false)+(other.length?'<div class="da-draw-group"><b>Other cards</b></div>'+slots(other):'');
    }else body=slots(rows);
    show(label+' · '+s[key].toFixed(2)+' / 10',
      note(esc(s.details[key]))+(key==='interaction'?defenseEvidence(s.commanderDefense):'')+(key==='consistency'?drawEvidence(s.manaBase?.drawWindows):'')+(['consistency','resilience'].includes(key)?boardRecoveryEvidence(s.boardRecovery):'')+setup+support+note(blurb+'Role weights use mana cost and global EDHREC rank. A match with your commander can offset a low rank. The weights apply to individual roles before the final calculation.')+
      note(commanderInclusion()+' · Choose a tag to see Inclusion and Lift. These live statistics are outside the local score.')+
      '<div class="da-slot-head"><span>EDHREC rank</span><span>Card and roles</span><span>Role weight</span></div>'+
      (body||note('No matching cards found.'))+
      '<details class="da-evidence da-factors"><summary>How this rating adds up</summary>'+
      note('EDHREC ranks up through 100, 500, 1,500 and 4,000 earn 4, 3, 2 and 1 points. Ranks beyond 4,000 earn zero. Missing rank is neutral. Base weight = (6 + points) ÷ 8 × √(3 ÷ (1 + adjusted mana value)). Conditional free spells average both costs. For matching cards, estimated access by turn seven offsets that share of the gap to neutral. Some matches also need an earlier attack setup or a second card. The odds cover your draws and mana. Opponents can still prevent the effect. Structural terms such as the curve use actual card counts.')+
      (rows.some(r=>r.saga)?note('Backup Saga effects contribute to Win condition based on the chance of drawing and affording a compatible Saga given the support card by turn seven. Each slot counts once. The listed setup percentages include finding the support card too.'):'')+
      (rows.some(r=>r.batches)?note('Token production counts a card once. The amounts follow the printed events, assuming normal chapter progression. Later triggers, rewinds, token multipliers and combat damage are separate.'):'')+
      (key==='speed'&&rows.some(r=>r.engine)?note('Copies and free casts count once per slot. For a reanimation effect with known timing, the weight is the chance of drawing a matching nonland card and having enough land mana by turn seven, given the effect in your opening hand. The separate discard estimate does not add points.'):'')+
      (key==='speed'?note('A restricted mana source or discount counts toward the spells it can help cast. The ramp weight uses the chance of seeing a match by turn seven. A matching commander gives full credit. Mana estimates allow one separate source and assume the right colors.'):'')+
      join(s.components?.[key]||[],([name,points])=>`<div class="da-factor"><span>${esc(name)}</span><b>${points.toFixed(4)}</b></div>`)+
      `<div class="da-factor"><b>${label}</b><b>${s[key].toFixed(2)}</b></div></details>`);
  }
  function profile(){
    const s=providerData();
    const title=heading('chart-line',providerName()+' profile',tab==='power'?'<small>Provider scores</small>':link('Compare','power'));
    if(!s)return wideOverview()?colorAccess():curve();
    if(provider==='scrycheck')return `<section class="metric">${title}${scryNumbers(s)}${summaryPlan()}</section>`;
    if(provider==='edh')return `<section class="metric">${title}${edhNumbers(s)}${summaryPlan()}</section>`;
    const vals=axes.map(([key])=>s[key]);
    if (!vals.every(Number.isFinite))return wideOverview()?colorAccess():curve();
    const selected=axes[axis];
    const compare=provider==='local' && tab==='power' && axes.every(([k])=>Number.isFinite(d.providers.arcmind?.[k]));
    const ref=d.providers.arcmind;
    return `<section class="metric da-profile">${title}<div class="da-radar-body">${radar(vals)}
      <div class="da-axes${compare?' da-dual':''}">${compare?'<div class="da-dual-head"><span>Deckadence</span><span>ArcMind</span></div>':''}${join(axes,([key,label],i)=>`<button class="plain" data-axis="${i}" aria-pressed="${axis===i}">${label}
        <span class="da-track"><i style="width:${10*s[key]}%"></i></span><b>${s[key].toFixed(1)}</b>${compare?`<b class="da-ref">${ref[key].toFixed(1)}</b>`:''}</button>`)}</div></div>
      <div class="axis-caption"><span><b>${selected[1]}</b> ${esc(provider==='local'?s.details?.[selected[0]]||selected[2]:selected[2])}</span>
        ${provider==='local'&&s.evidence?`<button class="plain text" data-score-cards="${axis}">See cards ${icon('chevron-right')}</button>`:selected[3]?`<button class="plain text" data-role="${roles.findIndex(([r])=>r===selected[3])}">${selected[3]} ${icon('chevron-right')}</button>`:''}</div></section>`;
  }

  function summaryPlan(){
    return d.plan?`<p class="da-note">${esc(d.plan)}</p>`:'';
  }
  function play(){
    if(!a.leaders.length&&!d.plan)return '';
    const cards=pattern?.cards||a.leaders;
    const title=pattern?.title||(d.plan?'Deck strategy':'Command zone');
    const label=pattern?'<small>Sample play pattern</small>':'';
    return `<section class="metric da-play">${heading('link',esc(title),label)}
      <div class="da-play-row">${join(cards,c=>`<button data-inspect="${c.id}" class="plain">${thumb(c)}<span>${esc(c.name.split(' // ')[0])}</span></button>`)}</div>
      ${pattern?`<p class="da-note">${esc(pattern.play)}</p>`:d.plan?'':join(cards,c=>oracleRules(c,'da-note'))}
      ${pattern?.finish?`<p class="da-win"><strong>${icon('trophy')} How it wins</strong> ${esc(pattern.finish)}</p>`:''}
      ${d.isCommander&&tab!=='wins'?link('Deck Strategy','wins'):''}
      ${d.plan&&pattern?`<details><summary>Saved strategy</summary>${summaryPlan()}</details>`:summaryPlan()}</section>`;
  }
  const named=i=>game.cards[i];
  const pendingPlay=()=>game.turn>game.rows.length?plays()[game.turn-1]:null;
  const hasPlay=row=>row&&(row.land!=null||row.cast.length>0);
  const handActions=()=>`<div class="oh-controls">
    <button class="tiny plain" data-oh="prev" ${history.length?"":"disabled"} aria-label="Previous sample hand" title="Previous sample hand">${icon('chevron-left')}</button>
    <button data-oh="next" class="plain text">${icon('shuffle')} ${inHand?'New hand':'Draw again'}</button>
    ${inHand?'':`<button class="tiny plain oh-expand" aria-label="Expand opening hand" title="Expand opening hand" data-oh="expand">${icon('expand')}</button>`}
  </div>`;
  const handFacts=()=>{
    const n=hand.filter(c=>c.land).length, missing=hand.filter(c=>c.raw.unknown).length;
    const {summary,colors,commanderTurn}=currentPlan();
    return `<div class="oh-facts">${game.kept?`<b>Hand · ${hand.length}</b>`:''}<span>${plural(n,'land')}</span><span>${plural(hand.length-n-missing,'spell')}</span>
      ${missing?`<span>${missing} unknown</span>`:''}${colors?`<i></i>${mana(colors)}`:''}
      ${summary&&(!game.kept||game.turn<=5)?`<span class="${commanderTurn?'oh-ready':'oh-wait'}">${rulesText(summary)}</span>`:''}</div>`;
  };
  function practiceControls(){
    const {mode,seat,kept,mulligans,due,selected,opening,left,turn,firstDraw}=game;
    const count=opening.length-due;
    const free=mode==='multiplayer'&&!mulligans;
    const multiplayer=mode==='multiplayer';
    const pending=hasPlay(pendingPlay());
    const last=named(game.steps[turn]);
    const next=pending?'Play & draw':'Draw next card';
    const bottom=due?`<span class="oh-prompt">Choose ${plural(due,'card')} to put on the bottom in draw order · ${selected.length}/${due}</span>`:'';
    const options=d.isCommander?'':`<div class="oh-options">
        ${kept||mulligans?`<span>${multiplayer?'Multiplayer':'Two players'}</span>`:`<select id="oh-mode" aria-label="Game type"><option value="multiplayer" ${multiplayer?'selected':''}>Multiplayer</option><option value="duel" ${!multiplayer?'selected':''}>Two players</option></select>`}
        <div class="scorers" role="group" aria-label="Starting position">
          ${join(['Play','Draw'],(label,i)=>`<button data-oh="seat" data-num="${i}" aria-pressed="${seat===label.toLowerCase()}" ${game.canUndo?'disabled':''} title="Go ${i?'second':'first'}">${label}</button>`)}
        </div>
        <span>${seat==='play'?'1st':'2nd'} · First draw T${firstDraw}</span>
      </div>`;
    return `<div class="oh-practice">
      ${options}
      <span aria-live="polite">${kept&&turn?`<b>Turn ${turn}</b> · `:''}${kept?'Kept '+opening.length+' · ':''}${plural(mulligans,'mulligan')} · ${left} in library</span>
      ${last?`<button class="plain text oh-latest" data-inspect="${last.id}">T${turn} draw · ${esc(last.name)}</button>`:''}
      ${bottom}
      <div class="oh-buttons">${kept?
        `${game.canUndo?`<button class="plain text" data-oh="undo">${icon('rotate-left')} Undo</button>`:''}
         ${pending?`<button class="plain text" data-oh="pass" title="Skip this turn’s suggested plays">Pass</button>
          <button data-oh="play-turn">Play T${turn}</button>`:''}
         <button class="primary" data-oh="draw-card" ${left?'':'disabled'}>${icon('plus')} ${next}${left?' · T'+(turn+1):''}</button>`:
        `${game.canMulligan?`<button data-oh="mulligan">${icon('rotate')} ${free?'Free mulligan':'Mulligan to '+(count-1)}</button>`:''}
         <button class="primary" data-oh="keep" ${selected.length===due?'':'disabled'}>${icon('check')} Keep ${count}</button>`}
      </div></div>`;
  }
  function spread(){
    const {land,cast}=plays()[activeTurn-1];
    const interactive=inHand&&game.kept;
    const cardButton=(i,area)=>{
      const c=named(i),commander=game.commanders.includes(i);
      const selectedTurn=inHand&&!game.due&&(!game.kept||game.turn<=5);
      const chosen=selectedTurn&&(i===land||cast.includes(i));
      const bottom=inHand&&game.due&&area==='held';
      const order=game.selected.indexOf(i);
      const drawn=area==='held'&&game.drawn[i];
      const time=drawn||(['field','grave'].includes(area)&&game.arrived[i]);
      const label=esc(c.name)+(commander?' (Commander)':'');
      const action=bottom?`data-oh="bottom" data-num="${i}" aria-pressed="${order>=0}"`:
        interactive?`data-slot="${i}" data-area="${area}" draggable="true"`:`data-inspect="${c.id}"`;
      const hint=bottom?(order>=0?'Unselect ':'Bottom '):'Inspect ';
      const help=interactive&&session.canMove(i,'play')?' · Double-click to play':'';
      return `<button class="plain oh-card ${area==='command'?'oh-commander':''} ${chosen?'oh-marked':''} ${drawn&&drawn===game.turn?'oh-new':''}" ${action} title="${hint}${label}${help}" aria-label="${hint}${label}${help}">
        ${bottom&&order>=0?`<span class="oh-order">${order+1}</span>`:''}
        <span class="oh-print">${art(c,true)}<span class="oh-glass">${icon('magnifying-glass-plus')}</span></span>
        ${inHand?`<span class="oh-caption">${time?'T'+time+' · ':''}${chosen?icon('check')+' ':''}${esc(c.name)}</span>`:''}
      </button>`;
    };
    const showCards=area=>join(game[area],i=>cardButton(i,area));
    if(!inHand)return `<div class="oh-spread" aria-label="Current hand">${showCards('held')}</div>`;
    const zone=a.leaders.length?`<span class="oh-divider" role="separator" aria-orientation="vertical" aria-label="Command zone"></span>
      <div class="oh-command" data-drop="command" role="group" aria-label="Command zone">
        ${showCards('command')||`<span class="oh-empty">${icon('crown')} Command zone</span>`}
      </div>`:'';
    const top=`<div class="oh-spread ${zone?'has-zone':''}" style="--leaders:${a.leaders.length};--hand-size:${Math.max(7,Math.min(game.held.length,9))}">
      <div class="oh-held" data-drop="held" role="group" aria-label="Hand">${showCards('held')||'<span class="oh-empty">Hand</span>'}</div>${zone}</div>`;
    if(!interactive)return top;
    const lane=(area,title,glyph,empty,action,label)=>`<section class="oh-lane" aria-label="${title}" data-drop="${area}">
      <div class="oh-lane-head"><h3>${icon(glyph)} ${title} <span class="amount">${game[area].length}</span></h3>
        ${game.turn&&game.left?`<button class="plain text" data-oh="${action}" title="${action==='mill'?'Move the top card to your graveyard':'Draw an extra card this turn'}">${label}</button>`:''}</div>
      <div class="oh-strip">${showCards(area)||`<span class="oh-empty">${empty}</span>`}</div>
    </section>`;
    return top+`<div class="oh-table">
      ${lane('field','Battlefield','layer-group','Drag here or double-click a card to play','extra','Draw 1')}
      ${lane('grave','Graveyard','skull','Drop to discard or sacrifice','mill','Mill 1')}
    </div>`;
  }
  function handPanel(){
    if(!game.kept&&!hand.length&&!game.left)return `<section class="metric oh-hand">${heading('hand','Opening hand')}<p class="da-note">Add cards to practice an opening hand.</p></section>`;
    return `<section class="metric da-hand oh-hand">
      ${heading('hand','Opening hand',handActions())}
      <div class="oh-compact">${smallHand()}</div>
      ${wideOverview()?`<div class="oh-wide">${spread()}</div>`:''}
      <div class="oh-bottom">${game.due?`<b>Choose ${game.due} to bottom</b>`:handFacts()}<button class="plain text da-link" data-oh="expand">${game.kept?'Draws · '+game.draws.length:'Mulligan & plays'} ${icon('chevron-right')}</button></div>
    </section>`;
  }
  function smallHand(){
    const cards=hand.slice(-8);
    return `<div class="da-fan" aria-label="Sample draw ${handIndex}">${join(cards,(c,i)=>`<button class="plain" data-inspect="${c.id}" title="${esc(c.name)}" aria-label="Inspect ${esc(c.name)}" style="--n:${i-(cards.length-1)/2};--lift:${(i-(cards.length-1)/2)**2}px">${art(c,true)}</button>`)}</div>`;
  }
  function pillCard(i){
    const c=named(i);
    const label=game.commanders.includes(i)?c.name.split(',')[0]+' (Commander)':c.name;
    return `<span class="oh-chip">${thumb(c)}<span>${esc(label)}</span></span>`;
  }
  const segmentOH=(values,value,kind)=>`<div class="scorers">${join(values,(v,i)=>`<button data-oh="${kind}" data-num="${i}" aria-pressed="${value===i}">${v}</button>`)}</div>`;
  function timeline(){
    const rows=plays(), active=rows[activeTurn-1];
    const turnDraw=named(game.steps[activeTurn]);
    const options=routes.length>1?segmentOH(routes.map(p=>p.label),route,'route'):'';
    const tip=rows.find(r=>r.offspring)?.description||rows[currentPlan().first].description;
    return `<section class="metric oh-turns">
      ${heading('route','Opening plays',inHand?options:`<button class="plain text da-link" data-oh="expand">Try this hand ${icon('chevron-right')}</button>`)}
      ${inHand?'<div class="oh-labels"><span>Turn</span><span>Land drop</span><span>Play</span><span>Spent</span></div>':''}
      <div class="oh-steps">${join(rows,({land,cast,title,spent},i)=>`<button data-oh="turn" data-num="${i+1}" class="plain oh-turn" aria-pressed="${inHand&&i+1===activeTurn}">
        <span class="oh-count">${i<game.rows.length?icon('check')+' ':''}T${i+1}</span>
        <span class="oh-land">${land!=null?pillCard(land):'<span class="oh-muted">No new land</span>'}</span>
        <span class="oh-action">${cast.length?cast.map(pillCard).join(icon('arrow-right')):`<span class="oh-muted">${esc(title)}</span>`}</span>
        ${inHand?`<span class="oh-cost">${spent==null?'Manual':spent+' mana'}</span>`:''}${icon('chevron-right')}</button>`)}</div>
      ${inHand?`<div class="oh-read" aria-live="polite"><h3>Turn ${activeTurn} <em>·</em> ${esc(active.title)}</h3>
        ${turnDraw?`<p>Draw · ${esc(turnDraw.name)}</p>`:''}
        <p>${rulesText(active.description)}</p></div>`:
        `<div class="oh-tactic">${icon('lightbulb')}<span>${rulesText(tip)}</span></div>`}
    </section>`;
  }
  function curveCards(){
    return curveScope==='Deck'?a.priced:hand.filter(c=>!c.land&&!c.raw.unknown&&c.mv!=null).map(c=>({...c,qty:1}));
  }
  function handCurve(){
    const deck=curveScope==='Deck', values=curveCards(), n=sum(values);
    const counts=buckets(values);
    const peak=Math.max(...counts.map(sum),1);
    const avg=deck?a.avg:n?(values.reduce((n,c)=>n+c.mv,0)/n).toFixed(2):'—';
    const includesLeader=deck&&a.leaders.some(c=>values.includes(c));
    return `<section class="metric oh-curve">
      ${heading('chart-column','Mana curve',segmentOH(['Deck','Hand'],deck?0:1,'scope'))}
      <div class="oh-mean"><b>${avg}</b> avg. mana value <span>·</span> ${plural(n,'spell')}${includesLeader?' incl. command zone':!deck?' in hand':''}</div>
      <div class="oh-bars" aria-label="Cards by mana value">${join(counts,(bucket,i)=>{
        const value=sum(bucket);
        const creatures=sum(bucket.filter(c=>c.types.includes('Creature')));
        return `<button class="plain oh-bar" data-oh="bucket" data-num="${i}" ${value?'':'disabled'} aria-label="Mana value ${bucketName(i)}, ${plural(value,'card')}">
          <span class="oh-track"><span class="oh-stack" style="height:${value/peak*100}%"><b>${value}</b>
          <span style="height:${value?creatures/value*100:0}%"></span></span></span><span class="oh-axis">${bucketName(i)}</span></button>`;
      })}</div>
      <div class="oh-legend"><span><i class="dot creatures"></i>Creatures</span><span><i class="dot spells"></i>Other spells</span>
      ${!inHand?link('Mana & draws','mana'):''}</div>
      ${inHand?oddsForHand():''}
    </section>`;
  }
  function oddsForHand(){
    const left=game.left, odds=session.odds();
    if(!left||!odds||game.due)return '';
    const {lands,chances}=odds;
    return `<div class="oh-odds"><h3>Chance of drawing another land</h3>
       <div>${join(chances,(chance,i)=>`<span>Next ${i?i+1+' draws':'draw'}<b>${pct(chance)}</b></span>`)}</div>
       <small>At least one land · ${plural(lands,'land')} left in ${plural(left,'card')}</small></div>`;
  }
  function glance(){
    const v=d.combos?.included[0];
    return `<section class="metric oh-glance">${heading('shield-halved','Power & bracket',link('Compare','power'))}
      <div class="oh-findings"><button data-detail="changes" class="plain">${icon('bolt')} Game Changers <b>${sum(a.changes)}</b>${icon('chevron-right')}</button>
      <button data-section="power" class="plain">${icon('puzzle-piece')} Combo matches <b>${d.combos?.identified?matchCount():'—'}</b>${icon('chevron-right')}</button></div>
      ${v?`<button class="oh-combo plain" data-combo="included" data-index="0"><span class="da-pair">${join(piecesOf(v).filter(Boolean).slice(0,2),thumb)}</span><span><b>${esc(v.pieces.map(p=>p.name).join(' + '))}</b>
      <small>${esc([comboLabel(v),v.results[0]].filter(Boolean).join(' · '))}</small></span>${icon('chevron-right')}</button>`:''}
      ${d.combos?`<p class="da-note">${icon('circle-info')} Combo matches come from Commander Spellbook.</p>`:''}</section>`;
  }
  const wideOverview=()=>tab==='overview'&&modal.classList.contains('wide');
  function overview(){
    if(!wideOverview())return `<div class="da-grid">${profile()}${handPanel()}${rolePanel(true)}${d.isCommander?changes():composition()}
      ${play()}${d.isCommander?composition():checks()}</div>`;
    return `<div class="da-grid oh-overview">${profile()}${handPanel()}${rolePanel(true)}
      ${hand.length&&!game.due?timeline():landOdds()}${handCurve()}${play()}${composition()}${d.isCommander?glance():checks()}</div>`;
  }
  function handPage(){
    const zone=a.leaders.length?`<span class="oh-zone">${icon('crown')} Command zone ${join(game.command,i=>`<span>${rulesText(named(i).manaCost)}</span>`)}</span>`:'';
    panel.innerHTML=`<div class="oh-desk">
      <div class="oh-top">
        <div><button class="plain text" data-oh="back">${icon('arrow-left')} Deck Analysis</button>
          <h2 id="oh-heading">Opening hand <span>${icon('angle-right')} ${esc(d.name||'Untitled deck')}</span></h2></div>
        <div class="oh-end"><span>Sample ${handIndex}</span>${handActions()}
        <button class="tiny plain" data-oh="back" aria-label="Restore opening hand" title="Restore opening hand">${icon('compress')}</button></div>
      </div>
      <section class="metric oh-seven">
        ${practiceControls()}
        <div class="oh-topline">${handFacts()}${zone}</div>
        ${spread()}
      </section>
      ${game.due?'':`<div class="oh-lower">${timeline()}${handCurve()}</div>
      <div class="oh-below">${icon('circle-info')} ${game.kept?'Play & draw follows the suggested line through turn five. Drag or double-click to play manually. Click a card for more moves.':'Keep your hand to start playing. Select a turn to preview the suggested cards.'}</div>`}
    </div>`;
  }
  function returnHand(){
    inHand=false;
    modal.classList.remove('oh-focus');
    modal.setAttribute('aria-labelledby','da-title');
    drawPage(tab,false);
    scroll.scrollTop=beforeScroll;
    (panel.querySelector(backTo)||panel.querySelector('[data-oh="expand"]'))?.focus({preventScroll:true});
  }
  let dragged=null,inspectTimer;
  function inspectSlot(i){
    const card=named(i);
    if(!inHand||!card)return;
    const actions={play:card.land?'Play land':'Cast spell',held:'Return to hand',field:'Put onto battlefield',
      grave:game.held.includes(i)?'Discard':'Move to graveyard',command:'Return to command zone'};
    const moves=join(Object.entries(actions).filter(([key])=>session.canMove(i,key)),([key,title])=>
      `<button class="${key==='play'?'primary':''}" data-move="${key}" data-slot="${i}">${title}</button>`);
    show(card.name,cardReading(card),`<div class="oh-moves">${moves}</div>`);
  }
  function moveCard(i,to){
    if(!inHand||!session.canMove(i,to))return;
    clearTimeout(inspectTimer);
    if(dialog.open)dialog.close();
    session.move(i,to);
    updateHand();
    const y=scroll.scrollTop;
    handPage();
    const moved=panel.querySelector(`[data-slot="${i}"]`);
    moved?.focus({preventScroll:true});
    moved?.scrollIntoView({block:'nearest',inline:'nearest'});
    scroll.scrollTop=y;
  }
  const areaTarget=(i,area)=>area==='field'&&!game.grave.includes(i)?'play':area;
  function clearDrag(){
    dragged=null;
    panel.querySelectorAll('.oh-dragging,.oh-target,.oh-over').forEach(el=>el.classList.remove('oh-dragging','oh-target','oh-over'));
  }
  panel.addEventListener('dragstart',e=>{
    const b=e.target.closest('.oh-card[data-slot]');
    if(!b)return;
    clearTimeout(inspectTimer);
    dragged=Number(b.dataset.slot);
    e.dataTransfer.effectAllowed='move';
    e.dataTransfer.setData('text/plain',named(dragged).name);
    b.classList.add('oh-dragging');
    panel.querySelectorAll('[data-drop]').forEach(el=>{
      if(session.canMove(dragged,areaTarget(dragged,el.dataset.drop)))el.classList.add('oh-target');
    });
  });
  panel.addEventListener('dragover',e=>{
    if(dragged==null)return;
    const zone=e.target.closest('.oh-target');
    panel.querySelectorAll('.oh-over').forEach(el=>{if(el!==zone)el.classList.remove('oh-over')});
    if(!zone)return;
    e.preventDefault();
    e.dataTransfer.dropEffect='move';
    zone.classList.add('oh-over');
  });
  panel.addEventListener('drop',e=>{
    if(dragged==null)return;
    e.preventDefault();
    const zone=e.target.closest('.oh-target'),i=dragged;
    clearDrag();
    if(zone)moveCard(i,areaTarget(i,zone.dataset.drop));
  });
  panel.addEventListener('dragend',clearDrag);
  panel.addEventListener('dblclick',e=>{
    const b=e.target.closest('.oh-card[data-slot]');
    if(!b)return;
    clearTimeout(inspectTimer);
    const i=Number(b.dataset.slot);
    if(session.canMove(i,'play'))moveCard(i,'play');
    else inspectSlot(i);
  });
  function expandHand(focus){
    beforeScroll=scroll.scrollTop;
    backTo=focus;
    inHand=true;
    modal.classList.add('oh-focus');
    modal.setAttribute('aria-labelledby','oh-heading');
  }
  function practice(seed,mulligan){
    draw(window.DeckAnalysisModel.opening.seededRandom(seed),mulligan);
    expandHand('[data-sim=practice]');
    handPage();
    scroll.scrollTop=0;
    $('[data-oh="back"]').focus({preventScroll:true});
  }
  function ohClick(b){
    const action=b.dataset.oh,n=Number(b.dataset.num);
    if(action==='back')return returnHand();
    if(action==='bucket'){
      const isDeck=curveScope==='Deck';
      const rows=buckets(curveCards())[n];
      return inspect((isDeck?'Deck':'Hand')+' · Mana value '+bucketName(n),rows);
    }
    let focus='[data-oh="'+action+'"]'+(Number.isFinite(n)?'[data-num="'+n+'"]':'');
    const starting=!inHand&&(action==='expand'||action==='turn');
    if(starting){
      expandHand(focus);
      focus='[data-oh="back"]';
    }
    if(action==='next')draw();
    if(action==='prev'&&history.length){
      session=history.pop();
      updateHand();
      handIndex--;
      if(!history.length)focus='[data-oh="next"]';
    }
    if(['seat','mulligan','bottom','keep','draw-card','play-turn','pass','extra','mill','undo'].includes(action)){
      if(action==='seat')session.changeSeat(n?'draw':'play');
      if(action==='mulligan')session.mulligan();
      if(action==='bottom')session.toggle(n);
      if(action==='keep')session.keep();
      if(action==='play-turn')session.playTurn(pendingPlay());
      if(action==='pass')session.playTurn(null);
      if(action==='draw-card')session.draw(pendingPlay());
      if(action==='extra'||action==='mill')session.effect(action==='mill');
      if(action==='undo')session.undo();
      updateHand();
      if(['keep','pass','play-turn'].includes(action))focus='[data-oh="draw-card"]';
      if(action==='mulligan'&&game.due)focus='[data-oh="bottom"]';
    }
    if(action==='scope')curveScope=n?'Hand':'Deck';
    if(action==='route'&&route!==n){
      route=n;
      activeTurn=currentPlan().decision+1;
    }
    if(action==='turn')activeTurn=n;
    const y=scroll.scrollTop;
    if(inHand)handPage();else drawPage(tab,false);
    (panel.querySelector(focus+':enabled')||panel.querySelector('[data-oh="next"]'))?.focus({preventScroll:true});
    if(action==='draw-card'||action==='extra'){
      const held=$('.oh-held');
      if(held)held.scrollLeft=held.scrollWidth;
    }
    const field=$('[data-drop="field"] .oh-strip');
    if(field)field.scrollLeft=field.scrollWidth;
    scroll.scrollTop=starting?0:y;
    if(action==='turn'&&!starting&&innerWidth<850) $('.oh-read')?.scrollIntoView({block:'nearest'});
  }
  function landOdds(){
    const lib=library(),n=lib.length,k=lib.filter(c=>c.land).length,r=Math.min(seen,n);
    const title=heading('dice','Land distribution',`<div class="scorers">${join([7,10,12],v=>`<button data-seen="${v}" aria-pressed="${seen===v}">${v} cards</button>`)}</div>`);
    if(libraryUnknown()||!n)return `<section class="metric da-odds">${heading('dice','Land distribution')}<p class="da-note">${libraryUnknown()?'Identify the remaining cards to calculate land odds.':'Add cards to preview land odds.'}</p>${link('See deck data','data')}</section>`;
    const odds=probabilities(n,k,r);
    const low=seen===7?2:3, high=seen===7?4:5;
    const middle=odds.slice(low,high+1).reduce((a,b)=>a+b,0);
    const groups=[['0–'+(low-1),odds.slice(0,low)],[low+'–'+high,odds.slice(low,high+1)],[(high+1)+'+',odds.slice(high+1)]];
    const peak=Math.max(...odds);
    return `<section class="metric da-odds">${title}
      <p><strong>${pct(middle)}</strong> chance of ${low}–${high} lands in ${r} cards</p>
      <div class="odds-chart">${join(odds,(v,i)=>`<span title="${i} lands · ${pct(v)}"><i class="${i>=low&&i<=high?'mid':''}" style="height:${v/peak*82}%"><b>${v>=.01?Math.round(v*100)+'%':''}</b></i><em>${i}</em></span>`)}</div>
      <div class="da-math">${join(groups,([range,values])=>`<span>${range} lands<b>${pct(values.reduce((x,y)=>x+y,0))}</b></span>`)}</div>
      <p class="da-note">${k} lands in a ${n}-card library. Draws without replacement, before mulligans. ${a.leaders.length?'Command zone cards are excluded.':''}</p></section>`;
  }
  function colorAccess(){
    const values=[...'WUBRG'].filter(k=>d.identity.includes(k)||a.priced.some(c=>coloredPips(c.manaCost)[k])).map(k=>{
      const costs=a.priced.filter(c=>coloredPips(c.manaCost)[k]>0);
      const need=costs.reduce((n,c)=>n+c.qty*coloredPips(c.manaCost)[k],0);
      const sources=a.lands.filter(c=>c.raw.produces.includes(k));
      return {k,costs,need,sources};
    });
    const peak=Math.max(...values.flatMap(v=>[v.need,sum(v.sources)]),1);
    return `<section class="metric da-color">${heading('droplet','Color requirements',link('Full breakdown','charts'))}
      ${!values.length?'<p class="da-note">No colored mana requirements found.</p>':''}
      <div class="da-key"><span>Colored symbols</span><span>Potential land sources</span></div>
      ${join(values,({k,need,sources})=>`<div class="da-color-line">${mana(k)}
        <div><button class="plain" data-pips="${k}" aria-label="${colors[k]} symbols ${need}"><i style="width:${100*need/peak}%"></i><b>${Number(need.toFixed(1))}</b></button>
        <button class="plain" data-lands="${k}" aria-label="${colors[k]} lands ${sum(sources)}"><i style="width:${100*sum(sources)/peak}%"></i><b>${sum(sources)}</b></button></div>
      </div>`)}
      <p class="da-note">Hybrid symbols are split between colors. A land can count for several colors. Conditional production counts, fetch targets and nonland sources don’t.${unknown()||a.count!==sum(a.spells)?' Missing card data can affect these counts.':''}</p>
    </section>`;
  }
  function manaPage(){
    if(!d.isCommander)return manaOverview();
    openingAnalysis??=window.DeckAnalysisModel.createOpeningAnalysis({
      deck:d,library:library(),leaders:a.leaders,panel,dialog,heading,plural,art,rulesText,show,
      overview:manaOverview,isVisible:()=>modal.open&&tab==='mana'&&!inHand,practice
    });
    return openingAnalysis.view();
  }
  function manaBaseButton(){
    const m=d.providers?.local?.manaBase;
    return m?`<button type="button" class="da-test-score" data-mana-base>${icon('droplet')} Mana base · ${m.rating.toFixed(2)}/10</button>`:'';
  }
  function showManaBase(){
    const m=d.providers.local?.manaBase;
    if(!m)return;
    const all=a.known.flatMap(c=>m.tests[c.raw.oracleId]?[{card:c,...m.tests[c.raw.oracleId]}]:[]);
    const sources=a.known.filter(c=>m.accelerators.includes(c.raw.oracleId));
    const modal=all.filter(x=>x.choices?.length&&x.choiceType!=='faces');
    const faces=all.filter(x=>x.choiceType==='faces');
    const displayCost=x=>x.costOptions?.join(' or ')||x.cost;
    const landGroups=new Map();
    for(const card of a.known){
      const id=card.raw.oracleId, mode=m.landModes?.[id];
      if(!mode)continue;
      if(!landGroups.has(id))landGroups.set(id,{card,mode,qty:0});
      landGroups.get(id).qty+=card.qty;
    }
    const landList=[...landGroups.values()].sort((x,y)=>Number(!!y.mode.note)-Number(!!x.mode.note)||x.card.name.localeCompare(y.card.name));
    const sourceRow=c=>{
      const note=m.sourceNotes?.[c.raw.oracleId];
      const cost=c.raw.faces_json?.[0]?.mana_cost||c.raw.mana_cost||c.manaCost||'';
      return `<div class="da-mana-source">${thumb(c)}
        <div><b>${esc(c.name)}</b>${note?`<small>${rulesText(note)}</small>`:''}</div>
        <span>${rulesText(cost)}</span></div>`;
    };
    const landRow=({card,mode,qty})=>`<div class="da-mana-source da-mana-land">${thumb(card)}
      <div><b>${esc(card.name)}${qty>1?' × '+qty:''}</b>${mode.landFace?`<small>${esc(mode.landFace)} · Choose the spell or the land</small>`:''}${mode.note?`<small>${esc(mode.note)}</small>`:''}</div>
      <span>${mode.colors?mana(mode.colors):''}
      ${mode.alternate?`<small>${mode.colors?'Conditional':'Via ability'} ${mana(mode.alternate)}</small>`:''}</span>
      </div>`;
    const leaders=all.filter(x=>a.leaders.includes(x.card));
    const issues=[...all].sort((a,b)=>(b.enough-b.paid)-(a.enough-a.paid)||a.turn-b.turn)
      .filter((x,i,list)=>list.findIndex(r=>displayCost(r)===displayCost(x))===i);
    const line=x=>`<tr><th scope="row">${x.rule?rulesText(x.rule):esc(x.card.name)}</th><td>${rulesText(displayCost(x))}</td><td>${x.turn}</td>
      <td data-label="Lands only">${pct(x.lands)}</td><td data-label="Short on mana">${pct(1-x.enough)}</td>
      <td data-label="Wrong colors">${pct(x.enough-x.paid)}</td><td data-label="Payable"><b>${pct(x.paid)}</b></td></tr>`;
    const grid=(items,label)=>`<div class="da-mana-scroll" tabindex="0"><table aria-label="${label}"><thead>
      <tr><th>${items[0]?.rule?'Mode':'Card'}</th><th>Cost</th><th>Turn</th><th>Lands only</th><th>Short on mana</th><th>Wrong colors</th><th>Payable</th></tr>
      </thead><tbody>${join(items,line)}</tbody></table></div>`;
    const worst=issues[0];
    const colors=m.colors!=null?`When there was enough mana, it covered the required colors ${pct(m.colors)} of the time.`:'';
    const group=(n,title,desc)=>`<div><b>${pct(n)}</b><strong>${title}</strong><small>${desc}</small></div>`;

    const quality=m.quality;
    const graded=landList.map(({card})=>({card,...quality?.cards?.[card.raw.oracleId]}))
      .filter(x=>x.kind).sort((a,b)=>b.units-a.units||a.card.name.localeCompare(b.card.name));
    const earliest=all.reduce((best,x)=>x.earlyLand>(best?.earlyLand||0)?x:best,null);
    const landCredit=quality?.base!=null?`<p class="da-land-credit"><b>${quality.base.toFixed(2)}</b> for casting on curve${quality.bonus>0?` · <b>+${quality.bonus.toFixed(2)}</b> for land quality`:''} · ${quality.scale?`${quality.colors.length} colors in tested costs`:'No multicolor fixing adjustment'}</p>
      ${graded.length?`<details class="da-land-grades"><summary>Land quality · ${plural(graded.length,'land')}</summary>
        <p>${quality.scale?`Fixing matters more as costs call for more colors. This deck uses ${rulesText([...quality.colors].map(c=>'{'+c+'}').join(''))}. A fetch needs legal targets in the deck.`:'Only usable acceleration counts here.'} The bonus has diminishing returns and stays below one point. It does not change the payment percentages.</p>
        ${m.earlyLand>0&&earliest?`<p class="da-early-land"><b>${(100*m.earlyLand).toFixed(1)}%</b> of tested costs were payable a turn early using land mana alone. For example, ${esc(earliest.card.name)} at ${rulesText(displayCost(earliest))} was payable by turn ${earliest.turn-1} in ${pct(earliest.earlyLand)} of starts.</p>`:''}
        ${join(graded,({card,kind,note,units})=>`<div class="da-mana-source">${thumb(card)}
          <div><b>${esc(card.name)}</b><small>${esc(kind)} · ${esc(note)}</small>${!units?'<small>No credit for this list.</small>':''}</div></div>`)}
      </details>`:''}`:'';
    const assumptions=d.scoreTiming?.opponentMana;
    const dependent=[...new Set(a.known.filter(c=>m.opponentSources?.includes(c.raw.oracleId)).map(c=>c.name))];
    const scenario=(row,label,scored=false)=>`<div${scored?' class="da-mana-used"':''}><span>${label}</span>
        <b>${row.rating.toFixed(2)}/10</b><small>${pct(row.paid)} payable</small></div>`;
    const opposing=dependent.length?`<section class="da-opponent-mana" aria-label="Mana from opponents’ lands">
      <h3>Mana from opponents’ lands</h3>
      <p><b>${esc(dependent.join(', '))}</b> · From turn two, we assume an opponent has a land that produces a color. We count that mana toward generic costs only. It can’t cover a specific color or ${rulesText('{C}')} in this estimate.</p>
      ${assumptions?`<div class="da-mana-cases">
        ${scenario(assumptions.none,'No colors available')}
        ${scenario(assumptions.generic,'Generic only · scored',true)}
        ${scenario(assumptions.colors,'All five colors')}
      </div><small>Same opening hands and draws. The last case assumes every color is available from turn one.</small>`:''}
    </section>`:'';
    const body=`<div class="da-mana-report">
      <p>Can the deck cast each spell on curve? We test the printed mana cost${modal.length?', including the lowest required Spree payment':''}.${faces.length?' For cards with several spells, we test the earliest fixed cost you can cast from hand.':''} Each tested slot counts once, including the commander.</p>
      <div class="da-mana-totals">${group(m.paid,'Payable on curve','With mana support')}${group(1-m.enough,'Short on mana','Too little usable mana')}${group(m.enough-m.paid,'Wrong colors','Enough mana in total')}</div>
      <p><b>${pct(m.lands)}</b> with lands alone · <b>+${(100*(m.paid-m.lands)).toFixed(1)} points</b> with mana support. ${colors}</p>
      ${landCredit}
      ${m.opening?.turns?.length?`<h3>Early land drops</h3>
        <p>Each turn compares how often you’ve seen enough lands with how often you can keep making usable land drops. The first land can enter tapped. Later drops must supply mana immediately. We try to use fast lands early and reveal lands while a matching card is still in hand.</p>
        <div class="da-mana-totals">${m.opening.turns.map(r=>group(r.ready,'Through turn '+r.turn,pct(r.draw)+' saw enough lands')).join('')}</div>
        <p>One free redraw for very low or high land counts. Includes land backs. Uses one play order per deal, without ramp or extra draws. Color requirements for your spells are tested separately above.</p>
        ${m.opening.turns[2]?.conditional!=null?`<p><b>${pct(m.opening.turns[2].conditional)}</b> of all starts stayed on pace through turn four by using a conditional land. We count at most one per sequence and require a permanent you could put into play or an artifact spell you could pay for with that land.</p>`:''}`:''}
      ${opposing}
      ${leaders.length?'<h3>Command zone</h3>'+grid(leaders,'Commander mana'):''}
      ${worst&&worst.enough-worst.paid>.01?`<h3>Hardest color requirements · one example per cost</h3>
        <p>For ${esc(worst.card.name)}, you had ${worst.turn} mana by turn ${worst.turn} in ${pct(worst.enough)} of starts. You could pay ${rulesText(displayCost(worst))} in ${pct(worst.paid)}.</p>
        ${grid(issues.filter(x=>x.enough>x.paid).slice(0,5),'Color requirements')}`:''}
      <details><summary>All tested costs · ${plural(m.slots,'slot')}</summary>
        ${grid(all.sort((a,b)=>a.turn-b.turn||a.paid-b.paid),'All printed costs')}</details>
      ${join(faces,x=>`<details class="da-spree da-cast-faces"><summary>Cast from hand · ${esc(x.card.name)}</summary>
        <p>On turn ${x.turn}, ${pct(x.paid)} of starts could pay the lowest available cost. For equally priced choices, paying either one counts once. Each spell uses its own mana restrictions. Only fixed costs through turn seven are shown.</p>
        ${grid([...x.choices].sort((a,b)=>a.turn-b.turn),'Spell choices')}
        </details>`)}
      ${join(modal,x=>`<details class="da-spree"><summary>Spree costs · ${esc(x.card.name)}</summary>
        <p>Choose at least one mode. Each row includes the base cost and one mode. The score uses ${rulesText(displayCost(x))} on turn ${x.turn} and counts the card once. Only single modes costing up to seven mana are shown.</p>
        ${grid([...x.choices].sort((a,b)=>a.turn-b.turn),'Spree payments')}
        </details>`)}
      <details><summary>Mana sources · ${plural(m.landCount,'land')}${m.flexLandCount?` + ${plural(m.flexLandCount,'optional land face')}`:''} and ${plural(sources.length,'support card')}</summary>
        ${sources.length?'<p>Additional sources tested after paying their setup cost on a previous turn</p>':''}
        ${join(sources,sourceRow)}
        ${landList.length?`<h3>Land abilities</h3>
          <p>Symbols give the available choices for a single payment. ${m.flexLandCount?'A spell with a land back can count as a land in the opening hand and for other spells. We reserve it when testing its own spell cost. ':''}Each search needs a legal card still in the library. Two searches cannot use the same copy.</p>
          ${join(landList,landRow)}`:''}</details>
      <details><summary>How this affects power</summary>
        <p>Casting on curve earns up to ten points, based on the average success rate. Land quality can raise the rating up to 10/10. Both count toward Consistency, which contributes 28% of weighted power. See Consistency → See cards for the separate contributions.</p>
        <p>We test ${m.trials.toLocaleString('en-US')} repeatable starts with seven cards, a free redraw below two or above five lands, then one card per turn. The second hand always counts. Tests cover fixed front costs of one to seven mana. A spell needn’t be drawn. The percentages describe mana access only.</p>
        <p>A land that makes one mana can pay one symbol. A multi-mana tap can cover several. Each test allows one supported filter or extra source. We pay setup costs on earlier turns, including supported kicker and X payments for mana sources. A dual land can supply another color later. We assume no disruption. Conditional lands, searches and play order remain estimates. We exclude extra draws, discounts and chains of ramp. We test fixed spell costs only.</p>
      </details></div>`;
    show('Mana base · '+m.rating.toFixed(2)+' / 10',body);
  }
  function manaOverview(){
    const groups=[a.priced.filter(c=>c.mv<3),a.priced.filter(c=>c.mv>=3&&c.mv<5),a.priced.filter(c=>c.mv>=5)];
    return `<div class="da-grid"><div class="da-curve-wrap">${curve()}<div class="da-ranges">
      ${join(groups,(g,i)=>`<button data-range="${i}" class="plain"><span>${['0–2','3–4','5+'][i]} mana</span><b>${sum(g)} cards</b>${a.count?Math.round(100*sum(g)/a.count)+'%':'—'}</button>`)}</div></div>
      ${landOdds()}${colorAccess()}${handPanel()}</div>${manaBaseButton()}`;
  }
  function rolePanel(small=false){
    const rows=roles.map(([name])=>filterRole(name)),max=Math.max(1,...rows.map(sum));
    return `<section class="metric da-rolebox">${heading('layer-group','Card roles',small?link('Explore all','roles'):'')}
      <div class="role-buttons ${small?'short':''}">${join(roles,([name,symbol,color],i)=>`<button class="plain role-item" style="--hue:${color}" data-role="${i}" aria-pressed="${!small&&role===i}">
        ${icon(symbol)}<span>${name}</span><div class="da-track"><i style="width:${sum(rows[i])*100/max}%"></i></div><b>${sum(rows[i])}</b></button>`)}</div>
      <p class="da-note">${d.tagsUpdated?'Scryfall tags and Oracle text':'Oracle text'} · Select a role to see the cards behind it.</p></section>`;
  }
  function rowsMarkup(rows){
    return join(rows,c=>`<button class="plain da-match" data-inspect="${c.id}">${thumb(c)}
      <span><b>${c.qty>1?c.qty+'× ':''}${esc(c.name)}</b><small>${esc(c.raw.type_line||'Unidentified')}</small></span>
      <span class="da-mv">${c.land?'Land':c.mv==null?'Unknown':'MV '+c.mv}</span>${icon('chevron-right')}</button>`);
  }
  function connections(){
    const groups=window.DeckAnalysisModel.commanderLinks(a);
    if(!groups.length)return '';
    return `<section class="metric da-connections">${heading('link','Commander interactions')}
      ${join(groups,({card,title,line,rows})=>`<details class="da-evidence">
        <summary>${esc(title)} · ${sum(rows)}</summary>
        <p class="da-note"><b>${esc(card.name)}</b> · ${rulesText(line)}</p>
        ${rowsMarkup(rows)}</details>`)}</section>`;
  }
  function rolePage(){
    const [name,symbol,color,description]=roles[role];
    const rows=filterRole(name).sort((x,y)=>(x.mv??Infinity)-(y.mv??Infinity));
    const lib=library(),n=lib.length,k=lib.filter(c=>c.roles.includes(name)).length;
    const p=n>=7&&!libraryUnknown()?pct(1-choose(n-k,7)/choose(n,7)):'—';
    return `<div class="da-grid da-role-page">
      <div>${rolePanel()}${play()}${connections()}</div>
      <section class="metric">${heading(symbol,name+' · '+sum(rows),`<button class="plain text" data-facet="${name}">Explore these cards ${icon('chevron-right')}</button>`)}
        <p class="da-note">${description}</p>
        ${p==='—'?'':`<div class="role-callout"><span>${p}</span>chance of drawing at least one of ${k} matching cards in your first seven, before mulligans.</div>`}
        <div class="da-match-list">${rowsMarkup(rows)||'<p class="da-note">No matching cards.</p>'}</div>
      </section></div>`;
  }
  function cardReading(c){
    const evidence=join(c.roles,r=>{
      const {slug,line}=c.evidence[r];
      const landSearch=r==='Ramp'&&c.raw.roleTags?.['Land search']?.includes(slug);
      const reason=slug?`${landSearch?'Finding a land with a spell counts toward ramp. ':''}<a target="_blank" rel="noopener noreferrer" href="https://tagger.scryfall.com/tags/card/${encodeURIComponent(slug)}">Scryfall · ${esc(slug.replaceAll('-',' '))} ${icon('arrow-up-right-from-square')}</a>`:rulesText(line);
      return `<li><b>${esc(r)}</b> ${reason}</li>`;
    });
    const landOption=c.raw.layout==='modal_dfc'&&!c.land&&c.raw.faces_json?.some(f=>/\bLand\b/.test(f.type_line));
    return `<div class="da-reading">${art(c,true)}
      <h3>${esc(c.name)}</h3><p>${esc(c.raw.type_line||(c.raw.custom?'Custom card':'Unidentified card'))}</p>
      ${c.raw.printedName?`<p>Listed as ${esc(c.raw.printedName)}</p>`:''}
      <div class="da-tags">${a.leaders.includes(c)?'<span>Commander</span>':''}${c.raw.category?`<span class="gc-badge">${icon('bolt')} ${categories[c.raw.category]}</span>`:''}${join(c.roles,r=>`<span>${r}</span>`)}</div>
      ${oracleRules(c,'da-rules')}
      ${landOption?'<p>Can also be played as a land.</p>':''}
      ${evidence?`<details class="da-evidence"><summary>Why these roles?</summary><ul>${evidence}</ul></details>`:''}
      <div class="da-meta">${c.land?'Land':c.mv==null?'Mana value unknown':'Mana value '+c.mv}${c.rank?' · EDHREC #'+c.rank.toLocaleString('en-US'):''}${c.raw.printingMissing?' · Printing unknown':''}</div>
    </div>`;
  }
  function cardMatches(){
    const term=query.trim().toLowerCase();
    const match=c=>facet==='Data notes'?a.notes.some(x=>x.rows?.includes(c)):
      !c.token&&(!facet||(facet==='Game Changers'?c.raw.category:facet==='Lands'?c.land:c.roles.includes(facet)));
    const rows=a.all.filter(c=>match(c)&&(c.name+' '+(c.raw.printedName||'')+' '+(c.raw.type_line||'')+' '+(c.raw.text||'')).toLowerCase().includes(term));
    return rows.sort((x,y)=>(sort==='Mana value'?(x.mv??Infinity)-(y.mv??Infinity):sort==='EDHREC'?(x.rank??Infinity)-(y.rank??Infinity):0)||x.name.localeCompare(y.name));
  }
  function fillExplorer(){
    const rows=cardMatches(), c=rows.find(x=>x.id===focusCard)||rows[0];
    $('#da-found').textContent=plural(sum(rows),'card')+' · '+plural(new Set(rows.map(x=>x.key)).size,'name');
    $('#da-picks').innerHTML=join(rows,x=>`<button class="plain da-card-line" data-focus-card="${x.id}" aria-pressed="${x===c}">
      ${thumb(x)}<span><b>${x.qty>1?x.qty+'× ':''}${esc(x.name)} ${x.raw.category?icon('bolt'):''}</b><small>${esc(x.raw.type_line||'Unidentified card')}</small></span>
      <span>${esc(x.roles.join(' · ')||'—')}</span>
      <b>${x.land?'Land':x.mv??'—'}</b></button>`)||'<p class="empty">No cards match these filters.</p>';
    $('#da-reading').innerHTML=c?cardReading(c):'';
  }
  function explorer(){
    const option=(v,sel)=>`<option value="${v}" ${sel===v?'selected':''}>${v||'All cards'}</option>`;
    return `<div class="da-explorer"><section class="metric">
      <div class="da-find"><label class="search">${icon('magnifying-glass')}<input type="search" id="da-query" aria-label="Search cards and rules" placeholder="Search name, type or rules text" value="${esc(query)}"></label>
        <select id="da-facet" aria-label="Filter by role">${join(['','Game Changers','Data notes','Lands',...roles.map(r=>r[0])],v=>option(v,facet))}</select>
        <select id="da-sort" aria-label="Sort cards by">${join(['Name','Mana value','EDHREC'],v=>option(v,sort))}</select>
      </div>
      <div class="da-table-head"><span id="da-found"></span><span>Roles</span><span>MV</span></div>
      <div id="da-picks"></div></section>
      <aside class="metric" id="da-reading"></aside></div>`;
  }

  function numbers(items){
    return `<div class="da-edh">${join(items,([label,value])=>`<span>${label}<b>${esc(value??'—')}</b></span>`)}</div>`;
  }
  function edhNumbers(s){
    return numbers([['Efficiency',s.efficiency],['Score',s.score],['Tipping point',s.tipping],['Playable',s.playable==null?null:s.playable+'%']]);
  }
  function scryNumbers(s){
    return numbers([['Velocity',s.velocity],['Consistency',s.consistency],['Interaction',s.interaction],['Efficiency',s.efficiency],['Lethality',s.lethality],['Win speed',s.winSpeed]]);
  }
  const spellbook='https://commanderspellbook.com';
  const comboLink=(suffix,label)=>`<a class="da-external" href="${spellbook}${suffix}" target="_blank" rel="noopener noreferrer">${label} ${icon('arrow-up-right-from-square')}</a>`;
  const zones={B:'Battlefield',H:'Hand',G:'Graveyard',E:'Exile',C:'Command zone',L:'Library',S:'Stack'};
  const piecesOf=v=>v.pieces.map(p=>a.known.find(c=>c.raw.oracleId===p.oracleId));
  const matchCount=()=>d.combos?.includedCount||0;
  const pairLabels={pair:'Self-contained pair',setup:'Two-card combo · setup required',opponent:'Requires opponent setup'};
  function comboLabel(v){
    if(v.setupRequirement)return v.setupRequirement.label;
    if(v.extraSpell){
      const total=v.pieces.reduce((n,p)=>n+p.quantity,v.extraSpell.quantity||1);
      const count=({3:'Three-card combo',4:'Four-card combo',5:'Five-card combo'})[total]||plural(total,'card');
      return count+' · '+v.extraSpell.label;
    }
    return pairLabels[v.pairType]||'';
  }

  // The preview lives in the open dialog so it stays above the modal backdrop.
  // Delegate once per detail view. Nothing is fetched until a row is inspected.
  function attachComboPreview(cards){
    const body=dialog.querySelector('.detail-body');
    const panel=document.createElement('aside');
    panel.className='da-combo-preview';
    panel.id='da-combo-preview';
    panel.hidden=true;
    dialog.append(panel);
    let current, pinned=false;
    const clear=()=>{
      current?.setAttribute('aria-expanded','false');
      current=null;
      pinned=false;
      panel.hidden=true;
      panel.replaceChildren();
    };
    function display(row,pin=false){
      if(!row||pinned&&!pin||current===row&&pin===pinned)return;
      clear();
      const card=cards[Number(row.dataset.comboCard)];
      if(!card)return;
      current=row;
      pinned=pin;
      row.setAttribute('aria-expanded','true');
      const c=card.raw;
      const faces=c.faces_json?.length>1?c.faces_json:[c];
      const rect=dialog.getBoundingClientRect(), target=row.getBoundingClientRect();
      const space=innerWidth-rect.right-26, side=space>=275;
      const width=Math.min(side?space:innerWidth-24,380);
      panel.classList.toggle('pinned',pin);
      panel.classList.toggle('split',c.layout==='split');
      panel.classList.toggle('compact',!side&&!pin);
      const above=target.top>innerHeight-target.bottom;
      const available=side||pin?innerHeight-24:(above?target.top:innerHeight-target.bottom)-16;
      panel.style.width=width+'px';
      panel.style.maxHeight=Math.max(90,available)+'px';
      panel.style.left=(side?rect.right+12:(innerWidth-width)/2)+'px';
      panel.innerHTML=(pin?'<button class="plain tiny" type="button" aria-label="Close card preview">'+icon('xmark')+'</button>':'')+
        (c.image?'<span class="da-combo-art"><img class="da-combo-print" alt="" src="'+esc(c.image)+'"></span>':'')+
        join(faces,f=>`<div><b>${esc(f.face_name||card.name)}</b> ${rulesText(f.mana_cost||'')}
          <small>${esc(f.type_line||'')}</small><p>${rulesText(f.oracle_text||f.text||'')}</p></div>`);
      panel.hidden=false;
      panel.scrollTop=0;
      const height=panel.offsetHeight;
      const y=side?(target.top+target.bottom-height)/2:pin?(innerHeight-height)/2:above?target.top-height-5:target.bottom+5;
      panel.style.top=Math.max(12,Math.min(innerHeight-height-12,y))+'px';
    }
    for(const row of body.querySelectorAll('[data-combo-card]')){
      row.addEventListener('pointerenter',e=>{if(e.pointerType!=='touch')display(row)});
      row.addEventListener('focus',()=>{if(row.matches(':focus-visible'))display(row)});
      const leave=()=>{if(current===row&&!pinned)clear()};
      row.addEventListener('pointerleave',leave);
      row.addEventListener('blur',leave);
      row.addEventListener('click',()=>pinned&&current===row?clear():display(row,true));
    }
    panel.addEventListener('click',e=>{if(e.target.closest('button'))clear()});
    const dismiss=e=>{if(current){e.preventDefault();clear()}};
    const reposition=()=>clear();
    body.addEventListener('scroll',reposition,{passive:true});
    window.addEventListener('resize',reposition);
    dialog.addEventListener('cancel',dismiss);
    dialog.addEventListener('close',()=>{
      clear();
      panel.remove();
      window.removeEventListener('resize',reposition);
      dialog.removeEventListener('cancel',dismiss);
    },{once:true});
  }
  function comboPanel(){
    const data=d.combos;
    const title=heading('puzzle-piece','Combo pieces');
    if(!data)return `<section class="metric da-combos">${title}<p class="da-note">Reopen analysis after the next catalog refresh to check combos.</p></section>`;
    if(data.identified===0)return `<section class="metric da-combos">${title}${link('Check deck data','data')}</section>`;
    const list=(key,start=0,end)=>join(data[key].slice(start,end),(v,i)=>{
      const present=piecesOf(v);
      const names=v.pieces.map(p=>(v.missing[p.oracleId]?'Missing '+v.missing[p.oracleId]+'× ':p.quantity>1?p.quantity+'× ':'')+p.name.split(' // ')[0]);
      return `<button class="plain da-combo" data-combo="${key}" data-index="${start+i}">
        <span class="da-pair">${join(present.filter(Boolean).slice(0,2),thumb)}</span>
        <span><b>${esc(names.join(' + '))}</b>
        ${comboLabel(v)?`<small class="da-pair-kind">${esc(comboLabel(v))}</small>`:''}
        <span>${esc(v.results[0]||'See results')}${v.results.length>1?' +'+(v.results.length-1):''}</span>
        ${key==='included'&&v.prerequisites.length&&!(v.setupRequirement?.kind==='priorCasts'&&v.prerequisites.length===1&&/^you have cast at least \w+ spells this turn\.?$/i.test(v.prerequisites[0]))?`<small>${esc(v.prerequisites[0].split('\n')[0])}</small>`:''}
        ${key==='conditional'?`<small>${esc([...v.requires.map(t=>'Needs '+(t.quantity>1?t.quantity+'× ':'')+t.name),...v.wrongZone.map(n=>n+' must be a commander')].join(' · '))}</small>`:''}</span>
        ${icon('chevron-right')}</button>`;
    });
    const other=(key,label)=>data[key].length?`<details><summary>${label} · ${data[key+'Count']}</summary>
      ${data[key+'Count']>data[key].length?`<p class="da-note">Showing ${data[key].length} examples.</p>`:''}${list(key)}</details>`:'';
    return `<section class="metric da-combos">${title}
      <p class="da-note">${matchCount()?`${matchCount()} ${matchCount()===1?'match':'matches'} with all named cards present. Select a combo to check its setup and results.`:''}${unknown()?' Unidentified cards may affect these results.':''}</p>
      ${list('included',0,4)}
      ${data.included.length>4?`<details><summary>Show ${data.included.length-4} more ${data.included.length===5?'match':'matches'}</summary>${list('included',4)}</details>`:''}
      ${data.includedCount>data.included.length?`<p class="da-note">Showing the first ${data.included.length} matches.</p>`:''}
      ${other('conditional','Other requirements') }${other('missing','One card short')}
      <small class="da-source-date">Commander Spellbook · ${esc(data.updated.slice(0,10))}</small>
    </section>`;
  }
  function comboDetail(key,i){
    const v=d.combos[key][i];
    const present=piecesOf(v);
    const cards=[];
    const row=(card,title,info)=>{
      const content=`<span><b>${esc(title)}</b>${info}</span>`;
      if(!card)return `<div class="da-piece">${icon('puzzle-piece')}${content}</div>`;
      return `<button type="button" class="plain da-piece" data-combo-card="${cards.push(card)-1}"
        aria-controls="da-combo-preview" aria-expanded="false">
        ${thumb(card)}${content}<span class="da-magnify" aria-hidden="true">${icon('magnifying-glass-plus')}</span></button>`;
    };
    const ingredient=(p,index)=>{
      const missing=v.missing[p.oracleId];
      const details=[p.commander?'Must be a commander':'',p.zones.map(z=>zones[z]||z).join(' or '),...p.states].filter(Boolean);
      const raw=d.comboCards?.[p.oracleId];
      return row(present[index]||(raw?{raw,name:p.name}:null),(p.quantity>1?p.quantity+'× ':'')+p.name,
        `<small>${esc(details.join(' · '))}</small>${missing?`<strong>Missing ${missing} copy</strong>`:''}`);
    };
    const bullets=(title,rows,kind='ul')=>rows.length?`<h3>${title}</h3><${kind}>${join(rows,r=>`<li>${rulesText(r)}</li>`)}</${kind}>`:'';
    const setup=[...v.wrongZone.map(n=>n+' must be your commander.'),v.mana&&'Mana needed · '+v.mana,...v.prerequisites].filter(Boolean);
    const steps=v.steps.split('\n').filter(Boolean);
    const payoffs=key==='included'?window.DeckAnalysisModel.comboPayoffs(a,v):[];
    const related=payoffs.length?`<h3>What this can trigger in your deck</h3>
      ${join(payoffs,({card,line})=>row(card,card.name,`<small>${rulesText(line)}</small>`))}`:'';
    const options=v.extraSpell?a.known.filter(c=>v.extraSpell.ids.includes(c.raw.oracleId)):[];
    const starters=v.extraSpell?`<details class="da-starters"><summary>${esc(v.extraSpell.label)} · ${plural(options.length,'candidate')}</summary>
      <p>${v.extraSpell.inHandOnly?'Count cards in hand. They need not be cast.':'These cards match the type and printed cost. Check targets and any extra costs before casting.'}</p>
      ${v.extraSpell.quantity>1?`<p>Need ${v.extraSpell.quantity} separate cards · ${v.extraSpell.available} matching copies in the library</p>`:''}
      ${join(options,c=>row(c,c.name,`<small>${rulesText(c.raw.mana_cost||'')}</small>`))}</details>`:'';
    show(key==='included'?'Combo setup':key==='missing'?'One card short':'Other requirements',
      `<div class="da-combo-detail">${comboLabel(v)?`<strong>${esc(comboLabel(v))}</strong>`:''}
      ${v.extraSpell&&v.extraSpell.available<v.extraSpell.quantity?note('Your deck has too few other eligible cards to meet this requirement.'):''}
      ${v.setupRequirement&&provider==='local'?note('Deckadence leaves this match out of the two-card combo count. The setup below must also be met.'):''}
      ${v.pairType==='pair'?note('The listed setup uses these two pieces. Check mana, timing and the result before relying on it.'):''}
      ${join([...v.pieces,...v.requires],ingredient)}${starters}
      ${bullets('Setup',setup)}${bullets('Results',v.results)}${related}${bullets('Sequence',steps,'ol')}
      ${v.notes?`<p>${rulesText(v.notes)}</p>`:''}</div>`,
      comboLink('/combo/'+encodeURIComponent(v.id)+'/','Open on Commander Spellbook'));
    attachComboPreview(cards);
  }
  const indexed=i=>a.all.find(c=>c.id===String(i));
  const outsideCaps=r=>r.over.length?'Above the Game Changer limits for '+r.over.map(n=>'B'+n).join(', '):'';
  const wizardsLink=(url,text)=>`<a class="da-external" href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(text)} ${icon('arrow-up-right-from-square')}</a>`;
  function guidancePanel(){
    if(!d.guidance)return '';
    const {current:r,monitor,catalogChanged}=d.guidance;
    const note=kind=>provider==='local'?({
      pair:'Deckadence counts pairs that work with the two named cards, mana and the listed timing. Matches requiring other spells or resources are excluded.',
      land:'Deckadence counts broad land denial separately from the power score.',
      turn:'Multiple extra turns affect the bracket. Additional combat phases are separate.'
    })[kind]:r.guidance[kind];
    const section=(title,kind,rows='')=>`<div class="da-signal"><b>${title}</b>
      <p class="da-note">${esc(note(kind))}</p>${rows}</div>`;
    const effects=(kind,title)=>{
      const hits=(d.patterns||[]).filter(p=>p.kind===kind&&indexed(p.index));
      return hits.length?section(title,kind,join(hits,p=>{
        const c=indexed(p.index);
        return `<button class="plain da-combo da-effect" data-inspect="${c.id}">${thumb(c)}
          <span><b>${esc(c.name)}</b>${p.conditional&&provider!=='local'?' · Conditional':''}<small>${rulesText(p.rule)}</small></span>
          ${icon('chevron-right')}</button>`;
      })):'';
    };
    const news=/^https:\/\/magic\.wizards\.com\/en\/news\/announcements\/commander-[a-z0-9-]+$/.test(monitor.url)?monitor.url:'https://magic.wizards.com/en/formats/commander';
    const pairs=d.combos?.pairCount,setup=d.combos?.setupPairs?.length||0;
    const spellSetup=provider==='local'&&d.combos?.included?.some(v=>(v.extraSpell&&!v.extraSpell.inHandOnly)||['priorCasts','storm','spell'].includes(v.setupRequirement?.kind));
    return `<section class="metric da-guidance">
      ${heading('scale-balanced','Bracket evidence',`<div class="lab-links">${d.guidance.current.review?link('Bracket Lab','lab'):''}<button class="plain text" data-da="guidance">Compare rules ${icon('chevron-right')}</button></div>`)}
      <div class="da-signal"><b>${plural(r.total,'Game Changer')} · ${r.fastCount} Permanent Fast Mana</b>
        ${r.over.length?`<p class="da-note">${outsideCaps(r)}</p>`:''}</div>
      ${pairs||setup?section([pairs?plural(pairs,'self-contained pair'):'',setup?plural(setup,'pair')+' requiring setup':''].filter(Boolean).join(' · '),'pair'):''}
      ${spellSetup&&!pairs&&!setup?'<div class="da-signal"><b>No two-card combos detected</b><p class="da-note">Combos that need earlier casts or another spell are excluded from the two-card count.</p></div>':''}
      ${effects('land','Possible mass land denial')}${effects('turn','Extra turns')}
      <small class="da-source-date">Wizards · ${esc(r.date)}${monitor.checked?' · Last checked '+esc(monitor.checked):''}${unknown()?' · Identified cards only':''}</small>
      ${catalogChanged?'<p class="da-note">The local Game Changer list differs from this dated edition.</p>':''}
      ${monitor.changed||monitor.published?wizardsLink(news,'Review new Wizards guidance'):''}
    </section>`;
  }
  function compareRules(){
    const {current,previous,added,removed,fast,listed}=d.guidance;
    const effects=new Set((d.patterns||[]).map(p=>p.kind));
    if(d.combos?.pairCount)effects.add('pair');
    const limits=(r,i)=>{
      const cap=r.limits[i],sub=r.fast[i];
      const reason=sub!=null&&r.fastCount>sub&&r.total<=cap?'Fast mana over limit':'Total over limit';
      return `<td class="${r.over.includes(i+1)?'da-over':''}">${esc(r.names[i])}<small>${cap==null?'Open':cap+' max'}${cap&&sub!=null?' · '+sub+' fast':''}</small>
        ${r.over.includes(i+1)?`<small>${reason}</small>`:''}</td>`;
    };
    const group=(name,indices)=>indices.length?`<h3>${name}</h3>${cardRows(indices.map(indexed).filter(Boolean))}`:'';
    const totals=r=>`<td>${r.total}${r.fastCount?' · '+r.fastCount+' fast':''}</td>`;
    show('Compare bracket guidance',`<div class="da-combo-detail">
      ${note('Same deck, two editions of the Game Changer list. Amber marks a limit exceeded by the identified cards. Fast mana counts toward the total.')}
      <table class="da-limits"><thead><tr><th>Bracket</th>${join([previous,current],r=>`<th>${wizardsLink(r.source,r.date)}</th>`)}</tr></thead>
      <tbody><tr><th>In deck</th>${totals(previous)}${totals(current)}</tr>
      ${join(current.names,(_,i)=>`<tr><th>B${i+1}</th>${limits(previous,i)}${limits(current,i)}</tr>`)}</tbody></table>
      ${group('Added to the list',added)}${group('Removed from the list',removed)}
      ${group('Permanent Fast Mana',fast)}${group('Other current Game Changers',listed.filter(i=>!fast.includes(i)))}
      ${effects.size?`<h3>What changed for this deck</h3>
      <ul>${join([...effects],key=>`<li>${esc(current.changes[key])}</li>`)}</ul>`:''}
      <h3>${esc(current.date)} · Pregame expectations</h3>
      ${note('Setup turns · '+current.setup.map((n,i)=>n?'B'+(i+1)+' ~'+n:'').filter(Boolean).join(' · '))}
      ${note(wizardsLink(previous.paceSource,'Earlier guidance')+' · '+previous.setup.map((n,i)=>n?'B'+(i+1)+' ≥'+n:'').filter(Boolean).join(' · '))}
      <ul>${join(Object.values(current.guidance),text=>`<li>${esc(text)}</li>`)}</ul>
      </div>`);
  }
  let labTarget,labRule,labCuts,labQuery,labResult;
  const labStates={
    over:['circle-exclamation','Over limit'],review:['circle-question','Review'],
    within:['circle-check','Within limit'],clear:['check','0 found'],
    partial:['circle-info','Partial'],unavailable:['circle-info','Unchecked'],open:['unlock','Open']
  };
  function labBadge(status){
    const [symbol,title]=labStates[status];
    return `<span class="lab-badge lab-${status}">${icon(symbol)}${title}</span>`;
  }
  function labCard(row,detail='',restore=false){
    const {card:c,fixed,cut,left}=row;
    const button=restore||!left?'restore':'exclude';
    const caption=button==='restore'?'Restore':c.qty>1?'Exclude 1':'Exclude';
    return `<div class="lab-card ${!left?'lab-out':''}">
      <button class="plain lab-inspect" data-inspect="${c.id}" title="Inspect ${esc(c.name)}">${thumb(c)}
        <span><b>${esc(c.name)}</b><small>${fixed?'Command zone · ':''}${cut?cut+' excluded · ':''}${c.qty>1?left+' remaining':esc(detail||c.raw.type_line||'Main deck')}</small></span>
      </button>
      ${fixed?`<span class="lab-locked" title="Commanders stay in the preview">${icon('crown')} Commander</span>`:
        `<button class="lab-cut" data-lab="${button}" data-id="${c.id}" aria-label="${caption} ${esc(c.name)}">${icon(button==='restore'?'rotate-left':'minus')}${caption}</button>`}
    </div>`;
  }
  function labSearch(){
    const term=labQuery.trim().toLowerCase();
    if(!term)return '';
    const matches=labResult.rows.filter(({card:c,fixed,left})=>!fixed&&left&&
      [c.name,c.raw.printedName].some(n=>n?.toLowerCase().includes(term)));
    return matches.length?join(matches.slice(0,12),row=>labCard(row)):'<small>0 matching cards</small>';
  }
  function labEvidence(check){
    const {key,cap,rows,status}=check;
    const r=d.guidance.current;
    const reasons={
      total:'Game Changers count across the main deck and command zone. Each copy counts once.',
      fast:'Only Game Changers in the Permanent Fast Mana category count here. They also count toward the overall limit.',
      land:'Check whether each effect can deny mana from many lands at once.',
      turn:'One extra turn can come from a single spell. Copies and recursion can turn that spell into several turns.',
      pair:'These Commander Spellbook matches use two distinct cards. Open a pair to see the setup and results.'
    };
    let explanation=reasons[key];
    if(status==='open')explanation=`B${labTarget} places no restriction on this category.`;
    else if(cap!==undefined&&status==='over'){
      const n=check.after-cap;
      explanation=`The preview is ${n} ${n===1?'card':'cards'} above the B${labTarget} limit of ${cap}. `+explanation;
    }else if(key==='pair'&&status==='review'){
      explanation=`B${labTarget} avoids intentional two-card combos. If you plan to use a pair, try excluding one piece below.`;
    }else if(status==='review')explanation=r.guidance[key];
    else if(status==='unavailable')explanation='Check the deck data and the local Commander Spellbook catalog before evaluating pairs.';
    const pairBlock=p=>{
      const variant=d.combos.included[p.index];
      const summary=variant?.results[0]||'View combo setup';
      const names=p.ids.map(id=>p.rows.find(x=>x.card.raw.oracleId===id)?.card.name.split(' // ')[0]).join(' + ');
      const line=`<span><b>${esc(names)}</b><small>${esc(summary)}</small></span>${icon('chevron-right')}`;
      const open=variant?`<button class="plain lab-pair" data-combo="included" data-index="${p.index}">${line}</button>`:
        comboLink('/combo/'+encodeURIComponent(p.variant)+'/','View '+esc(names));
      return `<div class="lab-group">
        ${open}
        ${p.intact?'':`<span class="lab-resolved">${icon('check')} Pair broken in preview</span>`}
        ${join(p.rows,row=>labCard(row))}
      </div>`;
    };
    const evidence=key==='pair'?join(check.pairs,pairBlock):join(rows,row=>{
      const match=check.matches?.find(p=>String(p.index)===row.card.id);
      return `<div class="lab-group">${labCard(row)}
        ${match?`<p class="lab-oracle">${match.conditional?'<strong>Conditional · </strong>':''}${rulesText(match.rule)}</p>`:''}</div>`;
    });
    return `<section class="metric lab-evidence">
      ${heading('magnifying-glass',check.title,labBadge(status))}
      <p class="lab-intro">${esc(explanation)}</p>
      ${evidence}
      ${key==='pair'&&d.combos?`<small class="da-source-date">Commander Spellbook · ${esc(d.combos.updated.slice(0,10))} · Self-contained pairs</small>`:''}
      ${!rows.length||key==='pair'?`<div class="lab-links">${link(key==='pair'?'All combo pieces':'Power & bracket','power')}</div>`:''}
    </section>`;
  }
  function labPage(){
    const r=d.guidance.current;
    labResult=window.DeckAnalysisModel.bracketPreview(d,a,labTarget,labCuts);
    const {checks,over,review,partial,cuts,remaining,removed,missing}=labResult;
    const selected=checks.find(x=>x.key===labRule)||checks.find(x=>x.status==='over')||
      checks.find(x=>x.status==='review')||checks.find(x=>x.before)||checks[0];
    labRule=selected.key;
    const status=[over?plural(over,'limit')+' exceeded':'',review?plural(review,'check')+' to review':'',
      partial?'Partial coverage':''].filter(Boolean).join(' · ')||'Within checked limits';
    const pace=r.setup[labTarget-1];
    const transferable=cuts.length&&cuts.every(row=>row.card.raw.printing)&&config.selectInBuilder;
    return `<div class="da-lab">
      <section class="metric lab-target">
        ${heading('bullseye','Target bracket',wizardsLink(r.source,'Wizards · '+r.date))}
        <div class="lab-levels" role="group" aria-label="Target bracket">
          ${join(r.names,(name,i)=>`<button data-lab="target" data-id="${i+1}" aria-pressed="${labTarget===i+1}"><b>B${i+1}</b>${esc(name)}</button>`)}
        </div>
        <p class="da-note">${pace?`<strong>About ${pace} setup turns</strong> · `:''}${esc(r.intent[labTarget-1])}</p>
        ${d.guidance.catalogChanged||d.guidance.monitor.changed||d.guidance.monitor.published?`<div class="lab-links">${link('Review guidance updates','power')}</div>`:''}
      </section>
      <div class="da-grid lab-columns">
        <div>
          <section class="metric lab-checks">
            ${heading('list-check','Bracket checks',`<small aria-live="polite">${status}</small>`)}
            <div class="lab-row lab-labels"><span>B${labTarget} guideline</span><span>Original</span><span>Preview</span><span>Result</span></div>
            ${join(checks,x=>`<button class="lab-row" data-lab="rule" data-id="${x.key}" aria-pressed="${x.key===selected.key}">
              <span>${x.title}${x.cap!=null?`<small>Limit ${x.cap}</small>`:''}</span>
              <span>${x.before??'—'}</span><b class="${x.before!==x.after?'lab-changed':''}">${x.after??'—'}</b>${labBadge(x.status)}
            </button>`)}
            ${missing?`<p class="da-note">${plural(missing,'unidentified card')} in preview · ${link('Review deck data','data')}</p>`:''}
            <p class="da-note">Counts use the dated Wizards list. Combo and Oracle matches need play context. Select a row for details.</p>
          </section>
          <section class="metric lab-preview">
            ${heading('sliders','What if?',removed?`<button class="plain text" data-lab="reset">${icon('rotate-left')} Reset all</button>`:'<small>Temporary preview</small>')}
            <div class="lab-size" aria-live="polite"><b>${a.total}</b> original ${icon('arrow-right')} <b>${remaining}</b> in preview · ${removed} excluded</div>
            <label class="search">${icon('magnifying-glass')}<input type="search" id="lab-query" aria-label="Find a card to exclude" placeholder="Find a card to exclude" value="${esc(labQuery)}"></label>
            <div id="lab-results">${labSearch()}</div>
            ${join(cuts,row=>labCard(row,'',true))}
            ${transferable?`<button class="lab-select" data-lab="select">${icon('pen')} Select in Deck Builder</button>`:''}
            <p class="da-note">${transferable?'Builder will highlight the excluded cards for you. ':''}Your deck, ratings and bracket override stay unchanged.</p>
          </section>
        </div>
        ${labEvidence(selected)}
      </div>
    </div>`;
  }
  function labAction(action,id){
    if(action==='select'){
      const selection=labResult.cuts.map(({card,cut})=>({printing:card.raw.printing,count:cut}));
      close();
      config.selectInBuilder(deckId,selection);
      return;
    }
    if(action==='target'){labTarget=Number(id);labRule=''}
    if(action==='rule')labRule=id;
    if(action==='reset')labCuts.clear();
    if(action==='exclude')labCuts.set(id,(labCuts.get(id)||0)+1);
    if(action==='restore')labCuts.delete(id);
    if(['reset','restore','exclude'].includes(action))labQuery='';
    drawPage('lab',false);
    const focus=Array.from(panel.querySelectorAll('[data-lab]')).find(b=>b.dataset.lab===action&&b.dataset.id===id)||
      panel.querySelector('.lab-row[aria-pressed=true]');
    focus?.focus({preventScroll:true});
  }
  function showTiming(){
    const timing=d.scoreTiming;
    const percent=x=>x>0&&x<.001?'&lt;0.1%':x>.999&&x<1?'&gt;99.9%':(100*x).toFixed(x===0||x===1?0:1)+'%';
    const table=(title,rows)=>`<div class="da-clock-scroll" tabindex="0"><table aria-label="${esc(title)}">
      <thead><tr><th scope="col">By turn</th>${join(timing.turns,t=>`<th scope="col">${t}</th>`)}</tr></thead>
      <tbody>${join(rows,([name,odds])=>`<tr><th scope="row">${name}</th>${odds.map((x,i)=>
        `<td data-turn="Turn ${timing.turns[i]}" class="${x?'':'da-clock-zero'}" style="--fill:${(100*x).toFixed(1)}%">${percent(x)}</td>`).join('')}</tr>`)}</tbody>
      </table></div>`;
    const labels={repeatAttack:'Extra combat with commander',saveNow:'Protect from hand',saveReady:'Activate protection',equip:'Equip commander',rewind:'Cast a Saga and rewind',repeat:'Repeat chapter I',repeatRemoval:'Repeat removal',drawPayoff:'Cast a draw payoff',drawPayment:'Include draw costs',cast:'Mana for commander',attack:'First attack window',reserve:'Commander + response',double:'Follow-up · Two spells',exchange:'Artifact exchange setup'};
    const label=r=>r.guardOnly?'Protect from hand':r.kind==='support'?'Follow-up · '+esc(r.group):labels[r.kind];
    const sections=join(timing.sections,s=>{
      const kinds=new Set(s.rows.map(r=>r.kind));
      return `<section><h3>${esc(s.name)} <small>· ${s.cost} mana</small></h3>
      ${table(s.name,s.rows.map(r=>[label(r),r.chances]))}
      ${kinds.has('attack')?'<p>The attack window allows a turn for summoning sickness unless the commander has printed haste. It assumes the commander stays in play and can attack.</p>':''}
      ${s.rows.some(r=>r.kind==='reserve'&&!r.guardOnly)?'<p>A response is an instant or flash card that can protect your board or interrupt a spell or ability. You need to draw it and afford the responding face alongside the commander on the same turn. Some responses need a specific target.</p>':''}
      ${s.rows.some(r=>r.guardOnly||r.kind==='saveNow')?'<p><b>Protect from hand</b> reserves mana for a spell that can defend this commander after it resolves. Each row stands alone. A card may also count as a response.</p>':''}
      ${kinds.has('saveReady')||kinds.has('equip')?'<p>Abilities and Equipment require a permanent you could cast by the previous turn. This turn you need mana for both your commander and the activation or equip cost. Opponents can respond before Equipment attaches.</p>':''}
      ${kinds.has('double')||kinds.has('support')?'<p>Follow-ups require commander mana by the previous turn. Each row checks whether you also drew and can afford one matching card this turn, or two separate cards in the two-spell row. Targets and triggers depend on the board.</p>':''}
      ${kinds.has('rewind')?`<p>With ${esc(s.name)} already in play, cast a Saga before combat and attack to remove its first lore counter. The next lore counter repeats chapter I, normally on your next turn. You can lose the Saga before then.</p>`:''}
      ${kinds.has('repeatRemoval')?'<p><b>Repeat removal</b> includes only chapter I exile or destruction with a target. Each trigger still needs a legal target.</p>':''}
      ${kinds.has('drawPayoff')?'<p><b>Cast a draw payoff</b> requires enough mana for your commander by the previous turn and a matching spell in hand that you can afford this turn.</p>':''}
      ${kinds.has('drawPayment')?'<p><b>Include draw costs</b> also sets aside mana for one draw and its trigger. You still need the required permanents, such as a Clue. Later activations and equip costs are separate.</p>':''}
      ${kinds.has('repeatAttack')?'<p><b>Extra combat with commander</b> requires enough mana to cast your commander before this turn and pay for one extra combat effect. The estimate includes attack delays and fees. You still need a legal attack and any triggers to resolve.</p>':''}
      ${kinds.has('exchange')?'<p>The artifact exchange needs commander mana, a low-cost artifact and a separate discard target by the previous turn. It allows one turn between discarding the target and sacrificing the other artifact. Both abilities must resolve.</p>':''}
      ${join(s.rows.filter(r=>r.count),r=>`<details><summary>${label(r)} · ${plural(r.count,'card')}</summary>
        <ul>${join(r.indices,i=>{
          const c=d.cards[i], defense=r.defense?.[i], action=defense||(r.kind==='reserve'&&providerData()?.responses?.[c.oracleId]);
          const face=c.faces_json?.[action?.face??0], fee=r.fees?.[c.oracleId];
          if(defense){
            const cost=defense.mode==='hand'?`Hold ${defense.fee} mana`:`Cast earlier for ${defense.setup} · ${defense.mode==='equip'?'Equip':'Activate'} for ${defense.fee} mana`;
            return `<li><span><b>${esc(face?.face_name||c.card_name)}</b> ${rulesText(face?.mana_cost||c.mana_cost||'')}
              <small class="da-chapter">${esc(defense.benefit)} · ${cost}${defense.note?' · '+rulesText(defense.note):''}</small></span></li>`;
          }
          if(['rewind','repeat','repeatRemoval'].includes(r.kind)){
            return `<li><span><b>${esc(face?.face_name||c.card_name)}</b> ${rulesText(face?.mana_cost||c.mana_cost||'')}
              <small class="da-chapter">${rulesText(timing.chapters[i])}</small></span></li>`;
          }
          return `<li><span>${esc(action&&face?.face_name||c.card_name)}${fee?` <small>· ${fee} extra mana</small>`:'' }${r.targets?` <small>· ${r.targets.includes(i)?'Discard target':'Sacrifice'}</small>`:''}</span>${rulesText(face?.mana_cost||c.mana_cost||'')}</li>`;})}</ul></details>`)}
      </section>`;
    });
    const damage=timing.damageRoutes||[];
    const pressure=damage.length?`<section class="da-damage">
      <h3>Damage setup</h3>
      <p>Each row needs the named card and one of its listed partners. The odds cover drawing them and paying for both in order, with one shared mana budget when cast together. A commander starts available. These estimates assume the first card stays in play.</p>
      ${table('Damage setup',damage.map(r=>[esc(d.cards[r.index].card_name),r.chances]))}
      ${join(damage,r=>`<details><summary>${esc(d.cards[r.index].card_name)} · ${esc(r.label)}</summary>
        ${damageEvidence(r,false,true)}${r.kind==='boast'?'<p>The creature must attack and survive long enough to activate. Commanders are excluded from sacrifices.</p>':''}
        </details>`)}
      </section>`:'';
    const removal=timing.removalActions||[];
    const answers=removal.length?`<section class="da-removal"><details>
      <summary>Spot interaction · ${plural(removal.length,'card')}</summary>
      <p>Chance of drawing each card and paying for its first use, including any activation. A land that must tap for the effect cannot also pay for it. X counts as 1. You still need legal targets, sacrifices and any other setup.</p>
      ${table('Spot interaction',removal.map(r=>{
        const card=d.cards[r.index];
        return [esc(card.faces_json?.[r.face]?.face_name||card.card_name)+'<small> · '+esc(r.label)+'</small>',r.chances];
      }))}
      <p>See Interaction for costs, targets and effects that depend on the board. This table only covers cards in the library with a known mana requirement.</p>
    </details></section>`:'';
    const windows=timing.finishWindows||[], measurable=windows.filter(r=>r.chances);
    const payoffs=windows.length?`<section>
      <h3>Payoff timing</h3>
      <p>These odds cover drawing the card and having the mana in time. They allow for attack delays and paid abilities. Combat damage, counters, sacrifices and other conditions still depend on the game.</p>
      ${measurable.length?table('Payoff timing',measurable.map(r=>[esc(d.cards[r.index].card_name),r.chances])):''}
      ${join(windows,r=>`<details><summary>${esc(d.cards[r.index].card_name)} · ${esc(r.label)}</summary>
        <p>${rulesText(r.rule)}</p>
        ${r.earliest==null?'<p>The required game state cannot be estimated from lands and draws alone.</p>':
          `<p>Earliest with one land per turn · Turn ${r.earliest}${r.wait?' · The card must already be in play.':''}</p>`}
        </details>`)}
      </section>`:'';
    const alternatives=timing.sagaEngines;
    const independent=alternatives?.length?`<section class="da-saga-engines">
      <h3>Repeat chapter I without the commander</h3>
      ${table('Other ways to repeat chapter I',alternatives.map(r=>[esc(d.cards[r.index].card_name),r.chances]))}
      <p>Each row needs the named card first and a compatible Saga on a later turn. The odds cover draws and mana. You may draw more than one of these cards, so the rows overlap.</p>
      ${join(alternatives,r=>{
        const how={blink:'Attack to exile the Saga. It returns at the next end step and starts again. Leaving play can release cards it exiled.',
          copy:'Deal combat damage to a player to copy a nonlegendary Saga. The copy starts at chapter I.',
          harness:`After the Saga enters, allow a separate turn with ${r.fee} mana to harness this artifact. Its end-step ability can then blink the Saga.`};
        return `<p><b>${esc(d.cards[r.index].card_name)}</b> · ${how[r.kind]}</p>`;
      })}</section>`:'';
    const combos=timing.combos.length?`<section><h3>Drawing the combo pieces</h3>
      <p>Chance of drawing the named cards and all required supporting cards from the library. Commanders start outside the library. Mana, targets, starting zones and other setup still apply.</p>
      ${table('Drawing the combo pieces',timing.combos.map(row=>{
        const line=d.combos.included[row.index];
        return [line.pieces.map(p=>esc(p.name)).concat(line.extraSpell?[esc(line.extraSpell.label)]:[]).join(' + '),row.chances];
      }))}
      ${join(timing.combos,row=>{
        const line=d.combos.included[row.index];
        const setup=[line.mana&&'Mana needed · '+line.mana,...(line.prerequisites||[])].filter(Boolean);
        return `<details><summary>${line.pieces.map(p=>esc(p.name)).join(' + ')}${line.extraSpell?' + '+esc(line.extraSpell.label):''} · Setup</summary>
          <p>${plural(row.count,'card')} from the library${row.inZone?' · '+row.inZone+' in the command zone':''}</p>
          ${join(line.pieces,p=>`<p><b>${esc(p.name)}</b> · ${esc((p.zones||[]).map(z=>zones[z]||z).join(' or '))} ${esc((p.states||[]).join(' · '))}</p>`)}
          ${join(setup,s=>`<p>${rulesText(s)}</p>`)}
          <p><b>Result</b> · ${esc((line.results||[]).join(' · '))}</p>
          <p>See Combo pieces for the full sequence.</p></details>`;
      })}</section>`:'';
    show('Turn estimates',`<div class="da-clock">
      <p><b>Setup odds</b> · ${timing.lands} lands in a ${timing.size}-card library. These percentages measure access to cards and mana. Winning also depends on opponents, combat and the board.</p>
      <p>Seven opening cards and one draw each turn. Each land provides one usable mana of any color. Estimates include required Spree payments and any alternate costs shown. They skip extra draws, tutors, ramp and mulligans. For X spells, see the payoff and interaction amounts below. Protection includes spells that work at X = 0.</p>
      ${sections}${independent}${payoffs}${pressure}${answers}${combos}</div>`);
  }

  function evokeEvidence(x){
    const items=a.known.map(c=>({c,...x.contributions?.[c.raw.oracleId]}));
    const cards=items.filter(row=>row.casts>0).sort((a,b)=>b.casts-a.casts||a.c.name.localeCompare(b.c.name));
    const support=items.filter(row=>row.setup>0).sort((a,b)=>b.setup-a.setup);
    const per100=value=>(value*100).toFixed(1);
    const heading='Evoke and repeat entry effects';
    const loop=x.loop>0?`<p class="da-note"><b>${pct(x.loop)}</b> of starts demonstrate a paid recast that can fund the next cycle. ${x.loopKeepsBodies?`In ${pct(x.loopKeepsBodies)} of all starts, that cycle also keeps a hasty token. `:''}A loop still needs a way to finish the game.</p>`:'';
    const reply=x.respond>0?`<p class="da-note">In ${pct(x.respond)} of all starts, a counter or legal redirect can protect the commander if a removal spell targets it during the first evoke. Losing the commander then prevents its copy. This check adds no separate score.</p>`:'';
    return `<section class="da-trigger-evidence da-evoke">
      <h4>${heading}</h4>
      <p class="da-note">By turn ${x.through}, ${pct(x.productive)} of starts can evoke. In <b>${pct(x.sameTurn)}</b> of all starts you can evoke twice in one turn, including <b>${pct(x.sameRecast)}</b> that replay the same card that turn.</p>
      <p class="da-note">Each start averages ${x.casts.toFixed(2)} casts and ${x.copies.toFixed(2)} copies. The copies repeat ${x.extraTriggers.toFixed(2)} entry effects, add ${x.drawn.toFixed(2)} cards from the library and return ${x.returned.toFixed(2)} creatures to hand. Cast triggers fire only for the original.</p>
      ${loop}
      <details><summary>How the cards contribute · ${x.trials.toLocaleString()} starts</summary>
        <p class="da-note">Totals per 100 starts. A card may appear several times through recasts. Entries count extra effects from tokens. Target-dependent and cast-only effects count as zero here.</p>
        ${cards.length?`<table aria-label="Evoke results per 100 starts"><thead><tr><th>Creature</th><th>Casts</th><th>Copies</th><th>Entries</th></tr></thead>
          <tbody>${join(cards,r=>`<tr><th scope="row">${esc(r.c.name)}</th><td>${per100(r.casts)}</td><td>${per100(r.copies)}</td><td>${per100(r.entries)}</td></tr>`)}</tbody></table>`:''}
        ${support.length?`<p class="da-note">Setup permanents played · ${support.map(r=>esc(r.c.name)+' '+pct(r.setup)).join(' · ')}</p>`:''}
        ${x.copiedAgain||x.multiplied?`<p class="da-note">An entry multiplier can repeat the original and token effects. A creature type multiplier can also trigger the commander again. The same original can be sacrificed only once.</p>`:''}
        ${reply}
        <p class="da-note">Each cast spends its own mana or a card of the required color. The test assumes the commander survives. It stops repeating a proven cycle and lets temporary copies expire at the end step.</p>
      </details>
    </section>`;
  }
  function triggerEvidence(x){
    if(!x)return '';
    let title,summary,assumptions;
    if(x.kind==='deploy'){
      title='Creatures from the library';
      summary=`${x.slots} eligible creatures · ${pct(x.hit)} chance to find a ${esc(x.subtype)} in ${x.sample} cards. The highest eligible mana value averages ${x.expected.toFixed(2)} per look, including misses.`;
      assumptions=`The commander is payable on curve in ${pct(x.active)} of deals. This estimate covers entry and the next attack, assumes the commander survives and caps each hit at the commander’s mana value. Putting a creature into play skips cast triggers.`;
      if(x.through){
        summary=`By turn ${x.through}, the commander enters in ${pct(x.entered)} of starts and attacks in ${pct(x.attack)}. Each look checks ${x.sample} cards for a ${esc(x.subtype)}. Entry finds one in ${pct(x.entryHit)} of all starts and the first attack finds one in ${pct(x.attackHit)}.`;
        assumptions=`Includes paid acceleration and haste. Assumes the commander survives. The two looks put ${x.cards.toFixed(2)} creatures into play per start and save ${x.saved.toFixed(2)} mana on average, capped at the commander’s cost per creature. Cast triggers do not fire. Another ${x.laterCards.toFixed(2)} creatures per start arrive after turn ${x.through} and add no credit.`;
      }
    }else if(x.kind==='reveal'){
      title='Free spells from the top of the library';
      summary=`By turn ${x.turn}, ${pct(x.active)} of starts can cast the commander and ${pct(x.repeat)} allow a first attack. Different land names average ${x.entryNames.toFixed(1)} on entry and ${x.attackNames.toFixed(1)} on attack.`;
      assumptions=`Of the entry reveals, ${pct(x.entrySpell)} qualify for a free spell, ${pct(x.entryLand)} put a land in tapped and ${pct(x.entryDraw)} draw a card instead. On the first attack, those shares are ${pct(x.attackSpell)}, ${pct(x.attackLand)} and ${pct(x.attackDraw)}. Assumes the commander survives, legal targets are available and no one arranges the top card.`;
      if(!x.repeat)summary=`By turn ${x.turn}, ${pct(x.active)} of starts can cast the commander. None allow a first attack.`;
      if(!x.repeat)assumptions=x.active?`On entry, ${pct(x.entrySpell)} of reveals qualify for a free spell, ${pct(x.entryLand)} put a land in tapped and ${pct(x.entryDraw)} draw instead.`:'The opening hands tested could not pay for the commander in time.';
    }else if(x.kind==='explore'){
      title='Exploring before combat';
      summary=`With ${x.slots} matching creatures in the library, ${pct(x.hit)} of deals produced an attack-ready ${esc(x.subtype)} with a counter by turn seven. Exploration put ${x.cards.toFixed(2)} lands into hand on average.`;
      assumptions=`The commander was cast by turn seven in ${pct(x.active)} of deals. The test pays for up to two spells per turn using lands. It assumes creatures survive and keeps a revealed nonland on top. New creatures can explore immediately and wait until next turn to attack.`;
    }else if(x.kind==='recover'){
      title='Lands from the graveyard';
      summary=`With ${x.slots} eligible lands and ${x.sample} cards milled per attack, the first attack can return a mana land ${pct(x.hit)} of the time. The second can do so ${pct(x.repeat)} of the time, including unused lands from the first.`;
      assumptions=`The commander is payable on curve in ${pct(x.active)} of deals. This estimate starts with an empty graveyard and assumes two attacks. A tapped land supplies mana on a later turn.`;
      if(x.through){
        summary=`By turn ${x.through}, ${pct(x.attack)} of starts allow one attack and ${pct(x.secondAttack)} allow a second. Each mills ${x.sample} cards. The first returns a land in ${pct(x.attackHit)} of all starts, the second in ${pct(x.secondAttackHit)}.`;
        assumptions=`The first two attacks return ${x.cards.toFixed(2)} lands per start. This includes lands sacrificed to search and spare lands from the first attack. A land can only return once. Assumes the commander survives. Returns after turn ${x.through} add no credit.`;
      }
    }else if(x.kind==='station'){
      title='Station and sacrifice a land';
      summary=`On turn ${x.turn}, ${pct(x.hit)} of starts can station to ${x.need}, pay ${x.fee} and sacrifice a land to draw two cards. In ${pct(x.replace)} of all starts you can replace the land. In ${pct(x.both)} you can also make your normal land drop.`;
      assumptions=`Uses natural land draws and one creature cast per setup turn. Assumes the commander and creatures survive. Only ${pct(x.online)} of starts reach ${x.threshold} charge counters by that activation. Replacing a sacrificed land adds no net mana.`;
      if(x.through){
        summary=`By turn ${x.through}, ${pct(x.activated)} of starts allow a paid draw and ${pct(x.charged)} reach ${x.threshold} charge counters. In ${pct(x.drain)} of all starts, a land is sacrificed while each opponent can lose life.`;
        assumptions=`Assumes creatures survive and can station each turn. The first two activations restore the previous land count ${x.paidDraws.toFixed(2)} times per start. Earlier sacrifices cause no life loss. In a separate test using natural land draws, ${pct(x.hit)} can activate on turn ${x.turn} and ${pct(x.replace)} can also replace the land.`;
      }
    }else if(x.kind==='second'){
      title='Casting a second spell';
      summary=`In ${pct(x.active)} of deals, lands can pay for the commander on turn ${x.turn-1}. In ${pct(x.pair)} of all deals, they can also pay for two spells on turn ${x.turn}. A second spell that could be copied is available in ${pct(x.hit)} of all deals.`;
      assumptions='Both spells must be in hand and payable together. This assumes legal targets and a surviving commander. It includes Auras and skips X costs, extra payments, split cards and casts on opposing turns.';
    }else if(x.kind==='discover'){
      title='Discover on separate turns';
      summary=`By turn seven, ${pct(x.entered)} of starts pay for the commander and ${pct(x.repeat)} can cast a matching creature on a later turn. Discover supplies ${x.cards.toFixed(2)} cards per start.`;
      assumptions=`A creature's toughness limits the reveal. Free casts save ${x.saved.toFixed(2)} mana per start. Cards kept in hand save none. Counts the first two uses on your own turns and skips blink effects.`;
    }else if(x.kind==='exilePlay'){
      title='Playing milled cards from exile';
      summary=`In ${pct(x.attacked)} of starts the commander attacks by turn seven. The first two attacks make ${x.exiled.toFixed(2)} cards available per start. You can play ${x.cards.toFixed(2)} of them, including ${x.landPlays.toFixed(2)} land drops.`;
      assumptions='Assumes the commander survives. Lands use a normal drop. Each other permanent needs its mana cost. Excludes additional attackers and other mill effects.';
    }else if(x.kind==='typedTeam'){
      title='Creatures sharing a type';
      summary=`By turn seven, ${pct(x.productive)} of starts have a second matching creature and ${pct(x.team)} have at least three in total. The team bonus adds ${x.bonusPower.toFixed(2)} attacking power per start before blockers.`;
      assumptions='Counts creatures with changeling, the entry search and paid effects that grant a shared type. New arrivals increase the bonus but wait to attack. Excludes token swarms.';
    }else if(x.kind==='evoke' && x.casts!=null){
      return evokeEvidence(x);
    }else if(x.kind==='evoke' && x.extraTriggers!=null){
      title='Evoke and repeat entry effects';
      summary=`By turn seven, ${pct(x.productive)} of starts can evoke a creature and ${pct(x.multiple)} can do so more than once. The original enters and is sacrificed. Its hasty copy enters separately. Cast abilities fire only on the original.`;
      assumptions=`Across all starts, the copies repeat ${x.extraTriggers.toFixed(2)} entry effects, add ${x.drawn.toFixed(2)} cards from the library and return ${x.returned.toFixed(2)} creatures to hand on average. Includes native evoke costs. Allows one evoke per turn and assumes no extra trigger multipliers, opposing targets or end-step payments.`;
    }else if(x.kind==='landTypes'){
      title='Mana from extra land types';
      summary=`Land types supply extra mana in ${pct(x.productive)} of starts on turn seven, averaging ${x.extra.toFixed(2)} additional mana across all starts.`;
      assumptions=`Loci, Gates and the Urza lands would supply ${x.natural.toFixed(2)} extra mana on those boards without everything counters. The counters add ${(x.extra-x.natural).toFixed(2)} while the commander stays in play. Excludes repeat untaps and dedicated land tutors.`;
    }else return '';
    return `<div class="da-trigger-evidence"><h4>${title}</h4><p class="da-note">${summary}</p><p class="da-note">${assumptions}</p></div>`;
  }
  function discountEvidence(x){
    if(!x)return '';
    const leader=a.known.find(c=>c.raw.oracleId===x.commander);
    if(!leader)return '';
    const ids=new Set(x.targets);
    const cards=a.known.filter(c=>ids.has(c.raw.oracleId)).map(c=>c.name).sort();
    return `<div class="da-discount-evidence">
      <h4>Commander cost reduction</h4>
      <p class="da-note"><b>${esc(leader.name)}</b> saves up to ${x.discount} generic mana per matching spell.
        In ${pct(x.gain)} of ${x.trials.toLocaleString()} deals, that makes an extra spell affordable on turn ${x.turn}.</p>
      <p class="da-note">Cast the commander on turn ${x.turn-1} · ${pct(x.active)}<br>
        Pay for at least one matching spell next turn · ${pct(x.one)} → ${pct(x.oneReduced)}<br>
        Pay for two matching spells next turn · ${pct(x.two)} → ${pct(x.twoReduced)}</p>
      <details><summary>Eligible spells · ${cards.length}</summary>
        <p class="da-note">${cards.map(esc).join(' · ')}</p></details>
      <p class="da-note">Both prices use the same draws and land drops. Percentages include all deals.
        The test assumes the commander stays in play, uses its printed power and ignores mana from other spells.
        It skips targets, X costs and extra payments. The gain counts once per deal toward commander mana advantage.
        The mana base rating still uses printed costs.</p>
    </div>`;
  }
  function sameTurnEvidence(replay){
    const last=replay?.windows?.at(-1);
    if(!last)return '';
    const data=[['Both spells cast','cast'],['With an answer ready','guard']];
    return `<div class="da-same-turn">
      <p><b>Can both spells be cast in one turn?</b></p>
      ${join(replay.pairs,r=>`<p class="da-note">${esc(r.payoff)} + ${esc(r.exile)} · ${rulesText(r.cost)}</p>`)}
      <table aria-label="First chance to cast both spells"><thead><tr><th>Of ${replay.trials.toLocaleString()} starts</th>${join(replay.windows,r=>`<th>Turn ${r.turn}</th>`)}</tr></thead>
      <tbody>${join(data,([label,key])=>`<tr><th scope="row">${label}</th>${join(replay.windows,r=>`<td>${pct(r[key])}</td>`)}</tr>`)}</tbody></table>
      <p class="da-note">By turn seven, ${pct(last.natural)} of starts drew both pieces naturally, ${pct(last.prior)} used an earlier tutor to hand, ${pct(last.top)} drew a card placed on top and ${pct(last.same)} paid for a tutor on the finishing turn. Each start counts once, at the first opportunity.</p>
      <p class="da-note">The second row asks whether that same hand could also answer an opposing Counterspell. It checks remaining mana, a spare blue card to exile or a commander already in play.</p>
      <p class="da-note">This separate replay uses normal draws, one free mulligan when the opening hand has fewer than two or more than five lands, and a limited set of mana sources and searches. It leaves out extra draw engines and other routes. It adds no points and does not predict wins.</p>
    </div>`;
  }
  function libraryEntryEvidence(rows){
    const report=rows.at(-1)?.libraryEntry;
    if(!report?.lines?.length)return '';
    return `<div class="da-library-entry">
      <p><b>Putting both creatures into play from the library</b></p>
      ${join(report.lines,line=>`<p class="da-note">With three opponents, <b>${esc(line.source)}</b> can put ${esc(line.exile)} and ${esc(line.payoff)} into play together. Both need to stay in the library. After excluding the source, the deck has ${line.remaining} creature cards. The first three enter together, or all of them if fewer remain. Resolve the exile trigger first, then check the win.</p>
        <p class="da-note">By turn seven, ${pct(line.share)} of starts paid for this line and found both creatures.${line.miss?` Another ${pct(line.miss)} tried but missed at least one creature.`:''} ${pct(line.methods.cast)} cast the creature.${line.leader&&line.outlets.length?` ${pct(line.methods.hand+line.methods.copy)} made a copy with ${esc(line.leader)} after paying for the commander and discarding the creature. Discard outlets tested include ${line.outlets.map(esc).join(', ')}.`:''}${line.returns.length?` ${pct(line.methods.return)} paid to put it in the graveyard and bring it back.`:''}</p>`)}
      <p class="da-note">The score replays these actions from the same opening hands as the table above. ${rows.map(r=>`Turn ${r.turn} · ${pct(r.libraryEntry.share)}`).join(' / ')}. This adds access to all the pieces in <b>${pct(report.added)}</b> of starts by turn seven. A hand that already had the pieces for another finish counts once. This assumes no disruption.</p>
    </div>`;
  }
  function emptyLibraryEvidence(data){
    const tests=Object.values(data||{});
    if(!tests.length)return '';
    const timing={
      entry:'Both spells must be paid for in one turn. The win is checked as the entry trigger resolves.',
      tap:'The creature must be ready to tap when the library is emptied.',
      nextDraw:'The creature has to survive until the next draw step.',
      loyalty:'The planeswalker can use its own draw ability once the library is empty.'
    };
    return `<details class="da-empty-pressure"><summary>Empty-library win conditions · ${tests.length}</summary>
      ${join(tests,x=>`<p class="da-note"><b>${esc(x.name)}</b> · ${x.coverage.toFixed(2)} of one win slot</p>
        <p class="da-note">One of seven opening cards is reserved for ${esc(x.name)} in each of ${x.trials.toLocaleString()} starts. ${timing[x.trigger]||''}</p>
        <table aria-label="Empty-library setup with payoff in hand"><thead><tr><th>By turn</th>${join(x.windows,r=>`<th>${r.turn}</th>`)}</tr></thead>
          <tbody><tr><th scope="row">Ready</th>${join(x.windows,r=>`<td>${pct(r.share)}</td>`)}</tr></tbody></table>
        <p class="da-note">First successful setup by turn ten · ${x.sources.map(s=>esc(s.name)+' '+pct(s.share)).join(' · ')}.</p>
        <p class="da-note">Of all starts, ${pct(x.natural)} drew the other spell naturally, ${pct(x.top)} drew it after a search to the top, ${pct(x.earlier)} found it with an earlier tutor to hand and ${pct(x.same)} paid for a tutor on the finishing turn.${x.attacks?` Another ${pct(x.fromExile)} cast the required creature from exile after paying for the commander and attacking. This tests up to two attacks and assumes the commander survives.`:''}</p>`)}
      <p class="da-note">The score averages turns seven through ten for each win slot. The test assumes no disruption and counts normal draws, supported mana sources and direct searches. It excludes extra draws and any reveal that requires this card to stay in the library. Actual wins depend on the table.</p>
    </details>`;
  }
  function treasureSearchEvidence(rows){
    if(!rows.at(-1)?.treasureSearch)return '';
    const measures=[
      ['Crewed a Vehicle','crew'],['Used a land to tap a creature','land'],
      ['Five Treasures and a search target','five'],['Loop from casts alone','cast'],
      ['Loop with one search','one'],['Loop with two searches','two'],
      ['Loop ready in the replay','loop'],['Ordinary access to all pieces','ordinary'],
      ['Additional starts with the loop','added']
    ];
    return `<div class="da-treasure-search">
      <h4>Treasure searches before combat</h4>
      <p class="da-note">Each search spends five Treasures for a card still in the library. Finding both pieces costs ten. A card in hand must be cast. Banking the Treasures keeps them out of the mana pool.</p>
      <table aria-label="Treasure searches before combat"><thead><tr><th>Of the same starts</th>${join(rows,r=>`<th>Turn ${r.turn}</th>`)}</tr></thead>
      <tbody>${join(measures,([label,key])=>`<tr><th scope="row">${label}</th>${join(rows,r=>`<td>${pct(r.treasureSearch[key])}</td>`)}</tr>`)}</tbody></table>
      <p class="da-note">Each creature taps at most once per turn. A land already spent on a spell cannot tap a creature. The loop needs the commander and two untapped artifacts. Starts already covered by ordinary draws or tutors count once.</p>
      <p class="da-note">The replay stops at assembly. It assumes no attacks and gives no extra credit for protection or for resolving the final payoff.</p>
    </div>`;
  }
  function finishPaceEvidence(p){
    if(!p||(!p.windows?.length&&p.speed===p.opening))return '';
    const rows=p.windows||[];
    const last=rows.at(-1);
    const result=p.speed!==p.opening
      ?`Opening speed <b>${p.opening.toFixed(2)}</b> exceeds the win condition rating of ${p.finish.toFixed(2)} before early access. The deck can put that extra speed to use in an estimated ${pct(p.coverage)} of starts. This gives ${p.pressure.toFixed(2)} for turn seven. Averaging both windows gives <b>${p.speed.toFixed(2)} speed</b>.`
      :`The opening speed of ${p.opening.toFixed(2)} already fits the deck’s finishing plan.`;
    return `<details class="da-finish-pace"><summary>Speed and win conditions · ${p.speed.toFixed(2)} speed</summary>
      <p class="da-note">${result}</p>
      <p class="da-note">${Object.entries(p.sources).map(([label,v])=>esc(label)+' '+pct(v)).join(' · ')}. The highest estimate counts once because the same hand can appear in several groups.</p>
      ${last?.drawDamage?`<p class="da-note">In ${pct(last.drawDamage)} of starts the commander can enter by turn six and force extra draws that hurt opponents over the next round. This assumes it survives.</p>`:''}
      ${last?.routes?.length?`<table aria-label="Progress toward a finish"><thead><tr><th>Of ${p.trials.toLocaleString()} starts</th>${join(rows,r=>`<th>Turn ${r.turn}</th>`)}</tr></thead>
        <tbody>${join([...(last.seen!=null?[[last.treasureSearch?'Piece, tutor or tap outlet seen':'Piece or tutor seen','seen']]:[]),['Progress without a tutor','direct'],[last.treasureSearch?'First access via search':'First piece via tutor only','search'],['Funded progress','progress'],['All tracked pieces','parts'],['Plus a separate response','response']],([label,key])=>`<tr><th scope="row">${label}</th>${join(rows,r=>`<td>${pct(r[key])}</td>`)}</tr>`)}</tbody></table>
        <p class="da-note">${last.treasureSearch?'Funded progress includes a paid search with a legal target or access to a drawn piece with the required mana.':'Funded progress requires mana for a route that matches a card you drew.'}${last.combined?` Casting both cards of a library-exile pair from hand requires one shared mana pool. Other costs are checked separately.`:' Costs are checked separately.'} A tutor can fill one slot. A search to the top needs another draw. Commanders are available separately.</p>
        ${last.exchange?`<p class="da-note">The commander's discard and artifact exchange add ${pct(last.exchange)} of starts to turn-seven progress. This requires a spare artifact and two loyalty activations on separate turns.</p>`:''}
        <p class="da-note">The last two rows show access to the cards. Paying for setup and holding up an answer can take longer. These percentages do not predict wins.</p>
        ${join(last.routes,r=>`<p class="da-note"><b>${esc(r.name)}</b><br>Turn seven · first piece ${pct(r.progress)} · all tracked pieces ${pct(r.parts)}</p>`)}
        ${libraryEntryEvidence(rows)}
        ${treasureSearchEvidence(rows)}
        ${sameTurnEvidence(last.sameTurn)}`:''}
    </details>`;
  }
  function competitivePower(current){
    const x=current.competitive;
    if(!x?.changes)return '';
    const group=(title,ids)=>{
      const members=new Set(ids);
      const cards=a.known.filter(c=>members.has(c.raw.oracleId));
      const count=cards.reduce((n,c)=>n+c.qty,0);
      return `<details><summary>${title} · ${count}</summary>
        <p class="da-note">${cards.map(c=>esc(c.name)).join(' · ')}</p></details>`;
    };
    return `<div class="da-competitive">
      <h4>Early access <strong>+${x.delta.toFixed(2)} power</strong></h4>
      <p class="da-note"><b>${x.routes.map(esc).join(' · ')}</b></p>
      <p class="da-note">${x.probability < .01 ? (100*x.probability).toFixed(2)+'%' : pct(x.probability)} chance to see a separate card for each of these ${x.setup.length?'four':'three'} roles in the first ten cards. This measures progress toward the line. You still need every piece, the mana and the required setup.</p>
      ${group('Fast mana',x.acceleration)}${group('Responses and protection',x.responses)}
      ${group(esc(x.groups[0]||'Pieces, tutors and support'),x.access)}
      ${x.setup.length?group(esc(x.groups[1]),x.setup):''}
      ${x.colorCards?.length?group('Route cards checked for mana colors',x.colorCards):''}
      ${x.condition?`<p class="da-note">${rulesText(x.condition)}</p>`:''}
      ${x.lines?.length?`<details class="da-route-lines"><summary>Ways to finish · ${x.lines.length}</summary>
        <p class="da-note">Each line is an alternative. Only the strongest early access estimate contributes to power.</p>
        ${x.lines.map(line=>`<p class="da-note"><b>${esc(line.name)}</b>${line.selected?' · Scored route':''}<br>
          ${line.pieces.map(esc).join(' + ')}<br>
          <b>Also needed</b> · ${line.outlets.map(esc).join(' or ')}
          ${line.mana?`<br>Starting mana for the loop · ${rulesText(line.mana)}`:''}
          ${line.selected?'':`<br>${rulesText(line.condition)}`}</p>`).join('')}
      </details>`:''}
      ${x.payments?.length?`<details><summary>Fast mana requirements</summary><p class="da-note">${x.payments.map(esc).join(' ')}</p></details>`:''}
      <p class="da-note">Consistency <b>+${x.changes.consistency.toFixed(2)}</b> · Win conditions <b>+${x.changes.winCondition.toFixed(2)}</b>. Both are included in the weighted score above.</p>
      ${x.fundedAccess?`<p class="da-note da-funded-access">By turn seven, ${pct(x.fundedAccess.seen)} of starts saw a relevant card or search. ${pct(x.fundedAccess.progress)} of all starts also had mana for a matching route. That gives <b>${pct(x.routePayment)} payment coverage</b> among those with access.</p>`:''}
      <p class="da-note">After payment checks, early access closes ${pct(x.fraction)} of each score’s gap to ten. Divide the chance above by itself plus ${pct(x.midpoint)}, the reference for seven cards in each of three separate groups.${x.routePayment!=null?` Use the lower of ${pct(x.colorCoverage)} for mana symbols on curve and ${pct(x.routePayment)} for payment coverage by turn seven. Multiply by ${pct(Math.min(x.colorCoverage,x.routePayment))}.`:x.colorCoverage!=null?` Multiply by ${pct(x.colorCoverage)} for the share of adequately funded casts with the right mana symbols ${x.colorCards?.length?'among the tested route cards':'across the deck'}.`:''}${x.outletAccess?` Multiply by ${pct(x.outletAccess.fraction)} for the share with a searchable or payable outlet on turn ${x.outletAccess.turn}.`:''}</p>
      <p class="da-note">Without early access ${current.basePower.toFixed(2)} · With early access <b>${current.power.toFixed(2)} / 10</b></p>
    </div>`;
  }

  function powerPage(){
    const current=providerData();
    const saved=Object.entries(d.providers);
    const values=provider==='arcmind'?[['By score',current?.scoreBracket],['By restrictions',current?.restrictionBracket]]:
                 provider==='edh'?[['Recommended',current?.recommendedBracket],['Minimum',current?.minimumBracket]]:[];
    const overrides=d.bracketOverride?`<p class="da-note">Your bracket override · ${bracketBadge(d.bracketOverride)}</p>`:'';
    const result=`<div class="da-comparison">${join(saved,([key,s])=>`<button data-source="${key}" aria-pressed="${provider===key}">
        <span>${icon(provider===key?'circle-check':'circle')} ${providers[key]}</span>
        <b>${s.power.toFixed(2)}<small> / 10</small></b><span>${bracketBadge(s.bracket)}</span>
      </button>`)}</div>${overrides}`;
    let evidence='';
    if(current){
      if(values.some(([,v])=>v!=null)){
        evidence=`<div class="da-brackets">${join([...values,['Reported bracket',current.bracket]],([label,n])=>`<span>${label}<b>${n?'B'+esc(n):'—'}</b></span>`)}</div>`;
      }
      const raised=provider==='arcmind'&&Number.isInteger(current.scoreBracket)&&current.restrictionBracket>current.scoreBracket&&current.bracket===current.restrictionBracket;
      if(raised)evidence+=`<p class="da-note">Restrictions raised ArcMind’s bracket from B${current.scoreBracket} to B${current.bracket}.</p>`;
      const findings=Array.isArray(current.restrictions)?current.restrictions.filter(r=>typeof r==='string'&&r.trim()):[];
      if(!findings.length&&typeof current.explanation==='string'&&current.explanation.trim())findings.push(current.explanation);
      if(findings.length)evidence+=`<h3>${providerName()} findings</h3><ul>${join(findings,r=>`<li>${esc(r)}</li>`)}</ul>`;
      if(provider==='local')evidence+=`<details class="da-evidence"><summary>How power is calculated</summary>
        <p class="da-note">Speed ${current.speed.toFixed(2)} × 34% + consistency ${current.consistency.toFixed(2)} × 28% + interaction ${current.interaction.toFixed(2)} × 19% + win conditions ${current.winCondition.toFixed(2)} × 19% = ${current.weightedScore.toFixed(4)}. ${current.modelVersion>=36?'Interaction includes affordable commander saves. The resilience rating has no additional weight.':'Resilience is shown separately.'}</p>
        <p class="da-note">Deckadence scales that total using 29 saved reference decks. ${current.weightedScore.toFixed(4)} × 1.13425 − 0.39538${current.modelVersion>=23 && current.weightedScore*1.13425-.39538>9?' = '+(current.weightedScore*1.13425-.39538).toFixed(3)+'. Above 9, a smooth curve keeps strong decks distinct. The result is':' gives'} <b>${(current.gameChangerBonus?.before??current.power).toFixed(2)} / 10</b>${current.gameChangerBonus?.count?' before the Game Changer bonus':''} after rounding and limits. This is an experimental estimate.</p>
        ${current.gameChangerBonus?`<p class="da-note da-gc-formula">${plural(current.gameChangerBonus.count,'Game Changer')} · ${current.gameChangerBonus.before.toFixed(2)} + ${current.gameChangerBonus.delta.toFixed(2)} = <b>${current.power.toFixed(2)} / 10</b>. The first adds 0.05 below 9. Each additional card adds a little less. Above 9, the bonus scales with the space left to 10. A fast mana card counts once. Card abilities and bracket limits are evaluated separately.</p>`:''}
        ${current.colorReference&&current.manaBase?.colors!=null?`<p class="da-note da-color-credit">When enough mana was available, it covered the required symbols ${pct(current.manaBase.colors)} of the time. Speed and consistency scale untapped mana credit against ${pct(current.colorReference)} in the original sample, up to the usual limits.</p>`:''}
        ${finishPaceEvidence(current.finishPace)}
        ${emptyLibraryEvidence(current.emptyPressure)}
        ${triggerEvidence(current.commanderTrigger)}
        ${Object.keys(current.symbolLimits||{}).length?'<p class="da-note">Some profile scores are limited by missing mana symbols. For costs with enough total mana on curve, Deckadence checks again on turn seven. Open an affected score to see the remaining shortfall.</p>':''}
        ${discountEvidence(current.commanderDiscount)}
        ${competitivePower(current)}
        <p class="da-note">EDHREC rank available for ${current.ranked} of ${current.nonlands} nonlands. ${current.rankContext.staples} cards in the library rank in the top 500. Speed, consistency and resilience use a coverage factor of ${current.rankContext.factor.toFixed(3)}. Select any profile rating and choose See cards to inspect its weights.</p>
        <p class="da-note">Deckadence estimates access by turn seven using natural draws, up to one cheap accelerator and supported free casts. The separate turn estimates show what lands and natural draws alone can support. The bracket accounts for power, Game Changers, supported combos, multiple extra turns and mass land denial.</p>
        ${current.bracketPace?`<p class="da-note da-bracket-pace">Power of 7.90 or higher also needs evidence of a fast start to reach bracket 4 on power alone. By turn five, ${(100*current.bracketPace.chance).toFixed(1)}% of natural draws find separate fast mana, early interaction and progress toward a payoff. The reference is ${(100*current.bracketPace.reference).toFixed(1)}%, based on three separate groups each drawn at least half the time. This measures setup, not wins.</p>`:''}</details>`;
      if(provider==='local'){
        const trial=d.scoreTest&&window.DeckScoreTrial?`<button type="button" class="da-test-score" data-score-test>${icon('right-left')} Test a change</button>`:'';
        const timing=d.scoreTiming?`<button type="button" class="da-test-score" data-score-timing>${icon('clock')} Turn estimates</button>`:'';
        if(trial||timing||current.manaBase)evidence+=`<div class="da-score-tools">${trial}${timing}${manaBaseButton()}</div>`;
      }
      if(current.deckUrl)evidence+=`<a class="button plain text" href="${esc(current.deckUrl)}" target="_blank" rel="noopener noreferrer">View on ${providerName()} ${icon('arrow-up-right-from-square')}</a>`;
    }
    const comparison=saved.length||overrides?`<section class="metric">
      ${heading('scale-balanced',saved.length?'Provider comparison':'Bracket',saved.length?'<small>Current deck</small>':'')}${result}${evidence}</section>`:'';
    return `<div class="da-grid da-power-page">
      <div>${comparison}${changes()}</div><div>${guidancePanel()}${comboPanel()}</div>
      ${profile()}${play()}</div>`;
  }
  function companions(){
    if(!d.companions?.length)return '';
    return `<section class="metric da-companions">${heading('layer-group','Possible companions')}
      <p class="da-note">These sideboard cards have the companion ability. Check their conditions against the starting deck, including your commander.</p>
      ${join(d.companions,raw=>`<details class="da-evidence"><summary>${esc(raw.card_name)}</summary>
        ${raw.notes?.map(n=>`<p class="da-warning">${esc(n)}</p>`).join('')||''}
        ${oracleRules({raw},'da-rules')}</details>`)}</section>`;
  }
  function dataPage(){
    return `<div class="da-grid da-data">${checks()}<section class="metric">${heading('circle-info','What the numbers include')}
      <p class="da-note">Sideboards and maybeboards are excluded.${d.isCommander?' Cards in the command zone count toward deck size and stay out of your opening hand.':''}</p>
      ${a.unknown.some(c=>c.raw.chart)?'<p class="da-note">Detailed charts also include available printing information for cards without Oracle data.</p>':''}
      <p class="da-note">${a.count} of ${sum(a.spells)} identified nonlands have a known mana value. Unknown costs don’t count as zero.</p>
      <p class="da-note">You can always edit and save your deck, even when card data is missing.</p></section>${companions()}</div>
      ${a.notes.length?`<section class="metric da-issues">${heading('list','Data notes',a.notes.some(x=>x.rows?.length)?'<button class="plain text" data-facet="Data notes">Inspect affected cards</button>':'')}
      ${join(a.notes,x=>`<div><strong>${esc(x.title)}</strong> ${esc(x.note)}${x.rows?rowsMarkup(x.rows):''}</div>`)}</section>`:''}`;
  }

  const winTitle=c=>esc(c.name.split(' // ')[0]);
  function evidenceList(rows,expanded=false){
    return `<div class="wp-list">${join(rows,c=>`<details ${expanded?'open':''}>
        <summary>${thumb(c)}<b>${c.qty>1?c.qty+'× ':''}${esc(c.name)}</b>${icon('chevron-down')}</summary>
        <div class="wp-proof">${art(c)}<div><small>${esc(c.raw.type_line)}</small>${oracleRules(c,'da-rules')}</div></div>
      </details>`)}</div>`;
  }
  function winDetail(key){
    if(key.startsWith('g')){
      const group=wins.primary.groups[Number(key.slice(1))];
      show('Supporting cards',note(sum(group.rows)+' '+esc(group.label))+evidenceList(group.rows));
    }else{
      const {title,card,why,allies}=wins.more[Number(key)];
      const rules=title==='Commander damage'?wizardsLink('https://magic.wizards.com/en/formats/commander','Commander damage rules'):'';
      show(title,`<div class="wp-detail">${note(rulesText(why))}${cardReading(card)}
        ${allies.length?'<h3>Supporting cards</h3>'+evidenceList(allies):''}</div>`,rules);
    }
  }
  function winCombos(matches){
    // Keep the first setup visible. Each remaining match has its own result,
    // requirements, payoff and link, even if several loops share a result.
    const render=(m,collapsed=false)=>{
      const {pieces,setup,title,caption,conditional,text,note:pay}=m;
      const open=`<button class="plain text" data-combo="included" data-index="${m.i}">Combo setup ${icon('chevron-right')}</button>`;
      const requirement=d.combos?.included[m.i]?.setupRequirement;
      const result=`<div class="wp-result"><b>${esc(title)}</b><span class="wp-kind ${conditional||requirement?'conditional':''}">${esc(requirement?.label||caption)}</span></div>`;
      const body=`<div class="wp-cpieces">${join(pieces,c=>`<button class="plain" data-inspect="${c.id}">
        ${thumb(c)}<span>${winTitle(c)}</span></button>`)}</div>
        ${setup.length?`<p class="wp-req">${icon('link')} ${setup.map(rulesText).join('<br>')}</p>`:''}
        ${text?`<p>${esc(text)}</p>`:''}
        ${pay?`<button data-inspect="${pay.card.id}" class="plain wp-payoff">
          ${thumb(pay.card)}<span><b>${esc(pay.title)}</b><small>${rulesText(pay.text)}</small></span>${icon('chevron-right')}</button>`:''}
        <div class="wp-combo-foot"><small>Commander Spellbook</small>${open}</div>`;
      if(!collapsed)return result+body;
      return `<details><summary>${icon('puzzle-piece')}<span>${pieces.map(c=>winTitle(c)).join(' + ')}<small>${esc(title)}</small></span>${icon('chevron-down')}</summary>${result}${body}</details>`;
    };
    const total=matchCount();
    return `<section class="metric wp-combo">
      ${heading('puzzle-piece','Combos in this deck',`<span class="wp-count">${matches.length<total?matches.length+' of ':''}${total}</span>`)}
      ${render(matches[0])}
      ${join(matches.slice(1),m=>render(m,true))}
    </section>`;
  }
  function winMain({title,label,summary,pieces,groups}){
    return `<section class="metric wp-main">
      <div class="wp-lead">
        <div class="wp-label">${icon('trophy')} ${esc(label||'Likely win condition')}</div>
        <h2>${esc(title)}</h2>
        <p>${rulesText(summary)}</p>
        ${groups.length?`<div class="wp-groups">${join(groups,(g,i)=>`<button class="plain" data-win-list="g${i}">
          <b>${sum(g.rows)}</b>${esc(g.label)} ${icon('chevron-right')}</button>`)}</div>`:''}
      </div>
      <div class="wp-art">${join(pieces,([c,tag])=>`<button data-inspect="${c.id}" class="plain" aria-label="Read ${esc(c.name)}">
        <span class="wp-crop">${art(c,true)}<span>${icon('magnifying-glass-plus')}</span></span>
        <strong>${winTitle(c)}</strong><small>${esc(tag)}</small>
      </button>`)}</div>
    </section>`;
  }
  function strategySummary(){
    const [main,...secondary]=strategy.themes;
    if(!main)return '';
    const badge=(t,i)=>`<button class="plain ds-theme" data-strategy="theme" data-index="${i}">
        ${esc(t.name)} ${icon('chevron-right')}</button>`;
    const number=(key,label,symbol)=>`<button class="plain ds-count" data-strategy="${key}">
      ${icon(symbol)}<span>${label}</span><b>${sum(main[key])}</b> ${icon('chevron-right')}</button>`;
    return `<section class="metric ds-summary" aria-label="Strategy overview">
      <div class="ds-primary">${icon('chess-knight')}<div><small>Primary archetype</small>${badge(main,0)}</div></div>
      ${secondary.length?`<div class="ds-secondary"><small>Secondary strategies</small><div>${join(secondary,(t,i)=>badge(t,i+1))}</div></div>`:''}
      <div class="ds-totals">${number('enablers','Enablers','gears')}${number('payoffs','Payoffs','bolt')}</div>
    </section>`;
  }
  function strategyPanels(){
    const {pairs,depend,risks,review}=strategy;
    if(!pairs.length)return '';
    const pair=(p,i)=>`<button class="plain ds-pair" data-strategy="pair" data-index="${i}">
      <span class="ds-images">${join(p.cards,thumb)}</span>
      <span><b>${p.cards.map(winTitle).join(' + ')}</b><small>${rulesText(p.text)}</small></span>${icon('chevron-right')}</button>`;
    const findings=depend||risks.length||review.length;
    const supportLink=strategy.support.length?`<button class="plain text da-link" data-strategy="support">View payoff support ${icon('chevron-right')}</button>`:'';
    return `<div class="ds-analysis">
      <section class="metric ds-pairs">
        ${heading('link','Card synergies',`<span class="wp-count">${plural(pairs.length,'example')}</span>`+supportLink)}
        ${join(pairs.slice(0,3),pair)}
        ${pairs.length>3?`<details><summary>More synergies · ${pairs.length-3}</summary>${join(pairs.slice(3),(p,i)=>pair(p,i+3))}</details>`:''}
      </section>
      ${findings?`<section class="metric ds-review">
        ${depend?`<button class="plain ds-depend" data-strategy="depend">
          <span>${icon('crown')} Commander dependency <strong class="ds-level">${depend.level}</strong>${icon('chevron-right')}</span>
          <small>${esc(depend.text)}</small></button>`:''}
        ${risks.length?`<div class="ds-risks">${heading('shield-halved','Strategy weaknesses')}
          ${join(risks,(r,i)=>`<button class="plain ds-risk" data-strategy="risk" data-index="${i}">
            <span><b>${esc(r.title)}</b> ${esc(r.text)}</span>${icon('chevron-right')}</button>`)}</div>`:''}
        ${review.length?`<button class="plain ds-weak" data-strategy="review">
          ${icon('magnifying-glass')} ${plural(review.length,'card')} with low synergy
          <small>Review ${icon('chevron-right')}</small></button>`:''}
      </section>`:''}
    </div>`;
  }
  function strategyDetail(key,i){
    const {themes,pairs,depend,risks,review}=strategy;
    const group=(label,rows)=>rows.length?`<h3>${esc(label)} <span class="wp-count">${sum(rows)}</span></h3>${evidenceList(rows)}`:'';
    const detail=(title,body)=>show(title,`<div class="ds-detail">${body}</div>`);
    if(key==='theme'){
      const t=themes[i];
      detail(t.name,note(rulesText(t.example.text))+group('Enablers',t.enablers)+group('Payoffs',t.payoffs));
    }else if(key==='enablers'||key==='payoffs'){
      const t=themes[0], label=key==='enablers'?'Enablers':'Payoffs';
      detail(t.name+' · '+label,note(rulesText(t.example.text))+evidenceList(t[key]));
    }else if(key==='pair'){
      const p=pairs[i];
      detail('Card synergy',note(rulesText(p.text))+evidenceList(p.cards,true));
    }else if(key==='depend'){
      const play=p=>note(rulesText(p.text))+evidenceList(p.cards);
      const {alternatives,partial,secondary}=depend;
      const shown=new Set([...alternatives,...partial].flatMap(p=>p.cards));
      detail('Commander dependency · '+depend.level,note(esc(depend.text))+
        group('Command zone',depend.leaders)+
        (alternatives.length?'<h3>Without the commander</h3>'+join(alternatives,play):'')+
        (partial.length?'<h3>What still works</h3>'+join(partial,play):'')+
        (secondary?`<h3>Separate strategy · ${esc(secondary.name)}</h3>`+play(secondary.pair):'')+
        group('Other cards that support these interactions',depend.rows.filter(c=>!shown.has(c))));
    }else if(key==='risk'){
      const r=risks[i];
      detail(r.title,note(esc(r.text))+group('Protection to consider',r.answers)+group('Related cards',r.rows));
    }else if(key==='review'){
      const flags=join(review,item=>`<h3>${esc(item.card.name)}</h3>${note(esc(item.text))}${evidenceList([item.card,...item.rows])}`);
      detail('Cards with low synergy',flags);
    }else if(key==='support'){
      const support=join(strategy.support,({card,count},i)=>`<details class="ds-support" data-support="${i}">
        <summary>${thumb(card)}<b>${esc(card.name)}</b><small>${plural(count,'enabler')}</small>${icon('chevron-down')}</summary>
        ${oracleRules(card,'da-rules')}
      </details>`);
      detail('Payoff support',`<h3>${esc(themes[0].name)} · Payoffs</h3>`+support);
    }
  }
  function strategyPage(){
    wins??=window.DeckAnalysisModel.winConditions(a,d.combos,pattern,d.winRequirements);
    strategy??=window.DeckAnalysisModel.deckStrategy(a,wins,pattern);
    const {primary,more,combos}=wins;
    if(!primary&&!combos.length&&!more.length&&!strategy.themes.length){
      return `<div class="da-grid">${play()}${connections()||checks()}</div>`;
    }
    return `<div class="ds-page">
      ${strategySummary()}
      <div class="ds-top">
        ${primary?`<div class="wp-grid">${winMain(primary)}</div>`:''}
        ${strategyPanels()}
      </div>
      ${more.length||combos.length?`<div class="wp-grid ds-finishes">
        ${more.length?`<section class="metric wp-more">
          ${heading('code-branch','Other ways to win',`<span class="wp-count">${more.length}</span>`)}
          ${join(more,({card,title,why},i)=>`<button class="plain wp-row" data-win-list="${i}">
            ${thumb(card)}
            <span><b>${esc(title)}</b><small>${rulesText(why)}</small></span>
            ${icon('chevron-right')}
          </button>`)}
        </section>`:''}
        ${combos.length?winCombos(combos):''}
      </div>`:''}
    </div>`;
  }

  function drawPage(next,reset=true){
    tab=Object.hasOwn(tabs,next)?next:'overview';
    if(tab!=='charts'&&nativeAnalysis.isOpen())nativeAnalysis.close();
    charts.hidden=tab!=='charts';
    panel.hidden=tab==='charts';
    modal.querySelectorAll('#da-nav button').forEach(b=>b.setAttribute('aria-pressed',b.dataset.section===tab?'true':'false'));
    if(tab==='charts') {
      panel.innerHTML='';
      if(!nativeAnalysis.isOpen())nativeAnalysis.open();
    } else {
      panel.innerHTML=({overview,mana:manaPage,roles:rolePage,wins:strategyPage,power:powerPage,lab:labPage,cards:explorer,data:dataPage})[tab]();
      if(tab==='cards')fillExplorer();
    }
    if(reset)scroll.scrollTop=0;

  }

  function setupDeck(deck,preferred){
    d=deck;
    for(const c of d.cards)c.image=imageUrl(c.printing);
    a=compile(d);
    pattern=window.DeckAnalysisModel.playPattern(a,d.providers?.local?.commanderTrigger);
    wins=strategy=null;
    provider=Object.hasOwn(providers,preferred)?preferred:'local';
    axis=0;seen=7;role=0;query=facet=focusCard='';sort='Name';handIndex=0;
    state.group='Types';
    labTarget=3;labRule=labQuery='';labCuts=new Map();labResult=null;
    hand=[];history=[];session=game=null;curveScope='Deck';
    draw();banner();footer();
    $('#da-nav').innerHTML=join(Object.entries(tabs).filter(([key])=>key==='lab'?d.isCommander&&d.guidance?.current?.review:d.isCommander||!['power','wins'].includes(key)),
      ([key,[symbol,text]])=>`<button class="plain" data-section="${key}">${icon(symbol)}${text}${key==='data'&&a.notes.length?'<strong>'+a.notes.length+'</strong>':''}</button>`);
    drawPage('overview');
    $('[data-da=close]').focus({preventScroll:true});
  }
  async function open(){
    if(modal.open)return;
    config.beforeOpen?.();
    const ticket=++sequence;
    deckId=String(config.getDeckId());
    controller=new AbortController();
    previousOverflow=document.body.style.overflow;
    document.body.style.overflow='hidden';
    inHand=false;
    modal.classList.remove('wide','oh-focus');
    modal.setAttribute('aria-labelledby','da-title');
    $('#da-banner').innerHTML=`<h2 id="da-title" class="da-name">Deck Analysis</h2><button class="tiny plain" aria-label="Close analysis" data-da="close" autofocus>${icon('xmark')}</button>`;
    $('#da-nav').replaceChildren();
    $('#da-footer').replaceChildren();
    charts.hidden=true;
    panel.hidden=false;
    panel.innerHTML='<p class="empty" role="status">Reading deck data…</p>';
    modal.showModal();
    try {
      const name=config.getName?.();
      const provider=config.getProvider?.()||'local';
      const entries=config.getCards?.();
      const url=host.dataset.url.replace(/\/0\/analysis$/, '/'+encodeURIComponent(deckId)+'/analysis');
      const response=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},
        signal:controller.signal,body:JSON.stringify({entries,sideboard:config.getSideboard?.(),format:config.getFormat?.()})});
      const deck=await response.json();
      if(ticket!==sequence||!modal.open)return;
      if(!response.ok)throw new Error(deck.error||"Could not read deck data.");
      if(name)deck.name=name;
      setupDeck(deck,provider);
    }catch(error){
      if(ticket!==sequence||!modal.open)return;
      console.error('Deck Analysis',error);
      panel.innerHTML=`<div class="empty" role="alert">Analysis is unavailable. Your deck can still be edited and saved.<br><button data-da="retry">Retry</button></div>`;
    }
  }
  const upgrades=window.DeckUpgrades?.init({root,config,imageUrl,refreshAnalysis(){
    if(modal.open){close();open()}
  }});
  function close(){
    if(!modal.open)return;
    upgrades?.close();
    openingAnalysis?.dispose();
    openingAnalysis=null;
    clearTimeout(inspectTimer);
    clearDrag();
    sequence++;
    controller?.abort();
    if(dialog.open)dialog.close();
    if(nativeAnalysis.isOpen())nativeAnalysis.close();
    modal.close();
    document.body.style.overflow=previousOverflow;
  }
  // Card information opens on top of the report. Escape dismisses one level.
  root.addEventListener('keydown',e=>e.stopPropagation());
  dialog.addEventListener('click',e=>{if(e.target===dialog)dialog.close()});
  // An enabler can appear under many payoffs. Build its card view only
  // when that payoff is expanded, especially in spell-heavy decks.
  dialog.addEventListener('toggle',e=>{
    const row=e.target;
    if(row.open&&row.matches('details[data-support]')&&!row.querySelector('.wp-list')){
      row.insertAdjacentHTML('beforeend',evidenceList(strategy.support[Number(row.dataset.support)].rows));
    }
  },true);
  root.addEventListener('click',e=>{
    const b=e.target.closest('button');
    if(!b||b.closest('#statsModal'))return;
    const {op,page,detail:kind,group,cost,part,card,check}=b.dataset;
    if(b.dataset.move)return moveCard(Number(b.dataset.slot),b.dataset.move);
    if(page==='builder'){close(); config.openBuilder?.(deckId);return}
    if(op==='close'){dialog.close();return}
    if(op==='charts'){dialog.close();drawPage('charts');return}
    if(kind)return detail(kind);
    if(cost!=null)return inspect('Mana value '+bucketName(cost),buckets()[cost]);
    if(group){
      state.group=group;
      $('.compose').outerHTML=composition();
      $('[data-group="'+group+'"]').focus({preventScroll:true});
      return;
    }
    if(part!=null){const p=breakdown(b.dataset.kind).parts[part];return inspect(p.label,p.cards)}
    if(card!=null)return gcDetail(card);
    if(check!=null)return dataDetail(check);
  });
  modal.addEventListener('cancel',e=>{e.preventDefault();if(inHand)returnHand();else close()});
  modal.addEventListener('click',e=>{
    if(e.target===modal){
      const r=modal.getBoundingClientRect();
      if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)close();
      return;
    }
    const b=e.target.closest('button');
    if(!b||b.closest('#statsModal'))return;
    const t=b.dataset;
    clearTimeout(inspectTimer);
    if(t.winList!=null)return winDetail(t.winList);
    if(t.strategy)return strategyDetail(t.strategy,Number(t.index));
    if(t.sim)return openingAnalysis.click(b);
    if(t.slot!=null){
      const i=Number(t.slot);
      if(!e.detail||e.target.closest('.oh-glass'))inspectSlot(i);
      else if(e.detail===1)inspectTimer=setTimeout(()=>{if(b.isConnected)inspectSlot(i)},320);
      return;
    }
    if(t.combo)return comboDetail(t.combo,Number(t.index));
    if(t.lab)return labAction(t.lab,t.id);
    if(t.da==='upgrades'&&d.isCommander){
      const url=host.dataset.url.replace(/\/0\/analysis$/, '/'+encodeURIComponent(deckId)+'/upgrades');
      return upgrades.open(d,url,d.art?host.dataset.art+d.art:a.leaders[0]?.raw.image);
    }
    if(t.da==='guidance')return compareRules();
    if(t.da==='close')return close();
    if(t.da==='retry'){close();open();return}
    if(t.da==='expand'){
      const full=modal.classList.toggle('wide');
      b.innerHTML=icon(full?'compress':'expand');
      b.setAttribute('aria-label',full?'Restore analysis':'Maximize analysis');
      if(tab==='overview')drawPage(tab,false);
    }
    if(t.section){
      drawPage(t.section);
      const current=$('#da-nav [aria-pressed=true]');
      current.focus({preventScroll:true});current.scrollIntoView({block:'nearest',inline:'nearest'});
    }
    if(t.oh)return ohClick(b);
    if(t.manaBase!=null)return showManaBase();
    if(t.scoreTiming!=null)return showTiming();
    if(t.scoreTest!=null){
      const url=host.dataset.url.replace(/\/0\/analysis$/, '/'+encodeURIComponent(deckId)+'/score-test');
      return window.DeckScoreTrial.open({deck:d,url,dialog,show,esc,axes,rampLabel,payoffEvidence,recoveryEvidence,faceDetails,sagaEvidence,removalEvidence,damageEvidence});
    }
    if(t.scoreCards!=null)showScoreCards(Number(t.scoreCards));
    if(t.axis!=null){
      axis=Number(t.axis);$('.da-profile').outerHTML=profile();
      $('[data-axis="'+axis+'"]').focus({preventScroll:true});
    }
    if(t.seen){seen=Number(t.seen);$('.da-odds').outerHTML=landOdds();$('[data-seen="'+seen+'"]').focus({preventScroll:true})}
    if(t.role!=null){
      role=Number(t.role);drawPage('roles',tab!=='roles');$('[data-role="'+role+'"]').focus({preventScroll:true});
    }
    if(t.source){
      provider=t.source;
      const full=modal.classList.contains('wide');banner();
      if(full){const expand=$('[data-da="expand"]');expand.innerHTML=icon('compress');expand.setAttribute('aria-label','Restore analysis')}
      drawPage('power',false);$('[data-source="'+provider+'"]').focus({preventScroll:true});
    }
    if(t.facet){facet=t.facet;query=focusCard='';drawPage('cards')}
    if(t.focusCard){
      focusCard=t.focusCard;
      modal.querySelectorAll('[data-focus-card]').forEach(x=>x.setAttribute('aria-pressed',String(x===b)));
      const c=a.all.find(x=>x.id===focusCard);
      $('#da-reading').innerHTML=cardReading(c);
      if(matchMedia('(max-width:780px)').matches)show(c.name,cardReading(c));
    }
    if(t.inspect!=null){
      const c=a.all.find(x=>x.id===t.inspect);
      if(c)show(c.name,cardReading(c));
    }
    if(t.range!=null)inspect(['0–2 mana','3–4 mana','5+ mana'][t.range],a.priced.filter(c=>[c.mv<3,c.mv>=3&&c.mv<5,c.mv>=5][t.range]));
    if(t.lands)inspect(colors[t.lands]+' · Potential land sources',a.lands.filter(c=>c.raw.produces.includes(t.lands)));
    if(t.pips)inspect(colors[t.pips]+' · Cards with colored costs',a.priced.filter(c=>coloredPips(c.manaCost)[t.pips]));
  });
  modal.addEventListener('change',e=>{
    if(e.target.id!=='oh-mode')return;
    session.changeMode(e.target.value==='duel'?game.seat:'multiplayer');
    updateHand();handPage();$('#oh-mode').focus({preventScroll:true});
  });
  modal.addEventListener('input',e=>{
    const {id,value}=e.target;
    if(id==='lab-query'){
      labQuery=value;
      $('#lab-results').innerHTML=labSearch();
      return;
    }
    if(id==='da-query')query=value;
    else if(id==='da-facet')facet=value;
    else if(id==='da-sort')sort=value;
    else return;
    focusCard='';fillExplorer();$('#da-picks').scrollTop=0;
  });
  if(config.openButtonId)document.getElementById(config.openButtonId)?.addEventListener('click',open);
  return {open,close,isOpen:()=>modal.open};
}
window.DeckAnalysis={init};
})();
