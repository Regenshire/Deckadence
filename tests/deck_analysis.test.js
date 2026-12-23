// Run with node --test tests/deck_analysis.test.js
const {test} = require('node:test');
const assert = require('node:assert/strict');

global.window = global;
global.document = {getElementById: () => null};
require('../static/js/stats_modal.js');
require('../static/js/deck_analysis_model.js');
require('../static/js/deck_play_patterns.js');
require('../static/js/deck_win_conditions.js');
require('../static/js/deck_strategy.js');
const {compile, library, probabilities, sum, playPattern, openingPlans} = DeckAnalysisModel;

test('report and draw cards display an optional tag as plain text and keep backs unmarked',()=>{
  document.currentScript={src:'https://deck.test/static/commander/reports.js'};
  require('../static/commander/reports.js');
  delete document.currentScript;
  const deck={name:'Example',identity:'WUBRG',commander:'Leader',plan:'',scores:{},tag:'<b>Custom</b> & co.'};
  for(const layout of ['report','draw']){
    const html=CommanderCards.face(deck,layout);
    assert.match(html,/class="report-tag"[^>]*>&lt;b&gt;Custom&lt;\/b&gt; &amp; co\.<\/span>/);
    assert.doesNotMatch(html,/<b>Custom/);
    assert.doesNotMatch(CommanderCards.face({...deck,tag:''},layout),/report-tag/);
  }
  assert.doesNotMatch(CommanderCards.face(deck,'back'),/report-tag|Custom/);
});

function labDeck(){
  const card=(oracleId,quantity=1,role='main')=>({card_name:oracleId,oracleId,quantity,role});
  return {
    isCommander:true,bracketOverride:4,scores:{bracket:5},
    cards:[card('leader',1,'commander'),card('fast',2),card('fast'),card('other')],
    guidance:{listed:[0,1,2],fast:[1,2],current:{
      limits:[0,0,3,6,null],fast:[0,0,0,3,null],
      review:{pair:[1,2,3],turn:[1,2,3],land:[1,2,3,4]}
    }},
    patterns:[{kind:'land',index:3},{kind:'turn',index:3}],
    combos:{identified:3,pairCount:2,included:[{id:'one'}],pairs:[
      {ids:['leader','fast'],variant:'one'},{ids:['other','fast'],variant:'two'}
    ]}
  };
}

test('Bracket Lab uses the target limits, protects the command zone and preserves the original deck',()=>{
  const deck=labDeck(), original=structuredClone(deck), a=compile(deck);
  const preview=(target,cuts=[])=>DeckAnalysisModel.bracketPreview(deck,a,target,new Map(cuts));
  assert.deepEqual(preview(3).checks.map(c=>c.status),['over','over','review','review','review']);
  assert.deepEqual(preview(4).checks.map(c=>c.status),['within','within','review','open','open']);
  assert.ok(preview(5).checks.every(c=>c.status==='open'));
  const partial=preview(3,[['0',1],['1',2]]);
  assert.equal(partial.removed,2);
  assert.equal(partial.remaining,3);
  assert.deepEqual(partial.checks.map(c=>c.after),[2,1,1,1,2]);
  const withoutFast=preview(3,[['1',2],['2',1]]);
  assert.deepEqual(withoutFast.checks.map(c=>c.before),[4,3,1,1,2]);
  assert.deepEqual(withoutFast.checks.map(c=>c.after),[1,0,1,1,0]);
  assert.equal(withoutFast.over,0);
  assert.equal(preview(2,[['1',2],['2',1]]).over,1);
  assert.deepEqual(preview(1,[['3',1]]).checks.map(c=>c.after),[4,3,0,0,1]);
  assert.equal(a.total,5);
  assert.deepEqual(deck,original);
});

test('Bracket Lab distinguishes incomplete coverage from zero matches',()=>{
  const deck=labDeck();
  deck.cards.push({unknown:true,card_name:'Missing'});
  delete deck.combos;
  const a=compile(deck);
  const preview=DeckAnalysisModel.bracketPreview(deck,a,3,new Map([['1',2],['2',1],['3',1]]));
  assert.equal(preview.missing,1);
  assert.equal(preview.partial,5);
  assert.equal(preview.checks.find(c=>c.key==='pair').after,null);
  assert.equal(preview.checks.find(c=>c.key==='pair').status,'unavailable');
});

test('multiplayer London mulligans, ordered bottoms and a single library',()=>{
  const cards=Array.from({length:10},(_,id)=>({id,land:id===3,raw:{}}));
  const game=DeckAnalysisModel.openingSession(cards,'multiplayer',()=>.999);
  game.mulligan();
  assert.equal(game.state().due,0);
  game.mulligan();game.mulligan();
  assert.equal(game.state().due,2);
  game.toggle(3);game.keep();
  assert.equal(game.state().kept,false);
  game.toggle(0);game.keep();
  assert.deepEqual(game.state().opening.map(c=>c.id),[1,2,4,5,6]);
  game.mulligan();
  assert.equal(game.state().mulligans,3);
  assert.deepEqual(game.odds().chances,[0,0,0]);
  game.draw();game.draw();
  assert.deepEqual(game.odds().chances,[0,1,1]);
  for(let i=0;i<5;i++)game.draw();
  assert.deepEqual(game.state().draws.map(c=>c.id),[7,8,9,3,0]);
  assert.equal(game.state().left,0);
});

test('two-player mulligans count immediately, stop at zero and respect first draw timing',()=>{
  const game=DeckAnalysisModel.openingSession(Array(7).fill({raw:{}}),'play');
  assert.equal(game.state().firstDraw,2);
  game.mulligan();
  assert.equal(game.state().due,1);
  for(let i=0;i<9;i++)game.mulligan();
  assert.equal(game.state().due,7);
  for(let i=0;i<7;i++)game.toggle(i);
  game.keep();
  assert.equal(game.state().opening.length,0);
  game.draw();
  assert.equal(game.state().left,6);
  assert.equal(DeckAnalysisModel.openingSession([]).state().canMulligan,false);
});

test('a land and a spell cannot enter suggested plays before their actual draw turns',()=>{
  const a=compile({cards:[{card_name:'Island',type_line:'Basic Land — Island'},
    {card_name:'One',type_line:'Creature',mana_cost:'{U}'}]});
  const [plan]=openingPlans(library(a.all),[],'U',[2,3]);
  assert.equal(plan.rows[0].land,undefined);
  assert.equal(plan.rows[1].land,0);
  assert.deepEqual(plan.rows[1].cast,[]);
  assert.deepEqual(plan.rows[2].cast,[1]);
});

function practice(mode='play'){
  const a=compile({isCommander:true,cards:[
    {card_name:'Captain',role:'commander',type_line:'Legendary Creature',mana_cost:'{U}',mana_value:1},
    {card_name:'Island',type_line:'Basic Land — Island',text:'{T}: Add {U}.',quantity:2},
    {card_name:'Study',type_line:'Sorcery',text:'Draw a card.',mana_cost:'{U}'},
    {card_name:'Response',type_line:'Instant',text:'Counter target spell.',mana_cost:'{U}'},
    {card_name:'Filler',type_line:'Creature',mana_cost:'{6}',quantity:3},
    {card_name:'Mountain',type_line:'Basic Land — Mountain',quantity:2},
    {card_name:'Last',type_line:'Creature',mana_cost:'{2}'}
  ]});
  const session=DeckAnalysisModel.openingSession(library(a.all),mode,()=>.999,a.leaders);
  const plan=()=>{
    const state=session.state();
    return openingPlans(state.held.map(i=>state.cards[i]),a.leaders,'U',[],state)[0];
  };
  return {session,plan};
}

test('Play and Draw change the first draw step only in two-player games',()=>{
  const {session}=practice('multiplayer');
  session.changeSeat('draw');
  assert.equal(session.state().seat,'draw');
  assert.equal(session.state().firstDraw,1);
  session.changeSeat('play');
  assert.equal(session.state().firstDraw,1);
  session.changeMode('play');
  session.keep();
  assert.equal(session.state().turn,1);
  session.changeSeat('draw');
  assert.equal(session.state().turn,0);
  session.draw();
  session.changeSeat('play');
  const s=session.state();
  assert.equal(s.seat,'draw');
  assert.equal(s.turn,1);
  assert.equal(s.held.length,8);
  assert.equal(s.cards[s.steps[1]].name,'Mountain');
  assert.equal(s.steps[1],s.held.at(-1));
});

test('advancing locks the suggested turn, moves the commander and adds one new card to hand',()=>{
  const {session,plan}=practice();
  session.keep();
  const first=plan().rows[0];
  const commander=session.state().command[0];
  assert.deepEqual(first.cast,[commander]);
  session.draw(first);
  const s=session.state();
  assert.equal(s.turn,2);
  assert.deepEqual(s.field,[first.land,commander]);
  assert.deepEqual(s.command,[]);
  assert.equal(s.held.length,7);
  assert.ok(!s.held.includes(first.land));
  assert.equal(s.cards[s.held.at(-1)].name,'Mountain');
  const next=plan();
  assert.deepEqual(next.rows[0],first);
  assert.ok(next.rows.slice(1).every(row=>row.land!==first.land&&!row.cast.includes(commander)));
  session.playTurn(next.rows[1]);
  const table=session.state();
  session.draw(next.rows[1]);
  assert.deepEqual(session.state().field,table.field);
  session.undo();
  assert.deepEqual(session.state(),table);
});

test('manual play keeps duplicate copies separate and prevents replay of pending suggestions',()=>{
  const {session,plan}=practice();
  session.keep();
  const pending=plan().rows[0];
  session.move(0,'play');
  session.move(1,'grave');
  session.move(2,'play');
  session.move(3,'play');
  assert.equal(session.canMove(2,'field'),false);
  session.move(2,'field');
  session.draw(pending);
  const s=session.state();
  assert.deepEqual(s.field,[0]);
  assert.deepEqual(s.grave,[3,2,1]);
  assert.deepEqual(s.command,[7]);
  assert.equal(s.rows[0].spent,null);
  assert.ok(plan().rows.every(row=>!row.cast.includes(1)));
  session.move(1,'field');
  session.move(0,'grave');
  session.move(0,'held');
  session.move(7,'play');
  session.move(7,'command');
  const after=session.state();
  assert.deepEqual(after.command,[7]);
  assert.deepEqual(after.field,[1]);
  assert.deepEqual(after.grave,[3,2]);
  assert.equal(after.held.at(-1),0);
  const locations=[...after.command,...after.field,...after.grave,...after.held];
  assert.equal(new Set(locations).size,after.cards.length);
  assert.equal(locations.length,after.cards.length);
});

