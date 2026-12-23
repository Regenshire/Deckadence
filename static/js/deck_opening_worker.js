/* Commander opening simulations. This worker receives card facts, never images or deck records. */
"use strict";
if(typeof importScripts==='function')importScripts('deck_analysis_model.js?v=9');
const {seededRandom,shuffle,frontText,production,filterAbility,spellCost,entersTapped,payment}=globalThis.DeckAnalysisModel.opening;

const STEPS=5;
const STARTS=500;
const can=(sources,cost)=>cost!=null&&!!payment(sources,[{cost,source:{creature:true}}],false);
const produces=s=>s.mana.join('')+(s.filter?.output.join('')||'');

function permanentCost(card,text){
  // A creature that survives with no counters can enter with X = 0.
  if(card.types.includes('Creature')&&Number(card.raw.toughness)>0&&card.manaCost.includes('{X}')){
    card={...card,manaCost:card.manaCost.replaceAll('{X}','{0}')};
  }
  return spellCost(card,text);
}

function boardCost(card,text){
  if(card.land||card.roles.some(role=>role==='Interaction'||role==='Board wipes'))return null;
  if(card.types.some(k=>['Creature','Artifact','Enchantment','Planeswalker','Battle'].includes(k))){
    return permanentCost(card,text);
  }
  // Positive evidence that a nonpermanent puts something on our battlefield.
  // A card's Tokens tag alone may just refer to a payoff for owning tokens.
  if(!card.types.some(k=>k==='Instant'||k==='Sorcery'))return null;
  if(/\btarget\b|\b(?:its controller|an opponent|they|that player) creates?\b/i.test(text))return null;
  const makesToken=/\bcreate [^.;\n]*\btokens?\b|\b(?:investigate|incubate|amass)\b/i.test(text);
  const putsInPlay=/\bput [^.;\n]*onto the battlefield/i.test(text);
  if(!makesToken&&!putsInPlay)return null;
  return spellCost(card,text,{boardEffect:true});
}

function landOption(card){
  if(card.land)return card;
  if(card.raw.layout!=='modal_dfc')return null;
  const face=card.raw.faces_json?.[1];
  if(!face||!/\bLand\b/.test(face.type_line))return null;
  const sub=face.type_line.split(/\s+[—–-]\s+/)[1]?.split(/\s+/)||[];
  return {land:true,name:face.face_name,sub,types:['Land'],raw:{text:face.oracle_text}};
}

function source(card,id,identity){
  const text=frontText(card);
  const mana=production(card,text,identity),filter=filterAbility(text);
  const cost=boardCost(card,text);
  return {card,id,text,mana,filter,cost,creature:card.types.includes('Creature'),
    rock:!card.land&&!!cost&&!!(mana.length||filter),
    cheap:!!cost&&cost.length<=2,
    ramp:!card.land&&card.roles.includes('Ramp')&&card.mv!=null&&card.mv<=2};
}

function prepare(cards,identity){
  const facts=cards.map((card,id)=>{
    const face=landOption(card);
    return {...source(card,id,identity),land:face&&source(face,id,identity)};
  });
  for(const {land} of facts){
    if(!land)continue;
    const {text}=land;
    const choice=text.match(/\{T\}: Add \{([WUBRG])\} or one mana of the chosen color/i);
    if(choice&&/choose a color other than/i.test(text))land.base=choice[1];
    land.potential=land.base?identity:produces(land);
    const search=text.match(/search your library for (?:a|an) (basic land|(?:Plains|Island|Swamp|Mountain|Forest)(?: or (?:Plains|Island|Swamp|Mountain|Forest))?) card, put it onto the battlefield( tapped)?/i);
    if(!search||!/(?:^|\n)[^:\n]*sacrifice [^:\n]*: search/i.test(text)||/\{[0-9]+\}[^:\n]*: search/i.test(text))continue;
    const types=search[1].toLowerCase().split(' or ');
    const targets=facts.filter(c=>c.card.land&&(types[0]==='basic land'?
      /\bBasic\b/.test(c.card.raw.type_line):c.card.sub.some(s=>types.includes(s.toLowerCase()))));
    land.fetch={ids:new Set(targets.map(c=>c.id)),tapped:!!search[2]};
    land.potential=targets.map(c=>produces(c.land)).join('');
  }
  return facts;
}

function deal(facts,random,settings){
  const deck=shuffle(facts.slice(),random);
  const hand=deck.splice(0,7);
  const lands=hand.filter(s=>s.land);
  const issues=[];
  if(lands.length<settings.lo)issues.push('Too few lands');
  if(lands.length>settings.hi)issues.push('Too many lands');
  if(settings.early&&!hand.some(c=>c.cheap))issues.push('No board play for 2 mana or less');
  if(settings.ramp&&!hand.some(c=>c.ramp))issues.push('No ramp for 2 mana or less');
  if(settings.required.some(k=>!lands.some(s=>s.land.potential.includes(k))))issues.push('Missing a selected color');
  return {hand,n:lands.length,issues,deck};
}

