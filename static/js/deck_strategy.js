/* Deck Strategy. Connect actual sources and rewards, then remove the command
   zone from those same connections to see which interactions survive. */
(function(model) {
  'use strict';
  const says = rule => face => rule.test(face.text);
  const type = name => face => face.card.types.includes(name);
  const creature = type('Creature');
  const spell = c => /\b(?:Instant|Sorcery)\b/.test(c.type);
  const noncreature = c => !creature(c) && !c.card.land;
  const tokens = c => c.makesTokens;
  const saga = c => /\bSaga\b/.test(c.type);
  const team = c => !c.chapters?.army && teamBonus(c);
  const teamBonus = says(/(?:^|[.:,—] )(?:other |attacking )?creatures you control (?:get \+(?:[1-9]\d*|X)\/\+|gain [^.\n]*(?:double strike|trample))|put a \+1\/\+1 counter on each creature you control/im);
  const counter = c => !model.protectionSpell(c) && addsCounters(c);
  const addsCounters = says(/\b(?:put|distribute) [^.\n]*\+1\/\+1 counters? (?:on|equal to)|enters (?:the battlefield )?with [^.\n]*\+1\/\+1 counters?|\bsupport (?:X|\d+)|\bravenous\b/i);
  const sacrifice = model.sacrificeOutlet;
  const dies = says(/whenever (?:another |a |one or more (?:other )?)creatures? (?:you control )?dies?,/i);
  const life = says(/\byou gain (?:\w+ life|life equal to)|\blifelink\b/i);
  const selfMill = says(/(?:^|[:.,—] |then )(?:you |each player )?(?:mills? (?:\w+|\d+)|surveil \d+)/im);
  const equipment = c => /\bEquipment\b/.test(c.type);
  const ownEntry = c => creature(c) && c.text.split('\n').some(line=>{
    const name=line.match(/\bwhen ([^,\n]+) enters(?: the battlefield)?,/i)?.[1];
    return name && (name===c.short || name===c.name || /^this (?:artifact |enchantment )?creature$/i.test(name));
  });
  const onEntry = c => c.text.split('\n').some(line=>entryTrigger.test(line) && !/attach this Aura to that creature/i.test(line));
  const entryTrigger = /whenever (?:another |a |one or more (?:other )?)creatures? (?:you control enters?|enters? (?:the battlefield )?under your control),/i;
  const identity = c => c.card.raw.oracleId || c.card.name;
  const distinct = rows => new Set(rows.map(identity)).size;
  const unique = rows => [...new Set(rows)];
  const any = (...tests) => c => tests.some(test=>test(c));
  const grounded = c => !c.card.land && c.card.types[0]!=='Other';
  const instantCast = /whenever you cast (?:or copy )?an instant or sorcery spell,/i;
  const noncreatureCast = /whenever you cast a noncreature spell,/i;
  const payoffText = trigger => (source,reward) => {
    // A card may have multiple cast triggers. Describe the matching ability.
    const line = reward.text.split('\n').find(s=>trigger.test(s));
    if (source.reactive) return `Save ${source.short} until you need its effect. Casting it can also trigger ${reward.short}.`;
    if (/only once|only the first|only twice|, if |you may /i.test(line))
      return `Casting ${source.short} can trigger ${reward.short}. ${line}`;
    const effect = line.match(/deals (\d+) damage to each opponent/i);
    if (effect) return 'Casting '+source.short+' triggers '+reward.short+' for '+effect[1]+' damage to each opponent.';
    if (/create [^.\n]*creature token/i.test(line)) return 'Cast '+source.short+' with '+reward.short+' in play to make a creature token.';
    if (/create a Treasure token/i.test(line)) return 'Casting '+source.short+' makes a Treasure through '+reward.short+'.';
    return 'Casting '+source.short+' can trigger '+reward.short+'.';
  };

  function sagaPlay(s,p) {
    if (!/remove a lore counter/i.test(p.text))
      return `Resolving the final chapter of ${s.short} triggers ${p.short}.`;
    if (!model.rewindsSagas(p) || !s.chapters?.removal)
      return `Attack with ${p.short} and remove a lore counter from ${s.short} to repeat a chapter on a later turn.`;
    const next = `When ${p.short} attacks, remove the only lore counter from ${s.short}. Adding the next lore counter lets you ${s.chapters.removal} again.`;
    const evasion = /^II — Target creature you control gets \+\d+\/\+\d+ and gains flying until end of turn\./m.test(s.text);
    return next + (evasion ? ' Advance to chapter II if flying would make the attack lethal.' : '') +
      (s.chapters.returns ? ' Chapter III returns the exiled cards.' : '');
  }

  // A blink restarts an actual card. Copying creates a new Saga and
  // cannot use a legendary enchantment with this particular trigger.
  const enchantedCopy = says(/whenever [^,\n]+ or an enchanted creature you control deals combat damage to a player, you may create a token that.s a copy of a nonlegendary enchantment you control\. Do this only once each turn/i);
  function sagaBackups(connect) {
    const restart = c => c.chapters?.first && !c.chapters.untilLeaves;
    const reset = s => s.chapters.returns && s.chapters.removal ?
      ' Do this before chapter III so the earlier cards stay exiled.' : '';
    const attack = says(/whenever [^,\n]+ attacks, exile up to one other target nonland permanent(?: you control)?\. At the beginning of the next end step, return that card to the battlefield under its owner's control/i);
    const endStep = c => /: Harness /i.test(c.text) && /∞ — At the beginning of your end step, exile up to one other target nonland permanent you control, then return that card to the battlefield under its owner's control/i.test(c.text);
    connect('Sagas',restart,attack,(s,p)=>
      `When ${p.short} attacks, exile the original Saga. It returns at the next end step as a new Saga and repeats chapter I.`+reset(s));
    connect('Sagas',c=>c.chapters?.first && /\bEnchantment\b/.test(c.type) && !/\bLegendary\b/.test(c.type),enchantedCopy,(s,p)=>
      `Once each turn, when ${p.short} or an enchanted creature you control deals combat damage to a player, you can copy this nonlegendary Saga. Start the copy at chapter I${s.chapters.army?' to make '+s.chapters.army.tokens:''}.`,
      {prefer:c=>!!c.chapters.army});
    connect('Sagas',restart,endStep,(s,p)=>
      `Once harnessed, ${p.short} can blink the original Saga at the start of your end step. It returns immediately and repeats chapter I.`+reset(s),
      {prefer:c=>c.chapters.returns && /artifact|permanent/.test(c.chapters.removal)});
  }

  // Each connection describes one compatible event. A token entering does
  // not count as a cast, and making Treasures does not supply creatures.
  function connections(pool,leaders) {
    const families = new Map();
    const thin = [];
    function connect(name,source,reward,why,{focus,review,risk,prefer}={}) {
      const sources=pool.filter(source), rewards=pool.filter(reward);
      if (!rewards.length) return;
      if (review) for (const card of rewards) {
        const others=sources.filter(c=>identity(c)!==identity(card));
        if (!source(card) && distinct(others)<=1) thin.push({card,others,review});
      }
      if (!sources.length) return;
      const hasOther=(c,rows)=>rows.some(r=>identity(c)!==identity(r));
      const enablers=sources.filter(c=>hasOther(c,rewards));
      if (!enablers.length) return;
      if (prefer) enablers.sort((a,b)=>Number(prefer(b))-Number(prefer(a)));
      else if (source===tokens) enablers.sort((a,b)=>Number(b.leader)-Number(a.leader) ||
        Number(b.recurringMaker)-Number(a.recurringMaker));
      const payoffs=rewards.filter(c=>hasOther(c,sources));
      if (!families.has(name)) families.set(name,{name,links:[],risk});
      const family=families.get(name);
      const focused=focus && leaders.some(c=>(enablers.includes(c)||payoffs.includes(c)) && focus(c));
      family.links.push({enablers,payoffs,why,focused});
    }

    const offspring=says(/creature spells you cast gain offspring/i);
    // A Treasure or Clue trigger does not reward arbitrary creature tokens.
    const tokensMatter=says(/\b(?:a|another|one or more) (?:creature )?tokens? (?:you control )?(?:enters?|attacks?|deals? combat damage|leaves?|would be created)|(?:^|[.:—] )(?:creature )?tokens you control (?:have|get)|\bpopulate\b/im);
    const tokenFocus=any(offspring,tokensMatter,says(/sacrifice another creature: create X|sacrifice X Squirrels/i));
    connect('Creature tokens',tokens,tokensMatter,(s,p)=>{
      if (/whenever a creature token you control deals combat damage to a player, draw a card/i.test(p.text))
        return 'When a token from '+s.short+' deals combat damage to a player, '+p.short+' draws you a card.';
      if (/tokens would be created under your control/i.test(p.text)) return p.short+' changes how many tokens you make with '+s.short+'.';
      if (/\bpopulate\b/i.test(p.text)) return 'Use '+p.short+' to populate a creature token made by '+s.short+'.';
      return 'Creature tokens from '+s.short+' can benefit from '+p.short+'’s token ability.';
    },
      {focus:tokenFocus,risk:'creatures'});
    connect('Creature tokens',tokens,onEntry,(s,p)=>{
      const damage=p.text.match(/whenever (?:another |a )creature you control enters, [^.\n]*deals (\d+) damage to each opponent/i);
      return damage ? 'Each creature token from '+s.short+' triggers '+p.short+' for '+damage[1]+' damage to each opponent.' :
        'Creature tokens from '+s.short+' can trigger '+p.short+' as they enter.';
    },{focus:tokenFocus,risk:'creatures'});
    connect('Creature tokens',tokens,team,
      (s,p)=>'Build an army with '+s.short+', then use '+p.short+' to boost the attack.',
      {focus:tokenFocus,risk:'creatures'});
    const fresh=says(/(?:^|, |: )exile (?:another |up to one )?target (?:nonland permanent|creature) you control[^\n]*return (?:it|that card)/im);
    connect('Entry triggers',any(offspring,fresh),ownEntry,(s,p)=>{
      const copy=offspring(s);
      const line=copy?'Pay the offspring cost as you cast '+p.short+'. ':'Use '+s.short+' to exile and return '+p.short+'. ';
      if (copy && /when this (?:artifact |enchantment )?creature enters, draw a card\./i.test(p.text))
        return line+'The original and its copy each draw a card.';
      return line+(copy?'The copy gets its own entry trigger.':'Its entry ability triggers again.');
    },{risk:'creatures'});
    connect('Go wide',tokens,any(team,says(/whenever you attack, [^.\n]*number of opponents you attacked|number of attacking creatures/i)),
      (s,p)=>/number of attacking creatures/i.test(p.text)?
        'Each attacking token from '+s.short+' increases the size of '+p.short+'’s attack bonus.':
        'Use '+p.short+' to reward a wide attack with tokens from '+s.short+'.',
      {focus:says(/whenever you attack, [^.\n]*number of opponents you attacked/i),risk:'creatures'});

    const bonus=says(/creatures? you control with (?:a \+1\/\+1 )?counters? on|whenever you put one or more (?:\+1\/\+1 )?counters? on a creature|with a counter on it dies|if it had one or more counters on it|if one or more \+1\/\+1 counters would be put/i);
    const counterFocus=any(bonus,says(/move a counter|two additional \+1\/\+1 counters/i));
    connect('+1/+1 counters',counter,bonus,(s,p)=>{
      if (/gain double strike/i.test(p.text)) return 'Put counters on an attacker with '+s.short+'. '+p.short+' can give it double strike.';
      if (/combat damage to a player, you may draw a card and proliferate/i.test(p.text))
        return 'Connect with a creature carrying counters from '+s.short+' to draw and proliferate with '+p.short+'.';
      if (/can.t be blocked/i.test(p.text)) return 'Adding a counter with '+s.short+' lets '+p.short+' help an attacker slip past blockers.';
      return 'Use '+s.short+' to add counters and enable '+p.short+'’s counter ability.';
    },{focus:counterFocus,risk:'creatures'});
    connect('+1/+1 counters',counter,says(/\bproliferate\b/i),
      (s,p)=>'Start with a +1/+1 counter from '+s.short+'. When '+p.short+' proliferates, choose that permanent to add another.',
      {focus:counterFocus,risk:'creatures'});
    connect('−1/−1 counters',says(/put [^.\n]*-1\/-1 counters? on|\bblight \d+/i),says(/whenever [^.\n]*-1\/-1 counters? (?:is|are) put/i),
      (s,p)=>'Placing −1/−1 counters with '+s.short+' can trigger '+p.short+'.',{risk:'creatures'});
    const copy=says(/whenever you cast your second spell each turn, copy that spell if it targets a permanent or player/i);
    const targeted=c=>spell(c) && /\btarget (?:creature|artifact|enchantment|permanent|opponent|player|planeswalker|land)\b(?! card)|\bany target\b/i.test(c.text);
    connect('Spellslinger',targeted,copy,
      (s,p)=>'Cast '+s.short+' as your second spell of the turn. If it targets a permanent or player, '+p.short+' can copy it.',
      {focus:copy,risk:'spells'});
    connect('Spellslinger',spell,says(instantCast),payoffText(instantCast),{risk:'spells'});
    connect('Spellslinger',noncreature,says(noncreatureCast),payoffText(noncreatureCast),{risk:'spells'});
    connect('Spellslinger',c=>noncreature(c)&&c.mv>=3,says(/whenever you cast a noncreature spell with mana value 3 or greater,/i),
      (s,p)=>s.short+' has mana value '+s.mv+' and can trigger '+p.short+' when cast.',{risk:'spells'});
    connect('Spell copies',any(copy,says(/\bcopy (?:target (?:spell\b|(?:instant|sorcery)\b[^.\n]*spell)|the next (?:instant|sorcery))|(?:instant or sorcery|noncreature) spell[^.\n]*copy that spell/i)),
      says(/whenever you cast or copy an instant or sorcery spell,/i),
      (s,p)=>'Copy an instant or sorcery with '+s.short+' to trigger '+p.short+' on the copy too.',{risk:'spells'});
    connect('Combat tricks',c=>spell(c)&&/target creature (?:you control )?gets \+/i.test(c.text),
      says(/targets only [^.\n]*copy that spell for each other creature you control/i),
      (s,p)=>'Target only '+p.short+' with '+s.short+' to copy the boost for your other legal targets.',
      {focus:()=>true,risk:'creatures'});

    connect('Sagas',saga,says(/remove a lore counter from [^.\n]*sagas you control|whenever the final chapter ability of a saga you control resolves/i),
      sagaPlay,{focus:()=>true,risk:'enchantments',review:'Sagas'});
    if (leaders.some(model.rewindsSagas)) sagaBackups(connect);
    connect('Enchantments',type('Enchantment'),says(/whenever you cast an? (?:artifact or )?enchantment spell|whenever (?:another |an )enchantment (?:you control enters|enters the battlefield under your control)|each enchantment card in your hand has miracle/i),
      (s,p)=>/miracle/i.test(p.text)?p.short+' gives '+s.short+' a miracle cost when it’s in your hand.':
        'Playing '+s.short+' can trigger '+p.short+'’s enchantment ability.',
      {risk:'enchantments',review:'enchantments'});
    connect('Voltron',equipment,says(/equipped attacking creature|number of equipped creatures you control|whenever [^.\n]*becomes attached|attach [^.\n]*equipment (?:you control )?to (?:it|this creature)|whenever [^.\n]*equipped creature you control attacks/i),
      (s,p)=>'Equip an attacker with '+s.short+' to support '+p.short+'’s Equipment ability.',
      {focus:()=>true,risk:'artifacts',review:'Equipment cards'});
    connect('Artifacts',type('Artifact'),says(/whenever (?:another |an )artifact (?:you control enters|enters the battlefield under your control)|whenever you cast an artifact spell|artifacts you control have|other artifacts you control (?:have|get)/i),
      (s,p)=>s.short+' is an artifact that can benefit from '+p.short+'’s ability.',{risk:'artifacts',review:'artifacts'});
    connect('Artifact creatures',c=>creature(c)&&type('Artifact')(c),says(/artifact creatures you control get|artifact creature card or Vehicle card from among/i),
      (s,p)=>/mill/i.test(p.text)?'If '+p.short+' mills '+s.short+', its artifact creature type lets you put it into your hand.':
        p.short+' boosts '+s.short+' because it’s an artifact creature.',
      {focus:()=>true,risk:'artifacts',review:'artifact creatures'});
    connect('Charge counters',says(/put [^.\n]*charge counters? on [^.\n]*target artifact/i),c=>type('Artifact')(c)&&/charge counters?/i.test(c.text),
      (s,p)=>'Put charge counters on '+p.short+' with '+s.short+' to advance its ability.',{focus:()=>true,risk:'artifacts'});
    connect('Historic permanents',c=>!c.card.land&&c.mv>=3&&/\b(?:Artifact|Legendary|Saga)\b/.test(c.type)&&!spell(c),
      says(/another historic permanent you control with mana value 3 or greater enters/i),
      (s,p)=>s.short+' is historic and meets '+p.short+'’s mana value requirement.',{focus:()=>true});
    connect('Toughness matters',c=>creature(c)&&c.power!=null&&c.toughness>c.power,
      says(/assigns combat damage equal to its toughness/i),
      (s,p)=>p.short+' lets '+s.short+' assign '+s.toughness+' combat damage at its printed toughness instead of '+s.power+'.',
      {focus:()=>true,risk:'creatures',review:'creatures with more toughness than power'});

    connect('Aristocrats',sacrifice,dies,
      (s,p)=>'Sacrifice a creature to '+s.short+'. Its death triggers '+p.short+'.',
      {risk:'creatures'});
    connect('Aristocrats',tokens,sacrifice,
      (s,p)=>'Sacrifice a creature token from '+s.short+' to pay for '+p.short+'’s ability.',{risk:'creatures'});
    connect('Life gain',life,says(/whenever you gain life,/i),
      (s,p)=>'Gaining life with '+s.short+' triggers '+p.short+'.',{review:'sources of life gain'});
    connect('Group draw',says(/each player [^.\n]*draws? |target opponent draws a card/i),
      says(/whenever (?:a player|an opponent) draws a card,/i),
      (s,p)=>'Making opponents draw with '+s.short+' triggers '+p.short+' for each card they draw.',{focus:()=>true,risk:'draw'});
    connect('Group hug',c=>!c.card.land && c.mv!=null && c.mv<=2,
      says(/whenever you cast a spell, target opponent draws a card/i),
      (s,p)=>s.short+' is cheap enough to help trigger '+p.short+' twice in a turn with another spell.',{focus:()=>true,risk:'draw'});
    connect('Punisher',says(/(?:each opponent.s upkeep|whenever (?:a player|an opponent) (?:draws a card|casts a spell|taps a land))[^\n]*(?:loses? [^.\n]*life|damage to)/i),
      says(/whenever an opponent loses life for the first time during each of their turns/i),
      (s,p)=>'If '+s.short+' causes the first life loss on an opponent’s turn, '+p.short+' triggers.',{focus:()=>true});
    const reanimate=says(/(?:put|return|cast|play) [^.\n]*(?:from|in) your graveyard|exile [^.\n]*from your graveyard [^.\n]*card types among/i);
    connect('Graveyard',selfMill,reanimate,
      (s,p)=>s.short+' can mill cards for '+p.short+' to use from your graveyard.',{risk:'graveyard'});
    connect('Graveyard',reanimate,says(/whenever one or more cards leave your graveyard/i),
      (s,p)=>'Moving a card out of your graveyard with '+s.short+' triggers '+p.short+'.',{focus:()=>true,risk:'graveyard'});
    connect('Landfall',says(/play (?:an|one|two) additional lands?|(?:put|return) [^.\n]*land cards? [^.\n]*onto the battlefield|search your library for [^.\n]*(?:land|plains|island|swamp|mountain|forest) card[^.\n]*onto the battlefield/i),
      says(/whenever a land (?:you control enters|enters (?:the battlefield )?under your control)/i),
      (s,p)=>'An extra land entering from '+s.short+' can trigger '+p.short+' again.');
    connect('Land sacrifice',says(/sacrifice (?:a land|this land)[: ,]/i),says(/whenever you sacrifice a land/i),
      (s,p)=>'Sacrificing a land to '+s.short+' triggers '+p.short+'.',{focus:()=>true});
    const preferConnive=c=>c.leader || /whenever [^,]+ attacks, [^,]+ connives\./i.test(c.text);
    const conniveFocus={focus:model.conniveCombat,prefer:preferConnive};
    connect('Discard',model.canConnive,c=>model.conniveTeam(c) && c.card.sub.includes(model.conniveTeam(c)),
      (s,p)=>{
        const tribe=model.conniveTeam(p);
        const when=model.conniveCombat(s)===tribe ? 'When your commander makes a '+tribe+' connive' :
          /whenever [^,]+ attacks, [^,]+ connives\./i.test(s.text) ? 'When '+s.short+' attacks and connives' :
          'When a creature you control connives with '+s.short;
        return `${when}, ${p.short} puts a +1/+1 counter on each ${tribe} you control, even if you discard a land.`;
      },conniveFocus);
    connect('Discard',model.canDiscard,model.discardChoice,
      (s,p)=>`When you discard with ${s.short}, you can choose ${p.short}’s life loss mode once per turn. Each opponent loses ${model.discardChoice(p)} life.`,conniveFocus);
    connect('Discard',model.canConnive,says(/whenever you draw your second card each turn, each opponent loses \d+ life/i),
      (s,p)=>`If the draw from conniving with ${s.short} is your second this turn, ${p.short} makes each opponent lose life.`,conniveFocus);
    connect('Discard',model.canDiscard,
      c=>!model.discardChoice(c) && /whenever you discard (?:one or more )?(?:land )?cards?/i.test(c.text),
      (s,p)=>'Discard '+(/discard one or more land/i.test(p.text)?'a land':'a card')+' with '+s.short+' to trigger '+p.short+'.',{focus:()=>true});
    connect('Activated abilities',c=>creature(c)&&/[:][ ]/.test(c.text),says(/whenever you activate an ability of a creature,/i),
      (s,p)=>'Activate an ability of '+s.short+' to trigger '+p.short+'.',{focus:()=>true,risk:'creatures'});
    connect('Top of library',says(/scry \d|put [^.\n]+ (?:on top of|on the top of) your library|look at the top [^.\n]*put them back in any order/i),
      says(/reveal the top card of your library\. You may cast (?:it|that card) without paying/i),
      (s,p)=>'Use '+s.short+' to set up the next card '+p.short+' reveals.',{focus:()=>true});
    connect('Polymorph',tokens,says(/exile another target planeswalker or creature you control\. Reveal cards [^.\n]*until you reveal a creature or planeswalker/i),
      (s,p)=>'Use '+p.short+' to exchange a creature token from '+s.short+' for the next creature or planeswalker in your library.',
      {focus:()=>true,risk:'planeswalkers'});
    connect('Planeswalkers',type('Planeswalker'),says(/planeswalkers you control (?:have|enter|get)/i),
      (s,p)=>s.short+' can benefit from '+p.short+'’s planeswalker ability.',{risk:'planeswalkers'});
    connect('Legendary creatures',c=>creature(c)&&/\bLegendary\b/.test(c.type),
      says(/other legendary creatures you control (?:have|get)|whenever you cast a legendary spell/i),
      (s,p)=>s.short+' is legendary and works with '+p.short+'’s ability.',{risk:'creatures'});

    // Only an explicit type reward can establish a creature-type theme.
    const kinds=new Map();
    for (const c of pool) {
      for (const m of c.text.matchAll(/(?:[Ww]henever another |[Yy]ou may put an? |[Oo]ther )([A-Z][a-z]+)(?: you control enters| creature card from among| creatures you control get)/g)) {
        if (/^(Artifact|Legendary|Token|Commander|Enchantment|Basic|Snow)$/.test(m[1])) continue;
        if (!kinds.has(m[1])) kinds.set(m[1],new Set());
        kinds.get(m[1]).add(c);
      }
    }
    for (const [kind,rewards] of kinds) {
      const member=c=>creature(c) && (c.card.sub.includes(kind)||/\bchangeling\b/i.test(c.text));
      const makesType=c=>tokens(c) && c.text.includes(kind+' ');
      for (const card of rewards) {
        const others=pool.filter(c=>identity(c)!==identity(card) && (member(c)||makesType(c)));
        if (!makesType(card) && distinct(others)<=1) thin.push({card,others,review:kind+' support cards'});
      }
      connect(kind+' creatures',member,c=>rewards.has(c),
        (s,p)=>s.short+' qualifies for '+p.short+'’s '+kind+' ability.',
        {focus:c=>rewards.has(c),risk:'creatures'});
    }
    return {families:[...families.values()],thin};
  }

  const pairKey=pair=>pair.cards.map(c=>c.raw.oracleId||c.name).sort().join('|');
  const withoutLeaders=c=>!c.leader;
  function example(link,filter=()=>true) {
    const sources=link.enablers.filter(filter), payoffs=link.payoffs.filter(filter);
    const source=sources.find(c=>payoffs.some(p=>identity(c)!==identity(p)));
    if (!source) return;
    const reward=payoffs.find(c=>identity(c)!==identity(source));
    return {cards:[source.card,reward.card],text:link.why(source,reward)};
  }

  function classify(family,featured,engine) {
    const enablers=unique(family.links.flatMap(r=>r.enablers));
    const payoffs=unique(family.links.flatMap(r=>r.payoffs));
    const rows=unique([...enablers,...payoffs]);
    const leaders=rows.filter(c=>c.leader);
    const size=distinct(rows);
    const focus=family.links.find(r=>r.focused);
    const finishes=family.name===engine?.theme;
    const focused=!!focus;
    const leadReward=payoffs.some(c=>c.leader);
    // A commander's explicit engine needs a real partner. Incidental themes
    // need both repeated support and multiple distinct cards on each side.
    // A commander supplying a specific action (copying or blinking) is
    // stronger evidence than simply being a spell that can be cast.
    const leadAction=enablers.some(c=>c.leader) && ['Entry triggers','Spell copies'].includes(family.name);
    if (!finishes && !focused && !leadReward && !leadAction && (size<6 || distinct(enablers)<2 ||
        (distinct(payoffs)<2 && !payoffs.some(c=>featured.has(c.card))))) return;
    if (family.name==='Spellslinger' && !focused && !leadReward && distinct(payoffs)<3) return;
    return {...family,finishes,focused,leadReward,size,leaders,rows,example:example(focus||family.links[0]),
      overlap:rows.filter(c=>featured.has(c.card)).length,
      enablers:enablers.map(c=>c.card),payoffs:payoffs.map(c=>c.card)};
  }

  function sagaExamples(leader,pool,include) {
    const pair=(card,text)=>include({cards:[leader.card,card.card],text});
    const army=pool.find(c=>c.chapters?.army);
    if (army) {
      const {tokens,through}=army.chapters.army;
      pair(army,`Chapters I–${through} each make ${tokens}. Remove a lore counter with ${leader.short} before chapter ${army.chapters.last} to keep making attackers.`);
    }
    const guard=pool.find(model.flyingGuard);
    if (guard) {
      const copier=pool.find(enchantedCopy);
      const payoff=copier ? ` When the enchanted ${leader.short} deals combat damage to a player, ${copier.short} can copy a nonlegendary Saga once that turn.` : '';
      pair(guard,`Keep ${guard.short} on ${leader.short} for flying and hexproof to get past blockers and dodge targeted removal.`+payoff);
    }
    const trick=pool.find(model.counterProtection);
    if (trick) pair(trick,`Hold ${trick.short} for removal targeting ${leader.short}. Hexproof can stop the spell, and the +1/+1 counter makes the next hit bigger.`);
    const draw=pool.find(says(/whenever you put one or more \+1\/\+1 counters on a creature you control, you may draw that many cards\. Do this only once each turn/i));
    if (draw) pair(draw,`When ${leader.short} removes lore counters from several Sagas in one attack, the +1/+1 counters arrive together. ${draw.short} can draw that many cards once each turn.`);
  }

  function dependency(themes,engine) {
    const [theme,...others]=themes;
    const leaders=theme.leaders.map(c=>c.card);
    const rows=new Set(), seen=new Set(), surviving=[], repeaters=new Set();
    for (const link of theme.links) {
      const pair=example(link,withoutLeaders);
      if (!pair) continue;
      const sources=link.enablers.filter(withoutLeaders);
      const rewards=link.payoffs.filter(withoutLeaders);
      for (const s of sources) if (rewards.some(p=>identity(p)!==identity(s))) rows.add(s.card);
      for (const p of rewards) if (sources.some(s=>identity(p)!==identity(s))) {
        rows.add(p.card);
        if (theme.name==='Sagas') repeaters.add(p.short);
      }
      const key=pairKey(pair);
      if (!seen.has(key)) surviving.push(pair);
      seen.add(key);
    }

    // Evidence from a secondary theme can explain an alternative play,
    // but must never establish that the primary finish survives.
    const check=theme.finishes ? engine : null;
    const alternatives=check ? (check.backup ? [check.backup] : []) : surviving;
    const alternate=alternatives[0];
    const partial=check?.missing.length ? surviving : [];
    const level=!leaders.length?'Low':alternate?'Moderate':'High';
    const list=new Intl.ListFormat('en');
    const names=list.format(theme.leaders.map(c=>c.short));
    const rewinder=theme.name==='Sagas' && theme.leaders.find(model.rewindsSagas);
    let text;
    if (check?.missing.length) {
      text=`Without ${names}, this finish is missing ${list.format(check.missing)}.`;
    } else if (rewinder && repeaters.size) {
      text=`${list.format(repeaters)} can repeat Saga chapters without ${rewinder.short}. The commander damage plan still needs ${rewinder.short}.`;
    } else if (alternate) {
      const pieces=list.format(alternate.cards.map(c=>c.name.split(',')[0]));
      text=theme.name==='Discard' && alternate.text
        ? alternate.text : `${pieces} can work together without ${names || 'your commander'}.`;
    } else {
      text=`Every identified interaction for ${theme.name} uses ${theme.leaders.map(c=>c.short).join(' or ')}.`;
    }
    let secondary;
    if (!alternate) {
      for (const other of others) {
        const pair=other.links.map(r=>example(r,withoutLeaders)).find(p=>p && !seen.has(pairKey(p)));
        if (pair) {
          secondary={name:other.name,pair};
          break;
        }
      }
    }
    return {level,text,alternate,alternatives,partial,secondary,rows:[...rows],leaders};
  }

  function vulnerabilities(themes,depend,pool) {
    const issues=[];
    const teamProtection=pool.filter(says(/(?:creatures|permanents) you control (?:gain|have) [^.\n]*indestructible|(?:creatures|permanents) you control phase out|everything phases out/i));
    const risks={
      creatures:['Board wipes','Losing several creatures at once can break up your attack.',teamProtection],
      graveyard:['Graveyard exile','Exile can remove the cards you need before you can reuse them.'],
      artifacts:['Artifact removal','Losing several artifacts at once can shut down these interactions.'],
      enchantments:['Enchantment removal','Removing your enchantments can interrupt the setup and its rewards.'],
      planeswalkers:['Attacks on planeswalkers','Keep blockers available while you build loyalty.'],
      spells:['Spell limits','Effects that limit you to one spell per turn slow down repeated cast triggers.'],
      draw:['Extra cards for opponents','Giving away cards can help opponents find answers. Set up your payoff before giving them extra draws.']
    };
    if (depend.level==='High') issues.push({title:'Commander removal',
      text:depend.leaders.length>1 ? 'Losing both commanders interrupts the primary strategy.' :
        'Removing '+depend.leaders[0].name.split(',')[0]+' interrupts the primary strategy.',
      rows:depend.leaders,answers:pool.filter(c=>c.card.roles.includes('Protection')).map(c=>c.card)});
    const seen=new Set();
    for (const theme of themes) {
      const key=theme.risk;
      if (!risks[key] || seen.has(key) || issues.length>=3) continue;
      const [title,text,answers=[]]=risks[key];
      const rows=theme.rows.map(c=>c.card);
      seen.add(key);
      const advice=answers.length?' '+answers[0].short+' can protect the team from destruction.':'';
      issues.push({title,text:text+advice,rows,answers:answers.map(c=>c.card)});
    }
    return issues;
  }

  // Flag only a specific, poorly supplied reward. Missing a theme tag is
  // never grounds to flag a generic spell, a utility card or a combo piece.
  function reviewCards(a,wins,themes,thin,pattern) {
    if (a.unknown.length) return [];
    const used=new Set([
      ...themes.flatMap(t=>t.rows.map(c=>c.card)),
      ...(pattern?.cards||[]), ...(wins.primary?.pieces||[]).map(([c])=>c),
      ...wins.more.map(p=>p.card), ...wins.combos.flatMap(v=>[...v.pieces,v.note?.card])
    ].filter(Boolean).map(c=>c.raw.oracleId||c.name));
    const items=[];
    for (const {card:c,others,review} of thin) {
      if (used.has(identity(c)) || c.leader || !grounded(c) || c.card.roles.some(r=>r!=='Tokens') ||
          c.card.raw.faces_json?.some(f=>/\bLand\b/.test(f.type_line))) continue;
      used.add(identity(c));
      items.push({card:c.card,rows:others.map(o=>o.card),text:review+' identified elsewhere in the deck · '+model.sum(others.map(o=>o.card))});
    }
    return items;
  }

  function payoffSupport(theme) {
    return theme.payoffs.map(card=>{
      const links=theme.links.filter(link=>link.payoffs.some(p=>p.card===card));
      const rows=unique(links.flatMap(link=>link.enablers)
        .filter(c=>identity(c)!==(card.raw.oracleId||card.name)).map(c=>c.card));
      return {card,rows,count:model.sum(rows)};
    }).sort((x,y)=>x.count-y.count || x.card.name.localeCompare(y.card.name));
  }

  model.deckStrategy=function(a,wins,pattern) {
    const featured=new Set((wins.primary?.pieces||[]).map(([card])=>card));
    const exampleCards=new Set(pattern?.cards||[]);
    const pool=a.known.map(card=>{
      const face=model.playFace(card);
      const reactive=model.protectionSpell(face) || (spell(face) &&
        (card.roles.includes('Board wipes') || /\b(?:destroy|exile) all (?:creatures|nonland permanents)/i.test(face.text)));
      const makesTokens=model.makesCreatureTokens(face);
      return {...face,leader:a.leaders.includes(card),reactive,makesTokens,
        recurringMaker:makesTokens && model.recurringMaker(face)};
    })
      .sort((x,y)=>Number(y.leader)-Number(x.leader) ||
        Number(x.reactive)-Number(y.reactive) ||
        Number(exampleCards.has(y.card))-Number(exampleCards.has(x.card)) ||
        Number(featured.has(y.card))-Number(featured.has(x.card)) ||
        (x.mv??Infinity)-(y.mv??Infinity) || x.name.localeCompare(y.name));
    const leaders=pool.filter(c=>c.leader);
    const {families,thin}=connections(pool,leaders);
    const engine=wins.primary?.engine;
    const ranked=families.map(f=>classify(f,featured,engine)).filter(Boolean).sort((x,y)=>
      Number(y.finishes)-Number(x.finishes) ||
      Number(y.focused)-Number(x.focused) || Number(y.leadReward)-Number(x.leadReward) ||
      Number(!!y.leaders.length)-Number(!!x.leaders.length) ||
      y.overlap-x.overlap || y.size-x.size || x.name.localeCompare(y.name));
    const themes=ranked.slice(0,3);
    // Rank the small set of examples, not the Cartesian product of every
    // source and payoff. Keep each concrete interaction in one place.
    const candidates=[];
    const reactive=new Set(pool.filter(c=>c.reactive).map(c=>c.card));
    const seen=new Set();
    function include(pair,primary=false) {
      if (!pair) return;
      const key=pairKey(pair);
      if (seen.has(key)) return;
      seen.add(key);
      candidates.push({pair,primary,reactive:pair.cards.some(c=>reactive.has(c)),
        leader:pair.cards.some(c=>a.leaders.includes(c)),
        play:pair.cards.filter(c=>exampleCards.has(c)).length,
        finish:pair.cards.filter(c=>featured.has(c)).length});
    }
    const rewinder=themes[0]?.name==='Sagas' && leaders.find(model.rewindsSagas);
    if (rewinder) {
      for (const link of themes[0].links) include(example(link),true);
      sagaExamples(rewinder,pool,include);
    }
    for (const t of themes) {
      include(t.example,t===themes[0]);
      for (const link of t.links) {
        include(example(link),t===themes[0]);
        include(example(link,withoutLeaders),t===themes[0]);
      }
    }
    if (!rewinder) candidates.sort((a,b)=>Number(a.reactive)-Number(b.reactive) ||
      Number(b.primary)-Number(a.primary) || b.play-a.play || b.finish-a.finish || Number(b.leader)-Number(a.leader));
    const pairs=candidates.map(c=>c.pair);
    const depend=themes.length && leaders.length ? dependency(themes,engine) : null;
    const risks=vulnerabilities(themes,depend||{},pool);
    const review=themes.length?reviewCards(a,wins,ranked,thin,pattern):[];
    const support=themes.length?payoffSupport(themes[0]):[];
    return {themes,pairs,depend,risks,review,support};
  };
})(window.DeckAnalysisModel);