test('manual play starts turn one once, extra draws and mill use the same library without advancing',()=>{
  const {session}=practice('multiplayer');
  session.keep();
  const start=session.state();
  session.move(0,'play');
  assert.equal(session.state().steps[1],8);
  assert.equal(session.state().turn,1);
  session.effect(true);
  assert.equal(session.state().grave[0],9);
  assert.equal(session.odds().lands,0);
  session.effect(false);
  const last=session.state();
  assert.equal(last.left,0);
  assert.equal(last.cards[last.held.at(-1)].name,'Last');
  assert.equal(last.turn,1);
  assert.equal(last.steps[1],8);
  session.draw();
  assert.deepEqual(session.state(),last);
  session.undo();session.undo();session.undo();
  assert.deepEqual(session.state(),start);
});

test('a resolved sorcery leaves the hand for the graveyard and cannot be suggested again',()=>{
  const {session,plan}=practice();
  session.keep();
  session.playTurn({land:0,cast:[2],title:'Cast Study',description:'Draw a card.',spent:1});
  const s=session.state();
  assert.deepEqual(s.field,[0]);
  assert.deepEqual(s.grave,[2]);
  assert.ok(!s.held.includes(2));
  assert.ok(plan().rows.slice(1).every(r=>!r.cast.includes(2)&&r.land!==0));
  session.effect();
  assert.equal(session.state().turn,1);
  session.move(2,'held');
  assert.deepEqual(session.state().grave,[]);
  assert.equal(session.state().held.at(-1),2);
});

test('commanders and partners stay in the deck but out of the library', () => {
  const result = compile({isCommander:true, cards:[
    {card_name:'Leader', role:'commander', type_line:'Legendary Creature', mana_value:4},
    {card_name:'Partner', role:'partner', type_line:'Legendary Creature', mana_value:2},
    {card_name:'Plains', type_line:'Basic Land — Plains', quantity:36, text:'{T}: Add {W}.'},
    {card_name:'Spell', type_line:'Artifact', quantity:62, mana_value:0, filtered:false},
  ]});
  assert.equal(result.total, 100);
  assert.equal(sum(result.lands), 36);
  assert.equal(result.avg, '0.09');
  assert.equal(result.notes.length, 0);
  const deck = library(result.all);
  assert.equal(deck.length, 98);
  assert.equal(deck.filter(c=>c.land).length, 36);
  assert.deepEqual(result.lands[0].roles, []);
});

test('opening and later land odds count physical copies without replacement', () => {
  for (const [n,low,high,expected] of [[7,2,4,74.0],[10,3,5,68.1],[12,3,5,65.5]]) {
    const odds = probabilities(99,36,n);
    assert.equal((100*odds.slice(low,high+1).reduce((x,y)=>x+y,0)).toFixed(1), expected.toFixed(1));
    assert.ok(Math.abs(odds.reduce((x,y)=>x+y,0)-1)<1e-12);
  }
  assert.deepEqual(probabilities(2,1,2), [0,1,0]);
});

const land=(card_name,text='')=>({card_name,type_line:'Land',text});
const spell=(card_name,mana_cost,text='',type_line='Creature')=>({card_name,mana_cost,text,type_line});
const rock=(name,cost,text)=>spell(name,cost,text,'Artifact');
const leader={...spell("Zinnia, Valley's Voice",'{U}{R}{W}','Creature spells you cast gain offspring {2} as you cast them.'),role:'commander'};
const path=land('Path of Ancestry',"This land enters tapped.\n{T}: Add one mana of any color in your commander's color identity.");
const splicer=spell('Blade Splicer','{2}{W}','When this creature enters, create a 3/3 colorless Golem artifact creature token.');
test('commander links show cards that can repeat an entry trigger, excluding lands and unknown cards',()=>{
  const data=compile({cards:[leader,splicer,land('Other','When this land enters, draw a card.'),
    {...splicer,unknown:true},spell('Other creature','{1}','Flying')]});
  const [link]=DeckAnalysisModel.commanderLinks(data);
  assert.equal(link.card.name,leader.card_name);
  assert.equal(link.line,leader.text);
  assert.deepEqual(link.rows.map(c=>c.name),['Blade Splicer']);
});
test('an uncapped commander and indexed data notes use the correct quantities and cards',()=>{
  const data=compile({isCommander:true,cards:[{...leader,mana_value:3,text:'Rulebreaker — A deck with this commander has no maximum deck size.'},
    {...splicer,mana_value:3,quantity:102}],construction:[{title:'Copies',indices:[1],note:'Check these copies.'}]});
  assert.equal(data.issues[0].bad,false);
  assert.equal(data.notes.length,1);
  assert.equal(data.notes[0].value,'102');
  assert.equal(data.notes[0].rows[0].name,'Blade Splicer');
});
function lines(cards,identity='WUR'){
  const a=compile({cards});
  return openingPlans(library(a.all),a.leaders,identity);
}

test('two rocks accelerate the commander, with alternative offspring plays in the same hand',()=>{
  const plans=lines([leader,land('Island'),land('Mountain'),path,rock('Sol Ring','{1}','{T}: Add {C}{C}.'),
    rock('Arcane Signet','{2}',"{T}: Add one mana of any color in your commander's color identity."),
    spell('Spirited Companion','{1}{W}','When this creature enters, draw a card.'),splicer]);
  assert.deepEqual(plans.map(p=>p.label),['Draw cards','Build a board']);
  for(const plan of plans){
    assert.deepEqual(plan.rows[0].cast,[3,4]);
    assert.equal(plan.rows[0].spent,3);
    assert.equal(plan.commanderTurn,2);
    assert.deepEqual(plan.rows[1].cast,[7]);
    assert.match(plan.rows[1].description,/\(Commander\)/);
    assert.equal(plan.rows[2].offspring,true);
    assert.equal(new Set(plan.rows.flatMap(r=>r.cast)).size,5);
  }
  assert.equal(plans[0].rows[2].spent,4);
  assert.equal(plans[1].rows[2].spent,5);
});

test('a tapped land cannot pay immediately and a player can wait for offspring',()=>{
  const plans=lines([leader,path,land('Cascade Bluffs','{T}: Add {C}.\n{U/R}, {T}: Add {U}{U}, {U}{R}, or {R}{R}.'),
    land('Castle Ardenvale','This land enters tapped unless you control a Plains.\n{T}: Add {W}.'),
    land('Adarkar Wastes','{T}: Add {C}.\n{T}: Add {W} or {U}.'),spell('Junk Winder','{5}{U}{U}'),land('Mountain'),splicer]);
  assert.deepEqual(plans.map(p=>p.label),['Wait for offspring','Cast now']);
  assert.equal(plans[0].commanderTurn,3);
  assert.equal(plans[0].rows[3].spent,0);
  assert.match(plans[0].rows[3].description,/turn 5/);
  assert.equal(plans[0].rows[4].spent,5);
  assert.equal(plans[1].rows[3].spent,3);
  assert.deepEqual(lines([path,spell('One','{W}'),leader])[0].rows[0].cast,[]);
});

test('draw and ramp routes do not turn colorless mana into a missing commander color',()=>{
  const plans=lines([leader,land('Island'),land('Mountain'),rock('Mind Stone','{2}','{T}: Add {C}.'),
    spell('Chart a Course','{1}{U}','Draw two cards. Then discard a card unless you attacked this turn.','Sorcery'),
    spell('Selfless Spirit','{1}{W}'),spell('Inspiring Overseer','{2}{W}'),spell('Cloudblazer','{3}{U}{W}')]);
  assert.deepEqual(plans.map(p=>p.label),['Draw cards','Ramp first']);
  for(const p of plans){
    assert.match(p.summary,/Find \{W\} to cast Zinnia/);
    assert.deepEqual(p.rows.flatMap(r=>r.cast).sort(),[2,3]);
    assert.equal(p.commanderTurn,0);
  }
});

test('mana sources respect summoning sickness, activation costs and colored requirements',()=>{
  const dork=spell('Elf','{G}','{T}: Add {G}.');
  const mana=lines([land('Forest'),dork,spell('Bear','{1}{G}')])[0];
  assert.deepEqual(mana.rows.slice(0,2).map(r=>r.cast),[[1],[2]]);
  const filter=land('Filter','{1}, {T}: Add {W}{U}.');
  const azorius=spell('Azorius','{W}{U}');
  assert.equal(lines([filter,azorius])[0].rows.flatMap(r=>r.cast).length,0);
  const paid=lines([land('Mountain'),filter,azorius,spell('Extra','{R}')])[0].rows[1];
  assert.deepEqual(paid.cast,[2]);
  assert.match(paid.description,/activate Filter/);
  const signet=rock('Signet','{2}','{1}, {T}: Add {W}{U}.');
  assert.equal(lines([land('Mountain'),signet,azorius])[0].rows.flatMap(r=>r.cast).length,0);
  const flexible=land('Dual','{T}: Add {W} or {U}.');
  assert.deepEqual(lines([flexible,land('Plains'),azorius])[0].rows[1].cast,[2]);
  assert.deepEqual(lines([flexible,spell('Hybrid','{U/R}')])[0].rows[0].cast,[1]);
  assert.deepEqual(lines([flexible,spell('Strict','{C}')])[0].rows.flatMap(r=>r.cast),[]);
});

test('physical copies, a short hand and two leaders use independent slots',()=>{
  const plan=lines([{...land('Island'),quantity:2},
    {...spell('Main','{U}'),role:'commander'},{...spell('Second','{U}'),role:'partner'}])[0];
  assert.deepEqual(plan.rows.flatMap(r=>r.cast).sort(),[2,3]);
  assert.deepEqual(plan.rows.slice(0,2).map(r=>r.land).sort(),[0,1]);
  assert.deepEqual(lines([])[0].rows.flatMap(r=>r.cast),[]);
});