function chooseLand(held,deck,board,missing,context,turn,aim){
  const options=held.filter(c=>c.land);
  const need=missing.find(k=>!options.some(c=>!c.land.base&&!c.land.fetch&&produces(c.land).includes(k)))||missing[0];
  let best=null;
  for(const option of options){
    const land=option.land;
    let src=land,choice='',take=-1;
    if(land.fetch){
      const valid=c=>land.fetch.ids.has(c.id);
      if(need)take=deck.findIndex(c=>valid(c)&&produces(c.land).includes(need));
      if(take<0)take=deck.findIndex(valid);
      if(take>=0){
        src=deck[take].land;
        choice=src.card.name;
      }
    }else if(land.base){
      choice=[need,...missing,...context.pips].find(k=>k&&k!==land.base&&k!=='C')||'';
      src={...land,mana:[land.base+choice]};
    }
    // Assume life is available for optional untaps in the opening turns.
    const canPayLife=/you may pay \d+ life\. If you don.t, it enters tapped/i.test(src.text);
    const tapped=land.fetch?.tapped||(!canPayLife&&entersTapped(src,board));
    const available=tapped?board:board.concat(src);
    // Use only the cards seen so far. Playing a modal land spends that copy.
    let value=aim&&can(available,context.target)?500:0;
    if(turn<=2&&held.some(c=>c!==option&&can(available,c.cost)))value+=65;
    if(held.some(c=>c!==option&&c.rock&&can(available,c.cost)))value+=27;
    value+=missing.filter(k=>produces(src).includes(k)).length*7
      +(tapped?(turn<3?3:-1):2)+(src.mana.length?2:0);
    if(!best||value>best.value)best={option,src,choice,take,tapped,value};
  }
  return best;
}

function play(start,random,context){
  const {pips,target,generic,command}=context;
  const held=start.hand.slice(),deck=start.deck,board=[],rows=[],access={};
  const leaders=command.slice();
  let by=0,played=0,enough=0;
  for(let t=1;t<=STEPS;t++){
    const draw=deck.shift();
    if(draw)held.push(draw);
    const prior=board.map(produces).join('');
    const missing=pips.filter(k=>!prior.includes(k));
    const top=chooseLand(held,deck,board,missing,context,t,!by);
    if(top){
      if(top.take>=0){deck.splice(top.take,1);shuffle(deck,random)}
      held.splice(held.indexOf(top.option),1);
      played++;
      if(!top.tapped)board.push(top.src);
    }
    if(!by&&can(board,target))by=t;
    if(!enough&&(by||can(board,generic)))enough=t;
    for(const k of pips)if(!access[k]&&can(board,[k]))access[k]=t;

    // Take a single board-building play. A mana creature or tapped rock will
    // first contribute on the following turn. Never spend the same card twice.
    let spell;
    if(!by){
      const quality=s=>missing.filter(k=>produces(s).includes(k)).length*5+s.mana.length;
      spell=held.filter(s=>s.rock&&can(board,s.cost)).sort((a,b)=>quality(b)-quality(a))[0];
    }
    if(!spell&&t<=2)spell=leaders.find(s=>can(board,s.cost))||held.find(s=>can(board,s.cost));
    if(spell){
      const pool=leaders.includes(spell)?leaders:held;
      pool.splice(pool.indexOf(spell),1);
      if(spell.rock)board.push(spell);
    }
    if(top?.tapped)board.push(top.src);
    rows.push({draw:draw?.id,played,land:top?.option.id,choice:top?.choice,
      tapped:!!top?.tapped,rock:spell?.rock&&spell.id>=0?spell.id:null,play:!!spell});
  }
  return {by,enough,access,rows};
}

function runStarts({cards,leaders,leaderIndex=0,identity,settings,seed}){
  if(cards.length<7)throw new RangeError('A full opening hand requires seven cards.');
  const facts=prepare(cards,identity);
  const leader=leaders[leaderIndex];
  const target=leader?permanentCost(leader,frontText(leader)):null;
  const command=leaders.map((c,i)=>source(c,-1-i,identity));
  const context={pips:[...identity],target,generic:target?.map(()=>'*'),command};
  const random=seededRandom(seed);
  const trials=[];
  for(let i=0;i<STARTS;i++){
    const key=Math.floor(random()*4294967296),game=seededRandom(key);
    const first=deal(facts,game,settings);
    const final=first.issues.length?deal(facts,game,settings):first;
    const group=final.issues.length?'again':first===final?'first':'free';
    const result=group==='again'?null:play(final,game,context);
    trials.push({key,group,first:first.hand.map(c=>c.id),n:first.n,hand:final.hand.map(c=>c.id),lands:final.n,
      issues:final.issues,before:first.issues,result});
  }
  return {trials,manaNeeded:target?.length??null};
}

if(typeof importScripts==='function'){
  self.onmessage=({data})=>{
    const start=performance.now();
    const results=runStarts(data);
    self.postMessage({...results,elapsed:performance.now()-start});
  };
}else if(typeof module!=='undefined'){
  module.exports={runStarts};
}
