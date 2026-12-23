/* Deck-only calculations. No scoring weights or bracket assignment. */
(function (global) {
"use strict";
const model = global.DeckadenceAnalysisModel;
const sum = rows => rows.reduce((n,c) => n+c.qty,0);
const leader = c => ["commander","partner"].includes(c.raw.role);

// The local Oracle Tag index supplies curated evidence. These narrower
// rules fill gaps (e.g. one-shot tokens) or work offline before first sync.
const patterns = {
  "Ramp": /\badd (?:\{[WUBRGC0-9X]+\}|(?:one|two|three|four|five|six|x|an amount of) mana)|\bcreate [^.;]*?\btreasure tokens?|\bspells? you cast [^.;]*cost [^.;]*less|\bplay (?:an|two) additional lands?|\bput (?:a|up to \w+) land cards? from your hand onto the battlefield/i,
  "Card draw": /\bdraw (?:a|an additional|two|three|four|five|six|seven|x|that many|\d+) cards?\b|\bdraw cards equal to/i,
  "Interaction": /\b(?:destroy|exile|counter|return|tap) (?:up to (?:one|two|three) )?(?:another )?target\b(?![^.,;]*(?:you control|your graveyard))|\btarget (?:opponent|player) sacrifices|\bdeals? [^.;]*?damage to (?:any|(?:up to \w+ )?target)|\btarget creature gets -/i,
  "Board wipes": /\b(?:destroy|exile|return) (?:all|each|every) (?!cards? (?:in|from)|the cards|creatures? (?:in|from))[^.;]*(?:creature|artifact|enchantment|permanent|planeswalker|land)s?\b|\bdamage to each (?:other )?creature|\ball creatures [^.;]*get -/i,
  "Protection": grantsProtection,
  "Tutors": null, // Classified alongside land searches below.
  "Recursion": /\b(?:return|cast|play|put) [^.;\n]*?(?:from|in) your graveyard|\b(?:flashback|unearth|escape)\b/i,
  "Tokens": /\bcreate(?:s)? [^.;\n]*\btokens?\b|\btwice that many [^.;\n]*tokens?\b|\b(?:investigate|populate|incubate|amass)\b/i
};

// An inherent keyword describes the card itself. Look for an effect that
// actually protects a player, a target, an attached permanent or a group.
function grantsProtection(line) {
  const recipient = /\b(?:target (?!opponent\b)|equipped |enchanted |attached |another |other |you (?:also )?(?:gain|have)|\w+s (?:you control|gain|have)|commander creatures? )/i;
  if (!recipient.test(line)) return false;
  return /\b(?:gain|gains|has|have)\b[^.;]*?\b(?:hexproof|indestructible|shroud|ward|protection from)\b/i.test(line) ||
    /\bphases? out\b|\bput [^.;]*shield counters? on\b|\b(?:can.t|cannot) be (?:the )?targets? of\b/i.test(line);
}

function searchRoles(line, land, add) {
  // Parse the requested object, not the destination or a later sentence.
  // Basic land subtypes can appear alone or in lists (e.g. Farseek).
  for (const match of line.matchAll(/\bsearch your library(?: and\/or graveyard)? for ([^.;\n]+)/gi)) {
    const target = match[1].split(/, (?:then |reveal |put |shuffle |exile |and put |where )/i)[0];
    if (!/\bcards?\b/i.test(target)) continue;
    const findsLand = /\b(?:land|Plains|Island|Swamp|Mountain|Forest|Wastes)\b/i.test(target);
    const other = /\b(?:nonland|artifact|enchantment|creature|planeswalker|instant|sorcery|battle|card named)\b/i.test(target);
    if (!findsLand || other) add('Tutors',line);
    if (findsLand && !land && (!other || /\bor\b/i.test(target))) add('Ramp',line);
  }
}

function roleFaces(raw, card) {
  const faces = raw.faces_json;
  if (Array.isArray(faces) && faces.some(f=>f.oracle_text)) {
    return faces.map(f=>({land:/\bLand\b/i.test(f.type_line || ''), text:f.oracle_text || ''}));
  }
  return [{land:card.land, text:raw.text || ''}];
}

function classify(raw, card) {
  if (raw.unknown || card.token) return {};
  const evidence = {};
  const tags = raw.roleTags || {};
  const faces = roleFaces(raw,card);
  const landOption = faces.some(f=>f.land);
  const rules = faces.map(f=>f.text).join('\n');
  const add = (role,line) => { evidence[role] ??= {line:line.trim()}; };
  for (const role of Object.keys(patterns)) {
    let slug = tags[role]?.[0];
    if (!slug) continue;
    // Oracle tags apply to the whole card. When a face is a land, require
    // independent ramp text on a nonland face rather than using its mana tap.
    if (role==='Ramp' && landOption) continue;
    if (role==='Ramp' && tags.Ramp.includes('land-ramp') && !tags['Land search'] &&
        !/\b(?:lands?|plains|islands?|swamps?|mountains?|forests?|deserts?)\b/i.test(rules)) {
      // Gaining control of any permanent or returning one from a graveyard
      // can get a land incidentally. Require a separate mana effect.
      if (!patterns.Ramp.test(rules)) continue;
      slug = tags.Ramp.find(s=>s!=='land-ramp') || slug;
    }
    if (role==='Tutors') {
      if (tags['Land search'] && tags.Tutors.every(s=>s.startsWith('tutor-to-'))) continue;
      if (/search (?:target |an? )?(?:opponent|player)['’]s library/i.test(rules) && !/search your library/i.test(rules)) continue;
    }
    evidence[role] = {slug};
  }
  if (tags['Land search'] && !landOption) evidence.Ramp ||= {slug:tags['Land search'][0]};
  // Prefer the catalog over a loose text match. One-shot token creation
  // has no comprehensive parent tag, so keep a separate test for it.
  const indexed = raw.roleTags != null;
  for (const {land,text} of faces) {
    const sentences = text.replace(/\([^()]*\)/g,"").split(/(?<=[.!?])\s+|\n/);
    for (const line of sentences) {
      if (/^(?:each opponent|(?:an|target) opponent)\s*(?:draws?|creates?|adds?)/i.test(line)) continue;
      if (!indexed || (landOption && !land)) searchRoles(line,land,add);
      for (const [role,pattern] of Object.entries(patterns)) {
        if (indexed && role!=='Tokens' && !(role==='Ramp' && landOption && !land)) continue;
        if (!pattern || (role==='Ramp' && land) || evidence[role]) continue;
        if (role==='Tokens' && /(?:opponent|controller|that player|they|its owner|target player) (?:may )?creates? |if (?:you|an opponent) would create/i.test(line)) continue;
        if (role==='Card draw' && /\b(?:whenever you|if you would|the next time you|each time you|when you) draw\b/i.test(line)) continue;
        if (role==='Interaction' && /exile [^.;]*target[^.;]*[,]? then return|exile [^.;]*target[^.;]*you control/i.test(line)) continue;
        if (role==='Board wipes' && /from (?:all |your |a |their )?graveyards?|exile all creatures you control/i.test(line)) continue;
        if (role==='Protection' && /phases? out/i.test(line) && !/you control/i.test(line)) continue;
        if (role==='Protection' && line.includes(raw.card_name) && /\bhas (?:hexproof|ward|shroud|indestructible)\b/i.test(line) && !/target|other (?:creatures|permanents)/i.test(line)) continue;
        if (typeof pattern === 'function' ? pattern(line) : pattern.test(line)) add(role,line);
      }
    }
  }
  return evidence;
}
function compile(d) {
  const all = d.cards.map((raw,idx)=>{
    const c=model.normalize({...raw,entryId:idx});
    // The shared chart model recognizes basic lands by name. This report
    // must not infer a land from the name of a missing or custom printing.
    if (raw.unknown) c.land=false;
    const evidence=classify(raw,c);
    const roles=Object.keys(patterns).filter(role=>evidence[role]);
    return {...c,raw,roles,evidence};
  }).filter(c=>c.qty>0);
  const tokens = all.filter(c=>c.token);
  const deck = all.filter(c=>!c.token);
  const known = deck.filter(c=>!c.raw.unknown);
  const spells = known.filter(c=>!c.land);
  const priced = spells.filter(c=>c.mv!=null);
  const total=sum(deck), count=sum(priced);
  const cost=priced.reduce((n,c)=>n+c.mv*c.qty,0);
  const leaders=deck.filter(leader);
  const uncapped=d.isCommander&&leaders.some(c=>!c.raw.unknown&&/a deck with this commander has no maximum deck size/i.test(c.raw.text));
  const validSize=uncapped?total>=100:total===100;
  const issues=[
    {title:'Deck size',value:d.isCommander?`${total} / 100${uncapped?'+':''}`:String(total),bad:d.isCommander && !validSize,
     note:!d.isCommander?'Includes the current main deck.':uncapped?'This commander allows a deck of 100 or more cards.':total===100?'Includes the commander and main deck.':`${Math.abs(100-total)} ${Math.abs(100-total)===1?'card':'cards'} ${total>100?'over':'short of'} the 100-card target. You can keep editing and save at any size.`},
    {title:'Cards identified',value:`${sum(known)} / ${total}`,rows:deck.filter(c=>c.raw.unknown),
     note:'Unidentified cards count toward deck size. They are excluded from the overview totals for types, costs and Game Changers.'},
    {title:'Printings matched',value:`${sum(deck.filter(c=>!c.raw.printingMissing))} / ${total}`,rows:deck.filter(c=>c.raw.printingMissing),
     note:'The printing could not be found in your card catalog.'},
    {title:'Nonland mana values',value:`${count} / ${sum(spells)}`,rows:spells.filter(c=>c.mv==null),
     note:'Nonlands without a mana value stay in the card counts and are left out of the curve and average.'}
  ];
  if (tokens.length) {
    issues.push({title:"Tokens and emblems",value:String(sum(tokens)),rows:tokens,
      note:"These printings are excluded from deck size, charts and opening hands. Check the printing in Deck Builder if you meant to include a regular card."});
  }
  const digital=known.filter(c=>c.raw.paper===false);
  if(digital.length)issues.push({title:'Digital only',value:String(sum(digital)),rows:digital,
    note:'These cards only have digital printings in this catalog.'});
  if (d.isCommander && !leaders.some(c=>c.raw.role==='commander')) {
    issues.push({title:"Commander",value:"Not set",bad:true,note:"Choose a commander in Deck Builder to keep it out of your opening hand."});
  }
  for(const check of d.construction||[]){
    const indices=new Set(check.indices.map(String));
    const rows=known.filter(c=>indices.has(c.id));
    if(rows.length)issues.push({title:check.title,note:check.note,rows,value:String(sum(rows))});
  }
  issues.forEach(x=>{if(x.rows)x.bad=!!x.rows.length});
  return {all,tokens,leaders,known,spells,priced,total,count,lands:known.filter(c=>c.land),unknown:deck.filter(c=>c.raw.unknown),
    changes:known.filter(c=>c.raw.category),avg:count?(cost/count).toFixed(2):'—',issues,notes:issues.filter(x=>x.bad)};
}

// The lab only changes counts in this projection. The analysis snapshot,
// provider reports, command zone and opening-hand library stay intact.
function bracketPreview(deck,analysis,target,excluded=new Map()){
  const {current,listed,fast}=deck.guidance;
  const offset=target-1;
  const locked=new Set(analysis.leaders);
  const rows=analysis.all.filter(c=>!c.token).map(card=>{
    const fixed=locked.has(card);
    const take=excluded.get(card.id);
    const cut=!fixed&&Number.isInteger(take)?Math.min(card.qty,Math.max(0,take)):0;
    return {card,fixed,cut,left:card.qty-cut};
  });
  const byIndex=new Map(rows.map(row=>[row.card.id,row]));
  const byOracle=new Map();
  for(const row of rows){
    const id=row.card.raw.oracleId;
    if(!id||row.card.raw.unknown)continue;
    if(!byOracle.has(id))byOracle.set(id,[]);
    byOracle.get(id).push(row);
  }
  const cuts=rows.filter(row=>row.cut);
  const removed=cuts.reduce((n,row)=>n+row.cut,0);
  const missing=rows.reduce((n,r)=>n+(r.card.raw.unknown||!r.card.raw.oracleId?r.left:0),0);
  const incomplete=missing>0||analysis.total===removed;
  const fromIndices=ids=>ids.map(i=>byIndex.get(String(i))).filter(Boolean);
  const effects=key=>(deck.patterns||[]).filter(p=>p.kind===key);
  const variants=new Map((deck.combos?.included||[]).map((v,i)=>[v.id,i]));
  const pairs=(deck.combos?.pairs||[]).map(({ids,variant})=>{
    const pieces=ids.map(id=>byOracle.get(id)||[]);
    return {ids,variant,index:variants.get(variant),rows:pieces.flat(),
      intact:pieces.every(copies=>copies.some(r=>r.left>0))};
  });
  const checked=!!deck.combos?.identified&&pairs.length===deck.combos.pairCount;
  const checks=[
    {key:'total',title:'Game Changers',cap:current.limits[offset],rows:fromIndices(listed)},
    {key:'fast',title:'Permanent Fast Mana',cap:current.fast[offset],rows:fromIndices(fast)},
    ...[['land','Mass land denial'],['turn','Extra turns']].map(([key,title])=>{
      const matches=effects(key);
      return {key,title,rows:fromIndices(matches.map(p=>p.index)),matches};
    }),
    {key:'pair',title:'Two-card combos',rows:[...new Set(pairs.flatMap(p=>p.rows))],pairs}
  ];
  for(const check of checks){
    const {key,cap}=check;
    const pair=key==='pair';
    check.before=pair?pairs.length:check.rows.reduce((n,r)=>n+r.card.qty,0);
    check.after=pair?pairs.filter(p=>p.intact).length:check.rows.reduce((n,r)=>n+r.left,0);
    const numeric=cap!==undefined;
    const restricted=numeric?cap!==null:current.review[key].includes(target);
    if(pair&&!checked)check.before=check.after=null;
    if(!restricted)check.status='open';
    else if(check.after==null)check.status='unavailable';
    else if(numeric&&check.after>cap)check.status='over';
    else if(!numeric&&check.after)check.status='review';
    else if(incomplete)check.status='partial';
    else check.status=numeric?'within':'clear';
  }
  const count=status=>checks.filter(c=>c.status===status).length;
  return {rows,cuts,removed,missing,remaining:analysis.total-removed,checks,
    over:count('over'),review:count('review'),partial:count('partial')+count('unavailable')};
}

function library(cards){
  return cards.filter(c=>!c.token&&!leader(c)).flatMap(c=>Array(c.qty).fill(c));
}
function choose(n,k) {
  if(k<0||k>n)return 0;
  let out=1;
  for(let i=1;i<=Math.min(k,n-k);i++)out=out*(n+1-i)/i;
  return out;
}
function probabilities(n,k,r) {
  return Array.from({length:r+1},(_,i)=>choose(k,i)*choose(n-k,r-i)/choose(n,r));
}

// A simulation stores one seed per game. Practice uses the same shuffles, including
// the free mulligan, without keeping 500 complete libraries in the dialog.
function seededRandom(seed){
  // Mulberry32. Mix each output before using it as a new game's seed.
  let state=seed>>>0;
  return ()=>{
    state=(state+0x6D2B79F5)>>>0;
    let x=Math.imul(state^(state>>>15),state|1);
    x^=x+Math.imul(x^(x>>>7),x|61);
    return ((x^(x>>>14))>>>0)/4294967296;
  };
}
function shuffle(deck,random){
  for(let i=deck.length-1;i>0;i--){
    const j=Math.floor(random()*(i+1));
    [deck[i],deck[j]]=[deck[j],deck[i]];
  }
  return deck;
}

// One practice game owns its entire library. Index selections distinguish
// physical copies even when the deck model shares a card object.
function openingSession(cards,mode='multiplayer',random=Math.random,leaders=[],seat=mode==='draw'?'draw':'play'){
  const size=Math.min(cards.length,7);
  let opening,stock,selected,bottom,kept,mulligans,live;
  const undo=[];
  const firstDraw=()=>mode==='play'?2:1;
  function resetTable(){
    // A slot belongs to one physical card for the entire game. Drawing a card
    // never renumbers an earlier play or either commander.
    const commanders=leaders.map((_,i)=>opening.length+i);
    live={cards:[...opening,...leaders],held:opening.map((_,i)=>i),commanders,command:commanders.slice(),
      field:[],grave:[],rows:[],turn:kept?firstDraw()-1:0,steps:[],draws:[],arrived:[],drawn:[],choices:[]};
    undo.length=0;
  }
  function deal(count){
    const deck=shuffle(cards.slice(),random);
    opening=deck.slice(0,size);
    stock=deck.slice(size);
    selected=[];bottom=[];kept=false;mulligans=count;
    resetTable();
  }
  deal(0);
  const due=()=>Math.max(0,mulligans-(mode==='multiplayer'?1:0));
  const canMulligan=()=>!kept&&size===7&&due()<size;
  const snapshot=()=>Object.fromEntries(Object.entries(live).map(([key,value])=>[key,Array.isArray(value)?value.slice():value]));
  function remember(){
    undo.push(snapshot());
    if(undo.length>40)undo.shift();
  }
  const left=()=>stock.length+bottom.length-(live.cards.length-opening.length-leaders.length);
  function take(mill,step=false){
    const i=live.cards.length;
    const at=i-opening.length-leaders.length;
    const card=at<stock.length?stock[at]:bottom[at-stock.length];
    live.cards.push(card);
    live.arrived[i]=live.turn;
    if(mill)live.grave.unshift(i);
    else{
      live.held.push(i);
      live.draws.push(card);
      live.drawn[i]=live.turn;
      if(step)live.steps[live.turn]=i;
    }
  }
  const zone=i=>['held','command','field','grave'].find(key=>live[key].includes(i));
  function transfer(i,from,to){
    live[from].splice(live[from].indexOf(i),1);
    if(to==='grave')live.grave.unshift(i);
    else live[to].push(i);
    live.arrived[i]=live.turn;
  }
  function play(i){
    const spell=live.cards[i].types?.some(t=>t==='Instant'||t==='Sorcery');
    transfer(i,zone(i),spell?'grave':'field');
  }
  function apply(row){
    if(!live.turn||live.turn>5||live.rows.length>=live.turn)return;
    const ids=[row?.land,...(row?.cast||[])].filter(i=>i!=null);
    if(row&&new Set(ids).size===ids.length&&ids.every(i=>['held','command'].includes(zone(i)))){
      ids.forEach(play);
      if(row.choice)live.choices[row.land]=row.choice;
      live.rows.push(row);
    }else live.rows.push({title:'Pass',description:'Passed the turn.',cast:[],spent:0});
  }
  function canMove(i,to){
    if(!kept)return false;
    const from=zone(i);
    if(!from||from===to)return false;
    if(to==='play')return from==='held'||from==='command';
    if(to==='command')return live.commanders.includes(i);
    if(to==='field')return from==='grave'&&!live.cards[i].types?.some(t=>t==='Instant'||t==='Sorcery');
    if(to==='held')return from==='grave'||from==='field';
    return to==='grave'&&(from==='field'||from==='held');
  }
  return {
    state(){
      return {...snapshot(),mode,seat,kept,mulligans,canMulligan:canMulligan(),due:kept?0:due(),selected:selected.slice(),
        opening:opening.slice(),left:left(),firstDraw:firstDraw(),canUndo:!!undo.length};
    },
    changeMode(value){
      if(kept||mulligans||!['multiplayer','play','draw'].includes(value))return;
      mode=value;
      if(value!=='multiplayer')seat=value;
    },
    changeSeat(value){
      if(undo.length||!['play','draw'].includes(value))return;
      seat=value;
      if(mode!=='multiplayer')mode=value;
      if(kept)live.turn=firstDraw()-1;
    },
    mulligan(){
      if(canMulligan())deal(mulligans+1);
    },
    toggle(i){
      if(kept||!Number.isInteger(i)||!opening[i])return;
      if(selected.includes(i))selected=selected.filter(k=>k!==i);
      else if(selected.length<due())selected.push(i);
    },
    keep(){
      if(kept||selected.length!==due())return;
      bottom=selected.map(i=>opening[i]);
      opening=opening.filter((c,i)=>!selected.includes(i));
      selected=[];kept=true;
      resetTable();
    },
    // A draw step commits the pending line before revealing the next card.
    draw(row){
      if(!kept||!left())return;
      remember();
      apply(row);
      live.turn++;
      take(false,true);
    },
    playTurn(row){
      if(!kept||!live.turn||live.turn>5||live.rows.length>=live.turn)return;
      remember();
      apply(row);
    },
    effect(mill=false){
      if(!kept||!live.turn||!left())return;
      remember();
      take(mill);
    },
    canMove,
    move(i,to){
      if(!canMove(i,to))return;
      remember();
      // Starting with a manual action still takes the first draw step once.
      if(!live.turn){
        live.turn=1;
        if(left())take(false,true);
      }
      if(to!=='play'){
        transfer(i,zone(i),to);
        return;
      }
      play(i);
      // The player takes over for this turn. Don't spend the same mana
      // again by also applying the suggested line on the next draw.
      if(live.turn>5)return;
      const row=live.rows[live.turn-1];
      const land=live.cards[i].land&&row?.land==null;
      const cast=[...(row?.cast||[])];
      if(!land)cast.push(i);
      live.rows[live.turn-1]={land:land?i:row?.land,cast,spent:null,
        title:'Manual plays',description:'You played these cards. Suggestions resume next turn.'};
    },
    undo(){
      if(undo.length)live=undo.pop();
    },
    // Unknown order above the chosen bottom. Once the random part runs
    // out, each remaining position is known, even for a very short deck.
    odds(){
      const remaining=stock.slice(Math.max(0,stock.length+bottom.length-left()));
      const known=bottom.slice(Math.max(0,bottom.length-left()));
      if(remaining.some(c=>c.raw.unknown)||known.some(c=>c.raw.unknown))return null;
      const lands=remaining.filter(c=>c.land).length;
      const chances=[1,2,3].slice(0,left()).map(n=>{
        const top=Math.min(remaining.length,n);
        if(known.slice(0,n-top).some(c=>c.land))return 1;
        return 1-probabilities(remaining.length,lands,top)[0];
      });
      return {chances,lands:lands+known.filter(c=>c.land).length};
    }
  };
}

/* Opening plays are examples using visible cards, never simulated draws.
   Indices refer to physical copies in [...hand, ...leaders]. */

const basics={Plains:'W',Island:'U',Swamp:'B',Mountain:'R',Forest:'G',Wastes:'C'};
const colors='WUBRG';
const frontText=c=>c.raw.faces_json?.[0]?.oracle_text ?? c.raw.text ?? '';

// A slot produces one mana. Multiple colors on a slot are alternatives.
// Only count direct tap abilities. Filter costs, fetches and other players'
// lands cannot be treated as unconditional sources of every listed color.
function production(c,text,identity) {
  if(c.raw.unknown || (!c.land&&!c.types.some(t=>['Artifact','Creature','Enchantment'].includes(t))))return [];
  const choices=new Set(c.land?c.sub.filter(s=>Object.hasOwn(basics,s)).map(s=>basics[s]):[]);
  if(c.land&&Object.hasOwn(basics,c.name))choices.add(basics[c.name]);
  let multiple=[];
  for(const [,ability,rest] of text.matchAll(/^\(?\{T\}: Add ([^.\n]+)\.([^\n]*)/gim)){
    if(/spend (?:this|that) mana only|activate only|only to cast/i.test(rest))continue;
    if(/^one mana of any color in your commander['’]s color identity$/i.test(ability)){
      for(const k of colors)if(identity.includes(k))choices.add(k);
    }else if(/^one mana of any color$/i.test(ability)){
      for(const k of colors)choices.add(k);
    }else if(/^\{[WUBRGC]\}(?:(?:, |,? or )\{[WUBRGC]\})*$/.test(ability)){
      for(const k of ability.match(/[WUBRGC]/g))choices.add(k);
    }else if(/^(?:\{[WUBRGC]\}){2,4}$/.test(ability)){
      multiple=ability.match(/[WUBRGC]/g);
    }
  }
  if(multiple.length&&!choices.size)return multiple;
  return choices.size?[[...choices].join('')]:[];
}

// Signets and filter lands turn a mana from another source into two.
// Keep the activation cost separate from the spell it helps to cast.
function filterAbility(text){
  const fixed=text.match(/^\{1\}, \{T\}: Add \{([WUBRG])\}\{([WUBRG])\}\.$/m);
  if(fixed)return {input:'*',output:fixed.slice(1)};
  const flexible=text.match(/^\{([WUBRG])\/([WUBRG])\}, \{T\}: Add \{\1\}\{\1\}, \{\1\}\{\2\}, or \{\2\}\{\2\}\.$/m);
  if(!flexible)return null;
  const pair=flexible[1]+flexible[2];
  return {input:pair,output:[pair,pair]};
}

// Exclude variable costs, special payments and plays that depend on a target.
function spellCost(c,text,{boardEffect=false}={}) {
  if(c.land || c.raw.unknown || c.sub.includes('Aura') ||
     !/^(?:\{(?:\d{1,2}|[WUBRGC](?:\/[WUBRGC])?)\})+$/.test(c.manaCost) ||
     /as an additional cost to cast|cast (?:this spell|[^\n]+) only if|can.t cast this spell unless/i.test(text))return null;
  if(!boardEffect&&c.types.some(t=>t==='Instant'||t==='Sorcery') &&
     (/\btarget\b/i.test(text)||!c.roles.some(r=>['Ramp','Card draw','Tokens'].includes(r))||
      c.roles.some(r=>['Interaction','Board wipes'].includes(r))))return null;
  return [...c.manaCost.matchAll(/\{([^}]+)\}/g)].flatMap(([,s])=>/^\d+$/.test(s)?Array(+s).fill('*'):[s]);
}

function entersTapped(source,board){
  if(!/enters (?:the battlefield )?tapped/i.test(source.text))return false;
  const condition=source.text.match(/enters (?:the battlefield )?tapped unless you control (?:a|an) ([a-z]+)(?: or (?:a|an) ([a-z]+))?\./i);
  if(condition)return !board.some(x=>x.card.sub.some(t=>condition.slice(1).includes(t)));
  if(/tapped unless you control two or fewer other lands/i.test(source.text))return board.filter(x=>x.card.land).length>2;
  if(/tapped unless you control two or more other lands/i.test(source.text))return board.filter(x=>x.card.land).length<2;
  return true;
}

// Match mana symbols to distinct units. Reassign flexible sources if a later
// spell needs them. A spell can never pay its own cost with mana it produces.
function payment(board,casts,describe=true) {
  const direct=matchMana(board,casts,null,null,describe);
  if(direct)return direct;
  // Try one paid filter per turn. It must be in play before the spell.
  const candidates=board.concat(casts.slice(0,-1).filter(c=>!c.tapped&&!c.source.creature).map(c=>c.source));
  for(const s of candidates){
    if(!s.filter)continue;
    for(const cast of casts){
      if(cast.source===s)continue;
      const viaFilter=matchMana(board,casts,s,cast,describe);
      if(viaFilter)return viaFilter;
    }
  }
  return null;
}

function matchMana(board,casts,converter,activate,explain) {
  const pool=[], needs=[];
  function add(source){
    if(source===converter)return;
    for(const options of source.mana)pool.push({source,options});
  }
  board.forEach(add);
  let ready=board.includes(converter);
  for(const cast of casts){
    if(cast===activate){
      if(!ready)return null;
      needs.push({symbol:converter.filter.input,cast:converter,limit:pool.length});
      for(const options of converter.filter.output)pool.push({source:converter,options});
    }
    for(const symbol of cast.cost)needs.push({symbol,cast,limit:pool.length});
    if(needs.length>pool.length)return null;
    if(!cast.source.creature&&!cast.tapped){
      add(cast.source);
      if(cast.source===converter)ready=true;
    }
  }
  const assigned=[];
  function assign(need,seen){
    for(let i=0;i<need.limit;i++){
      const {options}=pool[i];
      if(seen.has(i)||need.symbol!=='*'&&![...options].some(k=>need.symbol.includes(k)))continue;
      seen.add(i);
      if(!assigned[i]||assign(assigned[i],seen)){
        assigned[i]=need;
        return true;
      }
    }
    return false;
  }
  for(const need of needs)if(!assign(need,new Set()))return null;
  if(!explain)return true;
  function describe(cast){
    const sources=new Map();
    assigned.forEach((need,i)=>{
      if(need.cast!==cast)return;
      const {source,options}=pool[i];
      const k=[...options].find(k=>need.symbol==='*'||need.symbol.includes(k));
      sources.set(source,(sources.get(source)||'')+'{'+k+'}');
    });
    return [...sources].map(([s,pips])=>s.card.name+' '+pips).join(', ');
  }
  return casts.map(cast=>({mana:describe(cast),activation:cast===activate?
    'Use '+describe(converter)+' to activate '+converter.card.name+'. ':''}));
}

function turnInfo(land,tapped,casts,paid){
  const lines=[];
  if(land)lines.push('Play '+land.card.name+(tapped?' tapped.':'.'));
  if(land?.choice)lines.push('Choose {'+land.choice+'} as it enters.');
  if(land&&!land.mana.length&&!land.filter&&/search your library for [^.\n]*land/i.test(land.text))
    lines.push('Choose a land to fetch based on the colors you need.');
  for(const [i,{source,extra}] of casts.entries()){
    const name=source.card.name+(source.leader?' (Commander)':'');
    lines.push(paid[i].activation+'Cast '+name+(paid[i].mana?' using '+paid[i].mana:'')+'.');
    if(extra){
      lines.push('This includes {'+extra+'} for offspring to make a 1/1 copy.');
      const trigger=source.text.match(/when this creature enters(?: the battlefield)?, ([^.\n]+)\./i);
      if(trigger)lines.push('Both creatures trigger “'+trigger[1]+'.”');
    }else if(!source.creature&&source.mana.length&&!casts[i].tapped&&i===casts.length-1){
      lines.push(source.card.name+' can tap for mana right away.');
    }else if(source.creature&&source.mana.length){
      lines.push('Plan to tap '+source.card.name+' for mana next turn.');
    }else if(!source.leader){
      const trigger=source.text.match(/^when this creature enters(?: the battlefield)?, ((?:draw|create) [^.\n]+)\./im);
      if(trigger)lines.push('On entry, '+trigger[1]+'.');
      else if(/^draw (?:a|two|three) cards?\./i.test(source.text)&&!source.creature)lines.push(source.text.split('\n')[0]);
    }
  }
  if(!casts.length)lines.push('Pass with the remaining cards in hand.');
  const title=casts.some(c=>c.extra)?'Cast with offspring':
    casts.some(c=>c.source.leader)?'Cast your commander':
    casts.some(c=>c.source.mana.length||c.source.filter)?'Develop mana':
    casts.length?'Cast '+casts[0].source.card.name:tapped?'Set up a tapped land':land?'Set up mana':'Pass';
  return {land:land?.index,choice:land?.choice,cast:casts.map(c=>c.source.index),title,description:lines.join(' '),
    spent:casts.reduce((n,c)=>n+c.cost.length,0),offspring:casts.some(c=>c.extra)};
}

function openingPlans(hand,leaders=[],identity='',drawTurns=[],table=null){
  // Committed turns and their physical slots are fixed. Only plan from the
  // current battlefield, hand and command zone, including manual zone changes.
  const past=table?.rows||[];
  const playable=table?new Set([...table.held,...table.command]):null;
  const cards=(table?.cards||[...hand,...leaders]).map((card,index)=>{
    const text=frontText(card);
    const cost=spellCost(card,text);
    const leader=table?table.commanders.includes(index):index>=hand.length;
    if(leader&&table?.command.includes(index)&&table.rows.some(r=>r.cast.includes(index))){
      // A returned commander may need a tax. Prior manual moves don't tell
      // us which casts were from the command zone, so leave recasts manual.
      return {card,index,text,leader,mana:[],available:Infinity};
    }
    return {card,index,text,available:table?(playable.has(index)?1:Infinity):index<hand.length?drawTurns[index]||1:1,
      leader,creature:card.types.includes('Creature'),
      cost,mana:production(card,text,leaders.length?identity:''),
      filter:card.raw.unknown?null:filterAbility(text),
      draw:/^(?:when this creature enters(?: the battlefield)?, )?draw (?:a|two|three) cards?\./im.test(text),
      offspring:Number(text.match(/creature spells you cast gain offspring \{(\d+)\}/i)?.[1]||0)};
  });
  const lands=cards.filter(s=>s.available<=5&&s.card.land&&!s.leader);
  const spells=cards.filter(s=>s.available<=5&&s.cost);
  const field=(table?.field||[]).map(i=>cards[i]);
  const sources=lands.concat(field.filter(s=>s.card.land));
  // Choose once for lands such as Thriving Isle. The choice stays fixed.
  for(const land of sources){
    const printed=land.text.match(/\{T\}: Add \{([WUBRG])\} or one mana of the chosen color\./);
    if(!printed||!/as it enters, choose a color other than/i.test(land.text))continue;
    const other=[...colors].filter(k=>k!==printed[1]&&identity.includes(k));
    land.choice=table?.choices[land.index]||other.find(k=>!sources.some(l=>l.mana.some(m=>m.includes(k))))||other[0];
    land.mana=[printed[1]+(land.choice||'')];
  }
  const turns=table||lands.length>=4||drawTurns.includes(5)?5:4;
  const hasOffspring=spells.concat(field).some(s=>s.offspring);
  const key=board=>board.map(s=>s.index).sort((a,b)=>a-b).join(',');
  // For each set of cards played, only the best line matters after untap.
  // Keep the search bounded even for unusual lists of zero-cost spells.
  function plan(fast){
    let states=[{played:field,rows:past.slice(),value:0}];
    for(let turn=past.length+1;turn<=turns;turn++){
      const outcomes=new Map();
      for(const prev of states){
        const drops=lands.filter(s=>s.available<=turn&&!prev.played.includes(s));
        for(const land of drops.length?drops:[null]){
          const tapped=land&&entersTapped(land,prev.played);
          const board=land&&!tapped?[...prev.played,land]:prev.played;
          const visited=new Map();
          function extend(played,casts,value,paid){
            const id=key(played);
            if(visited.get(id)>=value)return;
            visited.set(id,value);
            if(!outcomes.has(id)||outcomes.get(id).value<value){
              const row=turnInfo(land,tapped,casts,paid);
              outcomes.set(id,{played,value,rows:[...prev.rows,row]});
            }
            if(casts.length>=4)return;
            const offspring=played.find(s=>s.offspring)?.offspring;
            for(const source of spells){
              if(source.available>turn||played.includes(source))continue;
              if(played.some(s=>s.card.key===source.card.key&&/\bLegendary\b/.test(source.card.raw.type_line)))continue;
              if(played.some(s=>/can.t cast more than one spell each turn/i.test(s.text))&&casts.length)continue;
              const copies=offspring&&source.creature&&!/\bLegendary\b/.test(source.card.raw.type_line)?[offspring,0]:[0];
              for(const extra of copies){
                const cost=source.cost.concat(Array(extra).fill('*'));
                const next=[...casts,{source,cost,extra,tapped:entersTapped(source,played)}];
                const paymentPlan=payment(board,next);
                if(!paymentPlan)continue;
                const priority=source.leader&&(!fast||hasOffspring)?6:1;
                const bonus=extra?(fast?0.25:9):0;
                const ramp=source.mana.length||source.filter;
                const early=fast?(ramp||source.card.roles.includes('Tokens')):source.draw;
                const gain=(turns+1-turn)*(priority+(early?0.5:0)) + bonus + (ramp?2:0) + source.cost.length/10;
                extend([...played,source],next,value+gain,paymentPlan);
              }
            }
          }
          extend(land?[...prev.played,land]:prev.played,[],prev.value+(tapped ? .01*(turns-turn) : 0),[]);
        }
      }
      states=[...outcomes.values()].sort((a,b)=>b.value-a.value).slice(0,48);
    }
    const {rows,played}=states[0];
    const direct=played.flatMap(s=>s.mana);
    const converted=played.flatMap(s=>s.filter&&played.some(other=>other!==s&&other.mana.some(m=>
      s.filter.input==='*'||[...m].some(k=>s.filter.input.includes(k))))?s.filter.output:[]);
    const available=[...colors].filter(k=>[...direct,...converted].some(m=>m.includes(k))).join('');
    const first=rows.findIndex(r=>r.cast.some(i=>cards[i].leader));
    const commander=first>=0?cards[rows[first].cast.find(i=>cards[i].leader)]:cards.find(s=>s.leader);
    const missing=commander?.cost?.find(p=>p!=='*'&&p!=='C'&&![...available].some(k=>p.includes(k)));
    const name=commander?.card.name.split(',')[0];
    const summary=first>=0?name+' on turn '+(first+1):
      !sources.length&&!hand.some(c=>c.raw.unknown)?'No lands in hand':
      missing?'Find {'+missing+'} to cast '+name:'';
    // End with a useful next step instead of repeating empty turns.
    while(!table&&rows.length>1&&!drawTurns.includes(rows.length)&&!rows.at(-1).cast.length&&rows.at(-1).land==null&&
      !rows.at(-2).cast.length&&rows.at(-2).land==null)rows.pop();
    const last=rows.at(-1);
    if(rows.length>past.length&&!last.cast.length&&last.land==null){
      if(missing){
        last.title='Look for a color source';
        last.description='This line lacks {'+missing+'} for '+name+' (Commander). Look for a source that can produce it.';
      }else if(!sources.length){
        last.title='Look for a land';
        last.description='No land drop is available from the identified cards. Try another hand to compare starts.';
      }else if(!table&&rows.length>1&&!drawTurns.includes(rows.length))rows.pop();
    }
    return {rows,colors:available,summary,first:first>=0?first:Math.max(0,rows.findIndex(r=>r.cast.length)),commanderTurn:first+1};
  }
  const primary=plan(false);
  const routes=[primary];
  if(spells.length>1&&primary.rows.some(r=>r.cast.length)){
    const alternate=plan(true);
    const signature=r=>r?r.cast.slice().sort().join(',')+(r.offspring?'+':''):'';
    const i=Array.from({length:turns},(_,j)=>j).find(j=>signature(primary.rows[j])!==signature(alternate.rows[j]));
    if(i!=null&&primary.rows[i]&&alternate.rows[i]){
      primary.decision=alternate.decision=i;
      const early=alternate.rows[i].cast.find(k=>!primary.rows[i].cast.includes(k));
      const later=primary.rows.findIndex((r,j)=>j>i&&r.offspring&&r.cast.includes(early));
      const draw=primary.rows[i].cast.some(k=>cards[k].draw);
      const commanderFirst=primary.commanderTurn&&(!alternate.commanderTurn||primary.commanderTurn<alternate.commanderTurn);
      if(later>=0&&!alternate.rows[i].offspring){
        primary.label='Wait for offspring';
        alternate.label='Cast now';
        if(!primary.rows[i].cast.length){
          const row=primary.rows[i];
          row.title='Wait for offspring';
          row.description=row.description.replace('Pass with the remaining cards in hand.',
            'You can cast '+cards[early].card.name+' now. Wait until turn '+(later+1)+' to pay for offspring as well.');
        }
      }else{
        primary.label=commanderFirst?'Commander first':draw?'Draw cards':'Plan A';
        alternate.label=cards[early]?.mana.length||cards[early]?.filter?'Ramp first':draw||commanderFirst?'Build a board':'Plan B';
      }
      routes.push(alternate);
    }
  }
  return routes;
}

global.DeckAnalysisModel={compile,library,choose,probabilities,sum,openingPlans,openingSession,bracketPreview,
  opening:{seededRandom,shuffle,frontText,production,filterAbility,spellCost,entersTapped,payment}};
})(globalThis);