test('no speculative mana or reactive casts from unidentified cards and conditional sources',()=>{
  const plan=lines([{...land('Island'),unknown:true},land('Orchard','{T}: Add one mana of any color that a land an opponent controls could produce.'),
    land('Command Tower',"{T}: Add one mana of any color in your commander's color identity."),
    land('Mountain'),spell('Target','{R}','Destroy target artifact. Draw a card.','Instant'),
    spell('Variable','{X}{R}'),spell('Blue','{U}')])[0];
  assert.deepEqual(plan.rows.flatMap(r=>r.cast),[]);
});

test('token printings stay inspectable but never enter counts, roles or opening hands', () => {
  const result = compile({cards:[
    {card_name:'Same name', type_line:'Token Creature', layout:'token', mana_value:0, text:'{T}: Add {G}.'},
    {card_name:'Same name', type_line:'Creature', layout:'normal', mana_value:3},
  ]});
  assert.equal(result.total, 1);
  assert.equal(result.avg, '3.00');
  assert.equal(result.notes[0].rows[0].raw.layout, 'token');
  assert.deepEqual(result.notes[0].rows[0].roles, []);
  assert.deepEqual(library(result.all).map(c=>c.raw.layout), ['normal']);
});

test('unknown cards, missing mana values and incomplete lists are informational', () => {
  const result = compile({isCommander:true, cards:[
    {card_name:'Plains', unknown:true, printingMissing:true, quantity:3},
    {card_name:'Free spell', type_line:'Artifact', mana_value:0},
    {card_name:'Unknown cost', type_line:'Creature', mana_value:null},
    {card_name:'Known', type_line:'Sorcery', mana_value:4},
  ]});
  assert.equal(result.total, 6);
  assert.equal(result.avg, '2.00');
  assert.equal(result.count, 2);
  assert.equal(result.lands.length, 0);
  assert.equal(library(result.all).filter(c=>c.land).length, 0);
  assert.equal(result.notes.length, 5);
  assert.equal(compile({isCommander:false, cards:[]}).notes.length, 0);
});

test('the face used for casting determines type and cost, and only catalog categories count', () => {
  const result = compile({cards:[
    {card_name:'Front // Back', type_line:'Sorcery // Land', layout:'modal_dfc', mana_value:2,
     faces_json:[{face_index:0,type_line:'Sorcery',mana_cost:'{1}{W/U}'},{face_index:1,type_line:'Land'}],
     text:'Draw a card. Create a Treasure token.'},
    {card_name:'Mana rock', type_line:'Artifact', text:'{T}: Add {C}{C}.', category:'fastmana', mana_value:1},
    {card_name:'Conditional', type_line:'Creature', text:'Whenever an opponent draws a card, you gain 1 life.'},
  ]});
  const [front,rock,conditional]=result.all;
  assert.equal(front.land, false);
  assert.equal(front.manaCost, '{1}{W/U}');
  assert.equal(DeckadenceAnalysisModel.coloredPips(front.manaCost).U, 0.5);
  assert.deepEqual(front.roles,['Ramp','Card draw','Tokens']);
  assert.deepEqual(rock.roles,['Ramp']);
  assert.deepEqual(conditional.roles,[]);
  assert.deepEqual(result.changes,[rock]);
  assert.equal(result.bracket,undefined);
});

test('self protection, land backs, fetches and nonland searches with and without a tag index', () => {
  const cards = [
    {card_name:'The Mind Stone', type_line:'Legendary Artifact', text:'Indestructible\n{T}: Add {W}.',
      roleTags:{Ramp:['utility-mana-rock']}},
    {card_name:'Witch Enchanter // Witch-Blessed Meadow', type_line:'Creature // Land', layout:'modal_dfc',
     faces_json:[{face_index:0,type_line:'Creature',oracle_text:'When this creature enters, destroy target artifact or enchantment an opponent controls.'},
       {face_index:1,type_line:'Land',oracle_text:'{T}: Add {W}.'}],
     roleTags:{Interaction:['spot-removal'],Ramp:['mana-producer']}},
    {card_name:'Windswept Heath', type_line:'Land',
     text:'{T}, Pay 1 life, Sacrifice this land: Search your library for a Forest or Plains card, put it onto the battlefield, then shuffle.',
     roleTags:{'Land search':['tutor-land-forest'],Tutors:['tutor-to-battlefield']}},
    {card_name:'The Birth of Meletis', type_line:'Enchantment — Saga',
     text:'I — Search your library for a basic Plains card, reveal it, put it into your hand, then shuffle.\nII — Create a 0/4 white Wall artifact creature token with defender.',
     roleTags:{'Land search':['tutor-land-basic-plains']}}
  ];
  for (const list of [cards,cards.map(({roleTags,...rest})=>rest)]) {
    const result=compile({cards:list});
    assert.deepEqual(result.all.map(c=>c.roles),[['Ramp'],['Interaction'],[],['Ramp','Tokens']]);
    assert.equal(sum(result.lands),1);
  }
});

test('keep true team protection, nonland tutors and independent creature-side ramp', () => {
  const result=compile({cards:[
    {text:'Indestructible\nEquipped creature has indestructible.'},
    {text:'Permanents you control gain hexproof and indestructible until end of turn.'},
    {text:'Ward {2}\nHexproof\nProtection from red'},
    {text:'Search your library for an artifact card, reveal it, then shuffle.'},
    {text:'Search your library for a Plains, Island, Swamp, or Mountain card, put it onto the battlefield tapped, then shuffle.'},
    {text:'Search your library for up to X basic land cards, where X is this creature’s power.'},
    {type_line:'Creature // Land',faces_json:[{type_line:'Creature',oracle_text:'{T}: Add {G}.'},{type_line:'Land',oracle_text:'{T}: Add {G}.'}]},
    {type_line:'Land',text:'Search your library for an artifact card with mana cost {0} or {1}.'}
  ]});
  assert.deepEqual(result.all.map(c=>c.roles),[['Protection'],['Protection'],[],['Tutors'],['Ramp'],['Ramp'],['Ramp'],['Tutors']]);
});

test('role evidence comes from the matching Oracle tag or a direct effect', () => {
  const {all}=compile({cards:[
    {roleTags:{'Board wipes':['sweeper']}},
    {roleTags:{'Recursion':['mass-reanimation']},text:'Return all creature cards from your graveyard to the battlefield.'},
    {roleTags:{Interaction:['counterspell']},text:'Counter target spell. Its controller creates two Treasure tokens.'},
    {roleTags:{},text:'Whenever you draw a card, each opponent loses 1 life.'},
    {roleTags:{},text:'Create two Treasure tokens.'},
    {unknown:true,roleTags:{Tutors:['tutor-card']}}
  ]});
  assert.deepEqual(all.map(c=>c.roles),[['Board wipes'],['Recursion'],['Interaction'],[],['Tokens'],[]]);
  assert.equal(all[0].evidence['Board wipes'].slug,'sweeper');
  assert.match(all[4].evidence.Tokens.line,/Treasure/);
});

test('play patterns follow actual chapters and payoffs, not names or shared types', () => {
  const leader={role:'commander',card_name:'Leader',type_line:'Creature — Human',
    text:'Whenever Leader attacks, you may remove a lore counter from each of any number of Sagas you control. Put a +1/+1 counter on Leader for each lore counter removed this way.'};
  const saga={card_name:'Flight',type_line:'Enchantment — Saga', text:'II — Target creature you control gets +2/+2 and gains flying until end of turn.\nIII — Return the exiled card.'};
  const payoff={card_name:'Reward',type_line:'Enchantment',text:'Whenever you put one or more +1/+1 counters on a creature you control, you may draw that many cards. Do this only once each turn.'};
  const unrelated={card_name:'Another Human',type_line:'Creature — Human'};
  const analyze=cards=>playPattern(compile({isCommander:true,cards:[leader,unrelated,...cards]}));
  const result=analyze([payoff,saga]);
  assert.deepEqual(result.cards.map(c=>c.name),['Leader','Flight','Reward']);
  assert.match(result.play,/next lore counter repeats chapter II/);
  assert.match(result.finish,/commander damage/);
  assert.doesNotMatch(analyze([saga]).play,/Reward/);
  assert.equal(analyze([payoff]),null);
  assert.equal(analyze([{...saga,unknown:true}]),null);
  assert.equal(analyze([{...saga,type_line:'Creature // Enchantment — Saga',faces_json:[{face_index:0,type_line:'Creature'}]}]),null);
  assert.doesNotMatch(analyze([{...saga,text:saga.text.split('\n')[0]}]).play,/flying/);
});

test('distinguish incidental land targets, searches of another library and real alternatives', () => {
  const cards=[
    {text:'Gain control of target permanent.',roleTags:{Ramp:['land-ramp']}},
    {text:"Search target opponent's library for a creature card.",roleTags:{Tutors:['tutor-creature']}},
    {text:'Search your library and/or graveyard for a basic land card or a card named Ship, reveal it, and put it into your hand.',
      roleTags:{Tutors:['tutors-by-name'],'Land search':['tutor-land-basic']}}
  ];
  assert.deepEqual(compile({cards}).all.map(c=>c.roles),[[],[],['Ramp','Tutors']]);
  assert.deepEqual(compile({cards:cards.map(({roleTags,...rest})=>rest)}).all.map(c=>c.roles),[[],[],['Ramp','Tutors']]);
});

test('a second-spell commander can show a magecraft payoff and a targeted spell', () => {
  const result=playPattern(compile({isCommander:true,cards:[
    {card_name:'Leader',role:'commander',text:'Whenever you cast your second spell each turn, copy that spell if it targets a permanent or player.'},
    {card_name:'Removal',type_line:'Instant',text:'Exile target creature.'},
    {card_name:'Mage',type_line:'Creature',text:'Whenever you cast or copy an instant or sorcery spell, Mage gets +1/+1 until end of turn.'}
  ]}));
  assert.match(result.title,/magecraft/);
  assert.match(result.finish,/grows Mage/);
});

test('combo payoffs distinguish magecraft from casting, and show limits verbatim', () => {
  const rule='Whenever you cast or copy an instant or sorcery spell, draw a card. This ability triggers only once each turn.';
  const analysis=compile({cards:[
    {card_name:'Draw',oracleId:'a',text:rule},
    {card_name:'Draw reprint',oracleId:'a',text:rule},
    {card_name:'Cast only',oracleId:'b',text:'Whenever you cast an instant or sorcery spell, draw a card.'},
    {card_name:'Piece',oracleId:'c',text:rule},
    {card_name:'Unidentified',unknown:true,text:rule},
  ]});
  const variant={pieces:[{oracleId:'c'}],results:['Infinite magecraft triggers']};
  const hits=DeckAnalysisModel.comboPayoffs(analysis,variant);
  assert.deepEqual(hits.map(h=>h.card.name),['Draw']);
  assert.equal(hits[0].line,rule);
  assert.deepEqual(DeckAnalysisModel.comboPayoffs(analysis,{...variant,results:['Infinite mana']}),[]);
});

// Win conditions use the same compiled snapshot as the rest of Deck Analysis.
const winCard=(name,text,extra={})=>({card_name:name,oracleId:name,text,type_line:'Creature',...extra});
const findings=(cards,combos)=>DeckAnalysisModel.winConditions(compile({isCommander:true,cards}),combos);
const match=(results,ids=['A','B'],extra={})=>({pieces:ids.map(oracleId=>({name:oracleId,oracleId})),results,...extra});

test('evoke distinguishes two entries and an attack from two casts',()=>{
  const leader=winCard('Leader',"Elemental permanent spells you cast from your hand gain evoke {4} as you cast them.\nWhenever you sacrifice a nontoken Elemental, create a token that's a copy of it. The token gains haste until end of turn.",{role:'commander'});
  const creature=text=>winCard('Heart',text,{type_line:'Creature — Elemental'});
  const drain=creature('Whenever this creature enters or attacks, each opponent loses 2 life. You gain 2 life and draw a card.');
  const draw=winCard('Flow','When this creature enters, draw two cards.',{type_line:'Creature — Elemental'});
  const cards=[leader,drain,draw];
  const main=findings(cards,{}).primary;
  assert.match(main.summary,/loses 6 life/);
  assert.match(main.summary,/draw three cards/);
  assert.doesNotMatch(findings([leader,drain,{...draw,text:'When you cast this spell, draw two cards.'}],{}).primary?.summary||'',/loses 6 life/);
  assert.doesNotMatch(findings([leader,{...drain,type_line:'Creature — Elf'},draw],{}).primary?.summary||'',/loses 6 life/);
});

test('land type changes keep the Gate route secondary even with enough names',()=>{
  const lead=winCard('Pilot','',{role:'commander'});
  const finish=winCard('Goal','If you control ten or more Gates with different names, you win the game.',{type_line:'Land'});
  const req={Goal:{kind:'gates',conditionalTypes:true,typeSources:['Pilot'],supported:false,needed:10,sources:['a','b','c']}};
  const result=DeckAnalysisModel.winConditions(compile({isCommander:true,cards:[lead,finish]}),{},null,req);
  assert.ok(result.more.some(x=>x.why.includes('at least 7 other')));
  assert.doesNotMatch(result.primary?.title||'',/Goal/);
});

test('win conditions follow the current commander, cards and quantities, even after an edit',()=>{
  const lead=winCard('Bird, the Small','Flying\nBird gets +X/+0, where X is the number of other creatures you control with base power 1.\nCreature spells you cast gain offspring {2} as you cast them.',{role:'commander'});
  const wide=winCard('Pump','{3}{W}{W}: Attacking creatures you control get +X/+X until end of turn, where X is the number of attacking creatures.');
  const sneak=winCard('Sneak',"Creatures you control with power or toughness 1 or less can't be blocked.");
  const small=winCard('Small','Create a 1/1 blue Bird creature token.',{power:'1',quantity:2});
  const hit=winCard('Spark','Whenever another creature you control enters, this creature deals 1 damage to each opponent.');
  const cards=[wide,lead,sneak,small,hit];
  const copy=structuredClone(cards);
  const {primary,more}=findings(cards);
  assert.match(primary.title,/army of 1\/1s/);
  assert.match(primary.summary,/Bird.*\{2\}.*Sneak.*Pump/);
  assert.equal(sum(primary.groups.find(g=>g.label==='other 1-power creatures').rows),2);
  assert.deepEqual(primary.pieces.map(([c])=>c.name),[lead.card_name,'Sneak','Pump']);
  assert.deepEqual(more.map(c=>c.title),['Damage on entry','Commander damage']);
  assert.deepEqual(cards,copy);
  const edited=findings([small,lead,wide,{...sneak,unknown:true},{...hit,isToken:true}]);
  assert.doesNotMatch(edited.primary.summary,/Sneak/);
  assert.ok(!edited.more.some(x=>x.title==='Damage on entry'));
  assert.equal(findings([...cards].reverse()).primary.summary,primary.summary);
});

test('counter attack, commander damage and a damage loop show different requirements',()=>{
  const leader=winCard('Mover','You may move a counter from target creature you control onto a second target creature you control.\nWhenever one or more creatures you control with counters on them deal combat damage to a player, you may draw a card and proliferate.',{role:'partner'});
  const pieces=[winCard('A','Put a +1/+1 counter on target creature.'),winCard('B','Remove a +1/+1 counter from this creature: It deals 1 damage to any target.')];
  const hard=match(['Infinite damage','Infinite +1/+1 counters on a creature'],['A','B'],{mana:'{2}{W}',steps:'Activate B, targeting itself, but instead putting two +1/+1 counters on it.'});
  hard.pieces[1].states=['with two or more +1/+1 counters on it'];
  const {primary,more,combos}=findings([...pieces,leader,
    winCard('Doubles','Whenever you attack, creatures you control with counters on them gain double strike until end of turn.'),
    winCard('Crawler','Each creature you control with a +1/+1 counter on it has trample.'),
    winCard('Stadium',"Target creature can't be blocked this turn.")],{included:[hard]});
  assert.match(primary.summary,/Mover.*Crawler.*Doubles/);
  assert.match(more.find(p=>p.title==='Commander damage').why,/Stadium.*Mover/);
  assert.equal(combos[0].caption,'Repeatable damage');
  assert.deepEqual(combos[0].setup,['B with two or more +1/+1 counters on it','Mana needed · {2}{W}']);
  assert.match(combos[0].text,/two counters back/);
});

test('copies trigger magecraft, while damage from actual casts is an alternate finish',()=>{
  const spells=[winCard('Trick','Draw a card.',{type_line:'Instant'}),
    winCard('Echo','Whenever you cast your second spell each turn, copy that spell if it targets a permanent or player.',{role:'commander'}),
    winCard('Monks','Whenever you cast a noncreature spell, create a 1/1 white Monk creature token with prowess.'),
    winCard('A',''),winCard('B',''),
    winCard('Mage','Whenever you cast or copy an instant or sorcery spell, Mage gets +1/+1 until end of turn.'),
    winCard('Burn','Whenever you cast an instant or sorcery spell, this creature deals 2 damage to each opponent.')];
  const catalog={included:[match(['Infinite magecraft triggers'],['A','B'],{prerequisites:['You have another spell.']})]};
  const {primary,more,combos}=findings(spells,catalog);
  assert.equal(primary.title,'Turn spells into attackers');
  assert.ok(more.some(x=>/Burn deals 2/.test(x.why)));
  assert.equal(combos[0].caption,'Needs a finish');
  assert.equal(combos[0].note.title,'Burn needs a cast');
  assert.match(combos[0].note.text,/Mage triggers on copies/);
  assert.deepEqual(combos[0].setup,['You have another spell.']);
  const magecraft='Whenever you cast or copy an instant or sorcery spell, this creature deals 1 damage to each opponent.';
  assert.equal(findings([...spells,winCard('Payoff',magecraft)],catalog).combos[0].caption,'Damage payoff');
  assert.ok(findings([...spells,winCard('Limited',magecraft+' This ability triggers only once each turn.')],catalog).combos[0].conditional);
});

test('combos retain their own results, original setup indices and matching triggers',()=>{
  const cards=[winCard('A',''),winCard('B',''),winCard('C',''),
    winCard('Ally','Whenever another creature you control enters, this creature deals 1 damage to each opponent.')];
  const catalog={included:[
    match(['Infinite damage to creatures']),match(['Infinite combat phases','Infinite creature ETB'],['A','C'],{prerequisites:['C attached to A.']}),
    match(['Win the game']),match(['Infinite colorless mana']),match(['Infinite lifeloss'])],
    conditional:[match(['Infinite damage'])],missing:[match(['Infinite damage'])]};
  const copy=structuredClone(catalog);
  const {combos}=findings(cards,catalog);
  assert.equal(combos.length,5);
  assert.deepEqual(combos.map(v=>v.i),[1,2,4,0,3]);
  assert.equal(combos[0].note.card.name,'Ally');
  assert.deepEqual(combos[0].setup,['C attached to A.']);
  assert.equal(combos[1].caption,'Win condition');
  assert.equal(combos[2].caption,'Repeatable life loss');
  assert.ok(combos[3].conditional&&combos[4].conditional);
  assert.equal(combos[3].note,undefined);
  assert.equal(catalog.included[0].results[0],'Infinite damage to creatures');
  assert.deepEqual(catalog,copy);
  assert.equal(findings(cards.slice(0,3),catalog).combos[0].note,undefined);
});

test('a library win needs its own setup and cannot outrank a supported combat plan',()=>{
  const draw=winCard('Pilot, Archivist','{T}: You draw a card and lose 1 life. Then if your library has no cards in it, you win the game.',{power:'4'});
  const lead=winCard('Leader','Whenever you discard one or more land cards, each opponent loses 2 life.\nAt the beginning of combat on your turn, target Villain you control gains menace until end of turn. It connives.',{role:'commander',type_line:'Legendary Creature — Villain'});
  const team=winCard('Captain','Whenever a creature you control connives, put a +1/+1 counter on each Villain you control.',{type_line:'Creature — Villain'});
  const choice=winCard('Choice',"Whenever you discard a card, choose one that hasn't been chosen this turn —\n• Draw a card.\n• Each opponent loses 3 life.",{type_line:'Artifact'});
  const cards=[draw,lead,choice,team];
  const result=findings(cards);
  assert.equal(result.primary.title,'Drain opponents and attack with Villains');
  assert.match(result.primary.summary,/each opponent loses 2 life/);
  assert.match(result.primary.summary,/Once per turn, Choice/);
  assert.match(result.primary.summary,/Captain/);
  assert.ok(!result.primary.pieces.some(([c])=>c.name===draw.card_name));
  assert.ok(!result.more.some(p=>p.card.name===draw.card_name));
  assert.equal(findings([draw]).primary,undefined);
  const strat=strategyFor(cards);
  assert.ok(strat.pairs.some(p=>p.text.includes('even if you discard a land')));
  assert.ok(!strat.themes[0].enablers.some(c=>c.name==='Captain'));
  assert.equal(strat.depend.level,'High');
  const spare=winCard('Spare','Whenever Spare attacks, it connives.',{type_line:'Creature — Villain'});
  const independent=strategyFor([...cards,spare]);
  assert.equal(independent.depend.level,'Moderate');
  assert.match(independent.depend.text,/Spare/);
  assert.equal(findings(cards.reverse()).primary.summary,result.primary.summary);
  const enabler=winCard('Exile','When this creature enters, exile all cards from your library.');
  const req={[draw.oracleId]:{supported:true,sources:['Exile']}};
  const assess=cs=>DeckAnalysisModel.winConditions(compile({isCommander:true,cards:cs}),{},null,req);
  assert.equal(assess([draw]).primary,undefined);
  assert.equal(assess([draw,enabler]).primary.pieces.length,2);
});

test('artifact wins are secondary and require the matching route',()=>{
  const engine=winCard('Aura',"Enchant artifact you control\nAt the beginning of your upkeep, create a token that's a copy of enchanted artifact. Then if you control eight or more artifacts with the same name as one another, you win the game.",{type_line:'Enchantment — Aura'});
  const timer=winCard('Victory','At the beginning of your upkeep, if you control thirty or more artifacts, you win the game.');
  const trio=['Loop','Machine','Partner'].map(x=>winCard(x,''));
  const bridge=winCard('Type effect','Creatures you control are every creature type.',{type_line:'Artifact'});
  assert.equal(findings([engine,timer]).primary,undefined);
  const checks={Aura:{kind:'sameName',supported:true,byTen:.36},
    Victory:{kind:'artifactTotal',needed:30,chain:{parts:trio.map(c=>c.oracleId),setup:[bridge.oracleId]}}};
  const test=cards=>DeckAnalysisModel.winConditions(compile({isCommander:true,cards}),{},null,checks);
  assert.equal(test([timer,...trio]).more.length,0);
  const v=test([timer,...trio,bridge,engine]);
  assert.equal(v.primary,undefined);
  assert.equal(v.more.length,2);
  assert.ok(v.more.some(x=>/one name.*36.0%/.test(x.why)));
  assert.ok(v.more.some(x=>/five per search.*Type effect first.*30 artifacts.*resolution/.test(x.why) && x.allies.length===4));
});

test('Clues for attacks and actual energy income take precedence over incidental artifact text',()=>{
  const clue=winCard('Sleuth','At the beginning of your upkeep, investigate.\nWhenever you draw your second card each turn, put two +1/+1 counters on Sleuth.',{role:'commander'});
  const support=winCard('Rogue',"Tap two untapped artifacts you control: Target creature can't be blocked this turn.");
  assert.match(findings([clue,support]).primary.summary,/After your normal draw.*Rogue/);
  const lead=winCard('Power','Whenever you cast an artifact spell, you get {E}.',{role:'commander'});
  const make=winCard('Machine','Pay {E}{E}{E}: Create a tapped 3/3 colorless Robot artifact creature token.',{type_line:'Enchantment'});
  const source=winCard('Booster','When this creature enters, you get {E}{E}.',{type_line:'Artifact Creature'});
  assert.match(findings([lead,make,source]).primary.summary,/cast gives you one.*two more.*later turn/);
  assert.notEqual(findings([lead,make,{...source,type_line:'Creature'}]).primary?.title,'Turn energy into artifact attackers');
});

test('a secondary counter clock cannot leak back through the commander pattern',()=>{
  const ship=winCard('Vessel','Station\n1+ | At the beginning of combat on your turn, put two charge counters on up to one other target artifact.',{role:'commander',type_line:'Artifact — Spacecraft'});
  const timer=winCard('Timer','When this artifact has twenty or more charge counters on it, you win the game.',{type_line:'Artifact'});
  const factory=winCard('Forge','Whenever you cast an artifact spell, you may put a charge counter on this artifact.\nRemove three charge counters from this artifact: Create a 3/3 colorless Golem artifact creature token.',{type_line:'Artifact'});
  assert.equal(findings([ship,timer]).primary,undefined);
  const line=findings([timer,ship,factory]).primary;
  assert.equal(line.title,'Build an army of artifact creatures');
  assert.match(line.summary,/Forge.*third counter.*3\/3/);
  assert.doesNotMatch(line.summary,/Timer/);
});

test('extra lands feed landfall while an eight-mana reveal stays incidental',()=>{
  const text="Whenever this creature enters or attacks, reveal the top card of your library. You may cast that card without paying its mana cost if that spell's mana value is equal to or less than the number of differently named lands you control. If it's a land card, you may put it onto the battlefield tapped.";
  const lead=winCard('Guide',text,{role:'commander',mana_value:5});
  const late=winCard('Colossus','',{mana_value:8,power:'10'});
  const team=winCard('Team','Whenever a land you control enters, create two 1/1 green Plant creature tokens.',{mana_value:5,power:'4'});
  const pump=winCard('Growth','Trample\nWhenever a land you control enters, put two +1/+1 counters on target creature you control.',{mana_value:5,power:'4'});
  const w=findings([late,lead,team,pump]);
  assert.equal(w.primary.title,'Attack with a growing landfall army');
  assert.deepEqual(w.primary.pieces.map(p=>p[0].name),['Guide','Team','Growth']);
  assert.doesNotMatch(w.primary.summary,/Colossus/);
  assert.match(w.primary.summary,/later turns/);
  const a=compile({isCommander:true,cards:[lead,team,late]});
  const m={kind:'reveal',targets:['Team','Colossus'],entryLimit:[0,0,0,0,0,.75],attackLimit:[0,0,0,0,0,.9,0,0,.025],active:.8,repeat:.7};
  assert.match(playPattern(a,m).play,/Team/);
  assert.equal(playPattern(a,{...m,active:0,repeat:0}),null);
  const other=compile({isCommander:true,cards:[{...lead,text:'This creature gets +1/+1 for the number of differently named lands you control.'},late]});
  assert.equal(playPattern(other),null);
});

test('growth, attack and hand triggers require measured evidence and stay secondary',()=>{
  const ability='At the beginning of combat on your turn, each Bird creature you control explores.';
  const birds=['One','Two','Three'].map((n,i)=>winCard(n,i?'':ability,{role:i?'main':'commander',type_line:'Creature — Bird'}));
  const h=winCard('Hand','At the beginning of your upkeep, if you have exactly thirteen cards in your hand, you win the game.');
  const g=winCard('Grow','At the beginning of your upkeep, if this enchantment has twenty or more growth counters on it, you win the game.',{type_line:'Enchantment'});
  const a=winCard('Attack','Whenever this creature attacks, you win the game if there are twenty or more counters on it or you have twenty or more cards in hand.');
  assert.equal(findings([h,g,a]).primary,undefined);
  const result=DeckAnalysisModel.winConditions(compile({isCommander:true,cards:[...birds,a,g,h]}),{},undefined,{
    Hand:{kind:'hand',supported:true,byTen:.35},Grow:{kind:'growth',supported:false,byTen:0},
    Attack:{kind:'attack',supported:true,byTen:.3,handOnly:.1,countersOnly:.15,both:.05}
  });
  assert.equal(result.primary.title,'Grow the team through exploration');
  assert.match(result.primary.summary,/Leave a nonland/);
  assert.equal(result.more.length,2);
  assert.ok(result.more.some(m=>/35.0%.*at upkeep/.test(m.why)));
  assert.ok(result.more.some(m=>/30.0%.*on attack.*both 5.0%/.test(m.why)));
});

test('one lucky roll and an upkeep clock never displace a supported plan',()=>{
  const dice=winCard('Rock','Roll X six-sided dice, where X is the number of Cogs you control. If you rolled 6 exactly seven times, you win the game.',{type_line:'Artifact — Cog'});
  const timer=winCard('Timer','When this artifact has twenty or more charge counters on it, you win the game.',{type_line:'Artifact'});
  const source=winCard('Helper','{T}: Put a charge counter on target artifact.');
  const assess=(cards,req)=>DeckAnalysisModel.winConditions(compile({isCommander:true,cards}),{},null,req);
  assert.equal(findings([dice,timer]).primary,undefined);
  assert.equal(findings([dice,timer]).more.length,0);
  const req={Timer:{kind:'charge',supported:true,byTen:0.105,alone:24,sources:['Helper']}};
  assert.equal(assess([timer],req).more.length,0);
  const result=assess([timer,source,dice],req);
  assert.equal(result.primary,undefined);
  assert.equal(result.more.length,1);
  assert.match(result.more[0].why,/10.5% of trials/);
  assert.match(result.more[0].why,/turn 24/);
  assert.equal(result.more[0].allies[0].name,'Helper');
  const fast=winCard('Finisher','Whenever you cast an instant or sorcery spell, this creature deals 2 damage to each opponent.');
  const draw=winCard('Draw','Draw two cards.',{type_line:'Sorcery'});
  assert.equal(assess([timer,dice,source,fast,draw],req).primary.title,'Damage on cast');
});

test('unverified text cannot displace demonstrated damage',()=>{
  const stretch=winCard('Stretch','At the beginning of your upkeep, if you have 50 or more life, you win the game.');
  const blast=winCard('Burn','Whenever you cast an instant or sorcery spell, this creature deals 2 damage to each opponent.');
  const fuel=winCard('Draw','Draw two cards.',{type_line:'Sorcery'});
  assert.equal(findings([stretch]).primary.label,'Conditional win');
  assert.equal(findings([stretch,blast,fuel]).primary.title,'Damage on cast');
});

test('explicit wins preserve the condition and only use accessible evidence',()=>{
  const text='At the beginning of your upkeep, if you have 40 or more life, you win the game.';
  const root=winCard('Victory',text);
  const empty=[{...root,unknown:true},{...root,layout:'token'},
    {...root,faces_json:[{face_index:0,type_line:'Creature',oracle_text:'Flying'},{face_index:1,oracle_text:text}]},
    winCard('Reminder','Flying (If you win the game, this ends.)'),winCard('Mana','{T}: Add {G}.',{type_line:'Land'})];
  assert.equal(findings(empty).primary,undefined);
  assert.equal(findings([]).combos.length,0);
  const {primary}=findings([...empty,root]);
  assert.equal(primary.summary,text);
  assert.equal(primary.pieces.length,1);
  assert.equal(primary.pieces[0][0].name,'Victory');
});

test('a land needing several different names cannot supply an unconditional token plan',()=>{
  const gated=winCard('Land','Whenever this land or another land you control enters, if you control seven or more lands with different names, create a 2/2 black Zombie creature token.',{type_line:'Land'});
  const maker=winCard('Maker','Create a 1/1 white Soldier creature token.');
  const pump=winCard('Pump','Creatures you control get +1/+1.');
  assert.equal(findings([gated,maker,pump]).primary,undefined);
  assert.match(findings([{...gated,text:'Whenever a land you control enters, create a 2/2 black Zombie creature token.'},maker,pump]).primary.title,/tokens/);
});

test('incidental mill, subtype boosts and noncreature tokens do not imply a finish',()=>{
  const army=[winCard('One','Create a 1/1 white Soldier creature token.'),winCard('Two','Create two 1/1 white Soldier creature tokens.')];
  const buffs=winCard('Boost','Creatures you control get +1/+1.');
  assert.equal(findings([...army,winCard('Restricted','Commander creatures you control get +2/+2.'),
    winCard('Mill','Target player mills three cards.'),winCard('Self','You mill five cards.')]).primary,undefined);
  assert.equal(findings([buffs,winCard('Food','Create a Food token.'),winCard('Gold','Create two Treasure tokens.')]).primary,undefined);
  assert.match(findings([buffs,...army]).primary.title,/tokens/);
  const {primary}=findings([...army,winCard('Drain','Whenever a creature you control dies, each opponent loses 1 life.'),
    winCard('Outlet','Sacrifice a creature: Draw a card.')]);
  assert.match(primary.summary,/Drain/);
  assert.match(primary.summary,/Outlet/);
});

function strategyFor(cards,combos){
  const a=compile({isCommander:true,cards});
  const pattern=playPattern(a);
  return DeckAnalysisModel.deckStrategy(a,DeckAnalysisModel.winConditions(a,combos,pattern),pattern);
}

test('Deck Strategy identifies an offspring engine, a draw interaction, and backup token makers',()=>{
  const leader=winCard('Bird','Creature spells you cast gain offspring {2} as you cast them.',{role:'commander'});
  const entry=winCard('Companion','When this creature enters, draw a card.');
  const source=winCard('Army','Create two 1/1 white Soldier creature tokens.',{quantity:2});
  const payoff=winCard('Spark','Whenever another creature you control enters, this creature deals 1 damage to each opponent.');
  const wide=winCard('Banner','Creatures you control get +1/+1.');
  const guard=winCard('Shelter','Creatures you control gain indestructible until end of turn.');
  const cards=[leader,entry,source,payoff,wide,guard,winCard('Coins','Create two Treasure tokens.')];
  const copy=structuredClone(cards),s=strategyFor(cards);
  assert.equal(s.themes[0].name,'Creature tokens');
  assert.ok(s.themes.some(t=>t.name==='Entry triggers'));
  assert.equal(sum(s.themes[0].enablers),3);
  assert.ok(s.pairs.some(p=>/original and its copy each draw a card/.test(p.text)));
  assert.equal(s.support.find(p=>p.card.name==='Spark').count,3);
  assert.equal(s.depend.level,'Moderate');
  assert.ok(s.depend.alternate.cards.every(c=>c.raw.role!=='commander'));
  assert.equal(s.risks[0].title,'Board wipes');
  assert.equal(s.risks[0].answers[0].name,'Shelter');
  assert.deepEqual(cards,copy);
  const edited=strategyFor([leader,entry]);
  assert.equal(edited.themes[0].name,'Entry triggers');
  assert.equal(edited.depend.level,'High');
  assert.equal(edited.risks[0].title,'Commander removal');
  assert.equal(edited.depend.rows.length,0);
});

test('Commander dependency removes both leaders and requires a compatible main-deck pair',()=>{
  const main=winCard('First','Whenever you cast your second spell each turn, copy that spell if it targets a permanent or player.',{role:'commander'});
  const partner=winCard('Partner','Whenever you cast an instant or sorcery spell, this creature deals 1 damage to each opponent.',{role:'partner'});
  const instant=winCard('Trick','Target creature gets +1/+1 until end of turn.',{type_line:'Instant'});
  const payoff=winCard('Watcher','Whenever you cast a noncreature spell, draw a card.');
  const s=strategyFor([partner,instant,main]);
  assert.equal(s.themes[0].name,'Spellslinger');
  assert.equal(s.depend.level,'High');
  assert.equal(s.depend.leaders.length,2);
  const backup=strategyFor([main,instant,partner,payoff]);
  assert.equal(backup.depend.level,'Moderate');
  assert.deepEqual(backup.depend.alternate.cards.map(c=>c.name),['Trick','Watcher']);
  const independent=strategyFor([winCard('Leader','Flying',{role:'commander'}),payoff,
    winCard('Observer',payoff.text),winCard('Third',payoff.text),
    ...['A','B','C'].map(n=>winCard(n,'Draw a card.',{type_line:'Instant'}))]);
  assert.equal(independent.depend.level,'Low');
  assert.equal(independent.themes[0].name,'Spellslinger');
});

test('Low synergy needs a narrow unsupported reward and spares lands, interaction, combo pieces and unknowns',()=>{
  const engine=[winCard('Lead','Whenever you gain life, each opponent loses 1 life.',{role:'commander'}),winCard('Life','Lifelink')];
  const orphan=winCard('Lonely','Other Elf creatures you control get +1/+1.',{type_line:'Creature — Elf'});
  const answers=winCard('Answer',orphan.text,{roleTags:{Interaction:['spot-removal']}});
  const land=winCard('Land',orphan.text,{type_line:'Land'});
  const combo=winCard('Piece',orphan.text);
  const cards=[...engine,orphan,answers,land,combo];
  const matches={included:[match(['Infinite damage'],['Piece','Life'])]};
  const s=strategyFor(cards,matches);
  assert.deepEqual(s.review.map(r=>r.card.name),['Lonely']);
  assert.match(s.review[0].text,/Elf support.*0/);
  assert.equal(strategyFor([...cards,winCard('Missing','',{unknown:true})],matches).review.length,0);
  const elves=['A','B'].map(n=>winCard(n,'',{type_line:'Creature — Elf'}));
  assert.equal(strategyFor([...cards,...elves],matches).review.length,0);
});

test('Strategy distinguishes real triggers, excludes reminder text, reverse faces and incomplete evidence',()=>{
  const commander=winCard('Lead','Whenever the final chapter ability of a Saga you control resolves, draw a card.',{role:'commander'});
  const saga=winCard('Chapter','I — Draw a card.',{type_line:'Enchantment — Saga'});
  const blank=[commander,winCard('Face','',{faces_json:[{face_index:0,type_line:'Creature'},{face_index:1,type_line:saga.type_line}]}),
    {...saga,unknown:true},{...saga,isToken:true},winCard('Reminder','Flying (Whenever you gain life, draw a card.)'),winCard('Life','Lifelink')];
  assert.equal(strategyFor(blank).themes.length,0);
  assert.equal(strategyFor([]).pairs.length,0);
  const s=strategyFor([...blank,saga]);
  assert.equal(s.themes[0].name,'Sagas');
  assert.equal(s.themes[0].enablers.length,1);
  assert.ok(s.risks.some(r=>r.title==='Enchantment removal'));
  assert.equal(s.depend.level,'High');
});

test('Strategy recognizes compatible counter sources, distinct graveyard risks and actual spell copies',()=>{
  const counterDeck=[winCard('Mover','Whenever one or more creatures you control with counters on them deal combat damage to a player, you may draw a card and proliferate.',{role:'commander'}),
    winCard('Source','Put a +1/+1 counter on target creature.'),winCard('Bonus','Creatures you control with counters on them gain double strike until end of turn.')];
  const s=strategyFor(counterDeck);
  assert.equal(s.themes[0].name,'+1/+1 counters');
  assert.equal(s.depend.level,'Moderate');
  assert.deepEqual(s.themes.map(t=>t.name),strategyFor(counterDeck.reverse()).themes.map(t=>t.name));
  const grave=strategyFor([winCard('Recover','Return target creature card from your graveyard to the battlefield.',{role:'commander'}),
    winCard('Fill','Mill three cards.')]);
  assert.ok(grave.risks.some(r=>r.title==='Graveyard exile'));
  const copyDeck=strategyFor([winCard('Copy','Copy target instant or sorcery spell.',{role:'commander',type_line:'Instant'}),
    winCard('Cast','Whenever you cast an instant or sorcery spell, draw a card.'),
    winCard('Mage','Whenever you cast or copy an instant or sorcery spell, create a Treasure token.')]);
  const copies=copyDeck.themes.find(t=>t.name==='Spell copies');
  assert.deepEqual(copies.payoffs.map(c=>c.name),['Mage']);
});

const {runStarts}=require('../static/js/deck_opening_worker.js');
function simulate(rows,{identity='WUR',leaderIndex=0,seed=29,...criteria}={}){
  const a=compile({isCommander:true,cards:rows});
  const cards=library(a.all);
  return runStarts({cards,leaders:a.leaders,leaderIndex,identity,seed,settings:{lo:0,hi:7,required:[],...criteria}});
}

test('500 starts share shuffles across rules and replay the exact opening and free mulligan',()=>{
  const rows=[leader,{...land('Plains'),quantity:35},{...splicer,quantity:64}];
  const initial=simulate(rows,{lo:2,hi:4}).trials;
  const changed=simulate(rows,{lo:3,hi:4}).trials;
  assert.equal(initial.length,500);
  assert.deepEqual(new Set(initial.map(s=>s.group)),new Set(['first','free','again']));
  assert.deepEqual(initial.map(s=>s.first),changed.map(s=>s.first));
  assert.notDeepEqual(initial.map(s=>s.group),changed.map(s=>s.group));
  const cards=Array.from({length:99},(_,id)=>({id}));
  for(const x of initial){
    const session=DeckAnalysisModel.openingSession(cards,'multiplayer',DeckAnalysisModel.opening.seededRandom(x.key));
    assert.deepEqual(session.state().cards.map(c=>c.id),x.first);
    if(x.group!=='first')session.mulligan();
    assert.deepEqual(session.state().cards.map(c=>c.id),x.hand);
    assert.equal(!!x.result,x.group!=='again');
    if(!x.result)continue;
    const drawn=x.result.rows.map(r=>r.draw);
    assert.equal(new Set([...x.hand,...drawn]).size,12);
    assert.equal(x.result.rows.length,5);
  }
  assert.ok(simulate(rows,{required:['U']}).trials.every(x=>x.group==='again'&&!x.result));
  assert.throws(()=>simulate([leader,{...land('Plains'),quantity:6}]),/seven/);
});

test('T1 and T2 count distinct board plays, including a token spell or commander but excluding interaction and pure draw',()=>{
  const plains={...land('Plains'),quantity:11};
  function turns(card){
    const {trials}=simulate([plains,card]);
    return trials.filter(x=>x.hand.includes(11)).map(x=>x.result.rows.slice(0,2).map(r=>r.play));
  }
  for(const card of [
    spell('Scout','{W}'),rock('Mind Stone','{1}','{T}: Add {C}.'),
    spell('Recruit','{W}','Create a 1/1 white Soldier creature token.','Sorcery'),
    spell('Blessing','{W}','','Enchantment'),spell('Walker','{W}','','Planeswalker')
  ]){
    const outcomes=turns(card);
    assert.ok(outcomes.length>0&&outcomes.every(([t1,t2])=>t1&&!t2),card.card_name);
  }
  assert.ok(turns(spell('Companion','{1}{W}')).every(([t1,t2])=>!t1&&t2));
  for(const card of [land('Plains'),spell('Removal','{W}','Destroy target creature.'),
    spell('Wipe','{W}','Destroy all creatures.','Sorcery'),
    spell('Draw','{W}','Draw two cards.','Instant')]){
    assert.ok(turns(card).every(([t1,t2])=>!t1&&!t2),card.card_name);
  }
  const cmd={...spell('Captain','{W}'),role:'commander'};
  const {trials}=simulate([cmd,plains]);
  assert.ok(trials.every(x=>x.result.rows[0].play&&!x.result.rows[1].play));
});

test('mana timing uses the selected commander, exact pips, tapped lands and distinct reasons for missing mana',()=>{
  const captain={...spell('Captain','{W}{W}'),role:'commander'};
  const partner={...spell('Partner','{1}{U}'),role:'partner'};
  const plains={...land('Plains'),quantity:15};
  const a=simulate([captain,partner,plains]);
  const b=simulate([captain,partner,plains],{leaderIndex:1});
  assert.equal(a.manaNeeded,2);
  assert.ok(a.trials.every(x=>x.result.by===2&&x.result.enough===2));
  assert.ok(b.trials.every(x=>x.result.by===0&&x.result.enough===2));
  const tapped=simulate([leader,{...path,quantity:15}]);
  assert.ok(tapped.trials.every(x=>x.result.by===4&&x.result.rows[2].played===3));
  const unknown=simulate([{...captain,mana_cost:'{X}{W}'},plains]);
  assert.equal(unknown.manaNeeded,null);
  assert.ok(unknown.trials.every(x=>x.result.rows.every((r,i)=>r.played===i+1)));
});

test('a missed land drop stays missed after drawing a later land',()=>{
  const {trials}=simulate([{...land('Island'),quantity:4},{...splicer,quantity:15}]);
  const example=trials.find(x=>x.result.rows[0].land==null&&x.result.rows[1].land!=null);
  assert.ok(example);
  assert.equal(example.result.rows[1].played,1);
  for(const x of trials){
    const ids=new Set();
    for(const row of x.result.rows){
      if(row.land!=null)ids.add(row.land);
      assert.equal(row.played,ids.size);
    }
  }
});

test('modal lands can cover a land drop without also casting the same card',()=>{
  const modal={...spell('Bird // Meadow','{W}'),layout:'modal_dfc',faces_json:[
    {type_line:'Creature',mana_cost:'{W}',oracle_text:''},
    {type_line:'Land',face_name:'Meadow',oracle_text:'{T}: Add {W}.'}
  ]};
  const {trials}=simulate([modal,{...splicer,quantity:14}],{required:['W']});
  const kept=trials.filter(x=>x.result);
  assert.ok(kept.length);
  for(const {result} of kept){
    assert.equal(result.rows[0].land,0);
    assert.equal(result.access.W,1);
    assert.ok(result.rows.every(r=>!r.play&&r.played===1));
  }
});

test('fetching a basic plays one land, respects tapped entry and removes the fetched copy from later draws',()=>{
  const wilds=land('Wilds','{T}, Sacrifice this land: Search your library for a basic land card, put it onto the battlefield tapped, then shuffle.');
  const basic={...land('Plains'),type_line:'Basic Land — Plains'};
  const {trials}=simulate([wilds,basic,{...splicer,quantity:14}],{identity:'W'});
  const fetched=trials.filter(x=>x.result.rows[0].choice==='Plains');
  assert.ok(fetched.length>0);
  for(const {result} of fetched){
    assert.equal(result.rows[0].land,0);
    assert.equal(result.rows[0].tapped,true);
    assert.equal(result.access.W,2);
    assert.ok(result.rows.every(r=>r.played===1&&r.draw!==1));
  }
});

test('accelerating a three-mana board play counts on T2 and does not count a second land',()=>{
  const rock1=rock('Sol Ring','{1}','{T}: Add {C}{C}.');
  const {trials}=simulate([rock1,land('Plains'),splicer,{...spell('Expensive','{8}'),quantity:12}]);
  const games=trials.filter(x=>[0,1,2].every(i=>x.hand.includes(i)));
  assert.ok(games.length>0);
  for(const {result} of games){
    assert.equal(result.rows[0].rock,0);
    assert.equal(result.rows[0].play,true);
    assert.equal(result.rows[1].play,true);
    assert.equal(result.rows[1].played,1);
  }
});

// The same rules should work with renamed cards and reordered deck lists.
const loreLeader=winCard('Keeper','Whenever Keeper attacks, you may remove a lore counter from each of any number of Sagas you control. Put a +1/+1 counter on Keeper for each lore counter removed this way.',{role:'commander'});
const chapterCard=(name,text,extra={})=>winCard(name,text,{type_line:'Enchantment — Saga',...extra});
const flight=chapterCard('Journey',"I — Exile up to one target creature.\nII — Target creature you control gets +2/+2 and gains flying until end of turn.\nIII — Return the exiled card to the battlefield under its owner's control.");
const armySaga=chapterCard('Legion','I, II, III, IV — Create three 2/2 white Knight creature tokens.\nV — Ultimate End — Other creatures you control get +2/+2 until end of turn. Put an indestructible counter on each of them.',{type_line:'Enchantment Creature — Saga Knight'});
const dog=winCard('Scout',"Whenever Scout attacks, exile up to one other target nonland permanent. At the beginning of the next end step, return that card to the battlefield under its owner's control.");
const copySaga=winCard('Scribe',"Whenever Scribe or an enchanted creature you control deals combat damage to a player, you may create a token that's a copy of a nonlegendary enchantment you control. Do this only once each turn.");
const stone=winCard('Relic',"{5}{W}, {T}: Harness Relic.\n∞ — At the beginning of your end step, exile up to one other target nonland permanent you control, then return that card to the battlefield under its owner's control.",{type_line:'Legendary Artifact'});
const wings=winCard('Wings','Enchant creature you control\nEnchanted creature has flying and hexproof.\nWhenever a creature you control enters, you may pay {1}. If you do, attach this Aura to that creature.',{type_line:'Enchantment — Aura'});
const veil=winCard('Veil','Put a +1/+1 counter on target creature you control. It gains hexproof until end of turn.',{type_line:'Instant',mana_value:1});
const rewardDraw=winCard('Reward','Whenever you put one or more +1/+1 counters on a creature you control, you may draw that many cards. Do this only once each turn.',{type_line:'Enchantment'});

test('repeat chapter I removal and deliver commander damage before suggesting a temporary boost',()=>{
  const limits=chapterCard('A restriction','I — Exile target creature an opponent controls with power 3 or greater.\nII — Draw a card.');
  const cards=[loreLeader,limits,flight,armySaga,wings,veil,rewardDraw];
  for (const list of [cards,[...cards].reverse()]) {
    const a=compile({isCommander:true,cards:list});
    const {primary,more}=DeckAnalysisModel.winConditions(a);
    assert.deepEqual(primary.pieces.map(([c])=>c.name),['Keeper','Journey','Wings']);
    assert.match(primary.summary,/chapter I of Journey to exile a creature before combat/);
    assert.match(primary.summary,/one to zero.*next turn/);
    assert.match(primary.summary,/\+1\/\+1 counter per lore counter removed.*21 total combat damage from Keeper/);
    assert.doesNotMatch(primary.summary,/chapter II|Reward/);
    assert.equal(primary.groups.find(g=>g.label==='chapter I removal').rows.length,2);
    assert.ok(more.some(p=>/I–IV.*three 2\/2.*Knight.*chapter V/.test(p.why)));
  }
  const noFlight=playPattern(compile({isCommander:true,cards:[loreLeader,limits,{...flight,unknown:true}]}));
  assert.match(noFlight.play,/opponent controls with power 3 or greater/);
  assert.doesNotMatch(noFlight.play,/Journey/);
});

test('Saga backups have distinct timing, valid targets, and commander-independent evidence',()=>{
  const legendary={...flight,card_name:'Legend',oracleId:'Legend',type_line:'Legendary Enchantment — Saga'};
  const until=chapterCard('Temporary','I — Seal — Exile target creature an opponent controls until this Saga leaves the battlefield.\nII — Draw a card.');
  const s=strategyFor([loreLeader,flight,legendary,until,armySaga,dog,stone,copySaga,wings]);
  assert.equal(s.themes[0].name,'Sagas');
  assert.equal(s.depend.level,'Moderate');
  assert.match(s.depend.text,/Scout.*Scribe.*Relic.*without Keeper/);
  assert.ok(s.depend.alternate.cards.every(c=>c.raw.role!=='commander'));
  assert.deepEqual(s.pairs.slice(0,3).map(p=>p.cards[1].name),['Keeper','Scout','Scribe']);
  const example=name=>s.pairs.find(p=>p.cards[1].name===name).text;
  assert.match(example('Scout'),/attacks.*next end step.*before chapter III/);
  assert.match(example('Scribe'),/Once each turn.*enchanted creature.*combat damage to a player.*nonlegendary.*three 2\/2/);
  assert.match(example('Wings'),/enchanted Keeper deals combat damage to a player.*Scribe/);
  assert.match(example('Relic'),/harnessed.*start of your end step.*immediately/);
  const supports=(card,target)=>s.support.find(p=>p.card.name===card).rows.some(c=>c.name===target);
  assert.equal(supports('Scribe','Legend'),false);
  assert.equal(supports('Scout','Temporary'),false);
  assert.equal(supports('Relic','Temporary'),false);
  assert.equal(supports('Keeper','Temporary'),true);
  assert.equal(strategyFor([loreLeader,flight,{...stone,unknown:true}]).depend.level,'High');
  assert.equal(strategyFor([loreLeader,legendary,copySaga]).depend.level,'High');
  assert.equal(strategyFor([loreLeader,flight,{...dog,text:dog.text.replace('nonland permanent','creature')}]).depend.level,'High');
});

test('protecting an attacker and producing Knights take precedence over incidental token and counter triggers',()=>{
  const body=chapterCard('Spider','I — Create a 2/1 green Spider creature token with reach.\nII — Put a +1/+1 counter on target creature you control.');
  const makers=Array.from({length:5},(_,i)=>winCard('Token maker '+i,'Create a 1/1 white Soldier creature token.'));
  const cards=[loreLeader,flight,armySaga,body,wings,veil,rewardDraw,...makers];
  const s=strategyFor(cards);
  assert.ok(!s.themes.some(t=>t.name==='Creature tokens'||t.name==='Go wide'));
  const pair=name=>s.pairs.find(p=>p.cards.some(c=>c.name===name));
  assert.match(pair('Wings').text,/on Keeper for flying and hexproof/);
  assert.match(pair('Veil').text,/Hold Veil for removal targeting Keeper/);
  assert.match(pair('Legion').text,/I–IV.*three 2\/2.*before chapter V/);
  assert.match(pair('Reward').text,/several Sagas.*draw that many cards once each turn/);
  for (const name of ['Wings','Veil','Reward','Legion']) assert.equal(pair(name).cards[0].name,'Keeper');
  assert.ok(!s.pairs.some(p=>p.cards.some(c=>c.name==='Spider')));
  const alternative=DeckAnalysisModel.winConditions(compile({isCommander:true,cards})).more;
  assert.ok(!alternative.some(p=>/Spider|Token maker/.test(p.why)));
});

test('prefer repeated production over a cheap one-shot or an unrelated ability on the same card',()=>{
  const lead=winCard('Watch','Whenever another creature you control enters, this creature deals 1 damage to each opponent.',{role:'commander'});
  const single=winCard('Burst','Create a 1/1 white Soldier creature token.',{mana_value:1,type_line:'Sorcery'});
  const entry=winCard('Arrival','When this creature enters, create a 1/1 white Soldier creature token.\nWhenever you attack, scry 1.',{mana_value:2});
  const steady=winCard('Foundry','At the beginning of your upkeep, create a 1/1 white Soldier creature token.',{mana_value:4,type_line:'Enchantment'});
  const cards=[lead,single,entry,steady];
  for (const list of [cards,[...cards].reverse()]) {
    const s=strategyFor(list);
    assert.equal(s.pairs[0].cards[0].name,'Foundry');
    assert.equal(s.support[0].count,3);
    assert.equal(findings(list).primary.pieces[1][0].name,'Foundry');
  }
  assert.equal(strategyFor([lead,single]).pairs[0].cards[0].name,'Burst');
});

test('specific token rewards and forced sacrifices do not supply a general creature engine',()=>{
  const token=winCard('Army','Create two 1/1 green Elf creature tokens.');
  const coins=winCard('Mint','Whenever a Treasure token you control enters, draw a card.',{role:'commander'});
  assert.equal(strategyFor([coins,token]).pairs.length,0);
  const spark=winCard('Spark','Whenever another creature you control enters, draw a card.',{role:'commander'});
  assert.equal(strategyFor([spark,winCard('Gift','Target opponent may create a 2/2 green Beast creature token.')]).pairs.length,0);
  const drain=winCard('Drain','Whenever a creature you control dies, each opponent loses 1 life.',{role:'commander'});
  for (const text of ['Whenever you sacrifice a creature, draw a card.', 'Each opponent must sacrifice a creature, then discard a card.']) {
    assert.equal(strategyFor([token,drain,winCard('Observer',text)]).pairs.length,0);
  }
});

test('cast examples use the matching ability, hold protection and never award magecraft for creature copies',()=>{
  const lead=winCard('Caster','Whenever you cast an instant or sorcery spell, this creature deals 2 damage to each opponent.\nWhenever you cast a noncreature spell, create a Treasure token.',{role:'commander'});
  const rock=winCard('Rock','{T}: Add {C}.',{type_line:'Artifact'});
  const shield=winCard('Shield','Target creature gains hexproof until end of turn.',{type_line:'Instant',mana_value:1});
  const spell=winCard('Study','Draw two cards.',{type_line:'Sorcery',mana_value:3});
  assert.match(strategyFor([lead,rock]).pairs[0].text,/Treasure/);
  assert.match(strategyFor([lead,shield]).pairs[0].text,/Save Shield/);
  const s=strategyFor([lead,spell,shield]);
  assert.equal(s.pairs[0].cards[0].name,'Study');
  assert.match(s.pairs[0].text,/2 damage/);
  assert.equal(s.support[0].count,2);
  assert.equal(strategyFor([winCard('Clone','Copy target creature spell.',{role:'commander'}),
    winCard('Mage','Whenever you cast or copy an instant or sorcery spell, draw a card.')]).themes.length,0);
  const double=winCard('Leader','Whenever you attack, creatures you control with counters on them gain double strike until end of turn.',{role:'commander'});
  assert.equal(findings([double,veil,winCard('Extra','Remove a +1/+1 counter from this creature: Scry 1.')]).primary,undefined);
});

test('a secondary strategy is not evidence that the primary strategy works without the commander',()=>{
  const lead=winCard('Lead','Whenever you gain life, each opponent loses 1 life.',{role:'commander'});
  const life=winCard('Life','Lifelink');
  const army=Array.from({length:4},(_,i)=>winCard('Army '+i,'Create two 1/1 white Soldier creature tokens.'));
  const rewards=['A','B'].map(n=>winCard(n,'Whenever a creature token you control deals combat damage to a player, draw a card.'));
  const s=strategyFor([lead,life,...army,...rewards]);
  assert.equal(s.themes[0].name,'Life gain');
  assert.equal(s.depend.level,'High');
  assert.equal(s.depend.alternate,undefined);
  assert.deepEqual(s.depend.alternatives,[]);
  assert.equal(s.depend.secondary.name,'Creature tokens');
  assert.deepEqual(s.depend.rows,[]);
});

test('commander dependency checks all parts of a sacrifice finish and keeps partial evidence separate',()=>{
  const source=winCard('Source','Create two 1/1 white Soldier creature tokens.');
  const outlet=winCard('Outlet','{2}, {T}, Sacrifice another creature: Scry 1.');
  const drain=winCard('Drain','Whenever another creature you control dies, each opponent loses 1 life.');
  const main=[source,outlet,drain];
  for (const [index,label] of ['token source','sacrifice outlet','death trigger'].entries()) {
    const list=main.map((c,i)=>i===index?{...c,role:'commander'}:c);
    const s=strategyFor(list);
    assert.equal(s.themes[0].name,'Aristocrats');
    assert.equal(s.depend.level,'High');
    assert.ok(s.depend.text.includes(label));
    assert.equal(s.depend.alternate,undefined);
    if(index!==1) assert.equal(s.depend.partial.length,1);
    const replacement={...main[index],card_name:'Backup',oracleId:'Backup'};
    const backed=strategyFor([...list,replacement]);
    assert.equal(backed.depend.level,'Moderate');
    assert.ok(backed.depend.alternate.cards.every(c=>c.raw.role!=='commander'));
    assert.equal(backed.depend.alternate.cards.length,3);
    assert.match(backed.depend.alternate.text,/Backup/);
    assert.equal(strategyFor([...list,{...replacement,unknown:true}]).depend.level,'High');
    assert.equal(strategyFor([...list,{...replacement,role:'partner'}]).depend.level,'High');
  }
});

test('the dependency detail keeps distinct primary alternatives without duplicates or command-zone cards',()=>{
  const s=strategyFor([loreLeader,flight,dog,stone,copySaga]);
  assert.equal(s.depend.alternatives.length,3);
  assert.ok(s.depend.alternatives.flatMap(p=>p.cards).every(c=>c.raw.role!=='commander'));
  assert.equal(s.depend.secondary,undefined);
});

test('a partner-specific play wins over a generic fallback regardless of input order',()=>{
  const first=winCard('First','Lifelink',{role:'commander'});
  const partner={...loreLeader,role:'partner'};
  const main=[flight,winCard('Burst','Create a 1/1 white Soldier creature token.',{type_line:'Sorcery',mana_value:1}),
    winCard('Workshop','At the beginning of your upkeep, create a 1/1 white Soldier creature token.',{mana_value:3}),
    winCard('Outlet','Sacrifice a creature: Draw a card.'),
    winCard('Drain','Whenever another creature you control dies, each opponent loses 1 life.')];
  const rows=[first,partner,...main];
  for (const list of [rows,[...rows].reverse()]) {
    const pattern=playPattern(compile({isCommander:true,cards:list}));
    assert.match(pattern.title,/chapter I/);
    assert.equal(pattern.cards[0].name,'Keeper');
    assert.match(findings(list).primary.title,/Commander damage with Keeper/);
  }
  const backup=playPattern(compile({isCommander:true,cards:[first,...main]}));
  assert.equal(backup.title,'Sacrifice tokens');
  assert.match(backup.play,/Workshop/);
});
