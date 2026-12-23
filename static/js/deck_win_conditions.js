/* Infer finishes from identified cards and complete Commander Spellbook matches.
   This is a read-only view of a single analysis snapshot. */
(function (model) {
  'use strict';

  const creature = c => /\bCreature\b/i.test(c.type);
  const spell = c => /\b(?:Instant|Sorcery)\b/i.test(c.type);
  const says = re => c => re.test(c.text);
  const maker = model.makesCreatureTokens;
  const deathDrain = says(/whenever (?:another |a )creature (?:you control )?dies, (?:each opponent loses \d+ life|[^.\n]*deals \d+ damage to each opponent)/i);
  const counters = says(/\b(?:put|with|additional|distribute|move) [^.\n]*\+1\/\+1 counters?\b/i);
  const copies = says(/whenever you cast or copy an instant or sorcery spell,/i);
  const castDamage = /whenever you cast (an instant or sorcery|a noncreature) spell, [^.,\n]*deals (\d+) damage to each opponent/i;
  const enterDamage = /whenever (?:another |a )creature (?:you control enters|enters (?:the battlefield )?under your control), [^.,\n]*deals (\d+) damage to each opponent/i;
  const doubleAttack = says(/creatures you control with counters on them gain double strike/i);
  const once = /only once|only the first|first time|only twice|only [a-z]+ times|one or more times|only during/i;
  const unique = rows => [...new Set(rows.filter(Boolean))];

  // Match explicit Spellbook results. "Infinite damage to creatures" can't
  // substitute for damage to a player, and making mana isn't a win by itself.
  const resources = [
    ['Infinite colored mana','Unlimited colored mana','Spend the mana on a repeatable ability or a spell with X in its cost.'],
    ['Infinite colorless mana','Unlimited colorless mana','Spend the mana on generic or colorless costs. Colored costs still need the right sources.'],
    ['Infinite creature ETB','Repeated creature entries','Each new entry can trigger abilities on the battlefield.'],
    ['Infinite death triggers','Repeated deaths','Look for abilities that cost opponents life when a creature dies.'],
    ['Infinite creature LTB','Creatures leaving play','Each departure can trigger abilities that care about creatures leaving the battlefield.'],
    ['Infinite lifegain','Repeated life gain','Life gain can trigger other abilities each time you gain life.'],
    ['Infinite card draw','Repeated card draw','Use the draws to find a finish before your library runs out.'],
    ['Infinite self-mill','Mill your own library','Look for an effect that rewards an empty library or uses cards in your graveyard.']
  ];
  function comboResults(a, catalog, pool) {
    const cards = new Map(a.known.map(c=>[c.raw.oracleId,c]));
    return (catalog?.included || []).map((v,i)=>{
      const has = result => v.results.includes(result);
      const pieces = v.pieces.map(p=>cards.get(p.oracleId)).filter(Boolean);
      const triggers = model.comboPayoffs(a,v);
      const payoff = triggers.find(({line})=>!once.test(line) &&
        /whenever [^,\n]+, (?:[^,.;\n]+ deals \d+ damage to each opponent|each opponent loses \d+ life)\./i.test(line));
      const wins = v.results.find(r=>/^(?:Win the game|Each opponent loses the game)(?: at the beginning of .+)?$/i.test(r));
      let title, caption, text, conditional = false;
      let note = payoff && {card:payoff.card, title:payoff.card.name, text:payoff.line};
      if (wins) {
        title = wins;
        caption = 'Win condition';
        text = 'Complete the sequence with the listed requirements in place.';
      } else if (has('Infinite damage') || has('Infinite lifeloss')) {
        const damage = has('Infinite damage');
        title = damage ? 'Direct damage' : 'Life loss';
        caption = damage ? 'Repeatable damage' : 'Repeatable life loss';
        text = damage ? 'Repeat the sequence to deal damage to opponents.' : 'Each loop takes more life from opponents.';
        // A counter replaced by two leaves one to spend on an opponent.
        const ping = pieces.find(c=>/remove a \+1\/\+1 counter from [^.\n]+: [^.\n]+ deals 1 damage to any target/i.test(c.raw.text));
        if (damage && ping && has('Infinite +1/+1 counters on a creature') && /targeting itself, but instead putting two \+1\/\+1 counters/i.test(v.steps)) {
          text = `Have ${ping.name} spend a counter to hit itself. The loop puts two counters back, leaving one to spend on damage to an opponent. Repeat.`;
        }
      } else if (has('Infinite combat phases') || has('Infinite combat damage')) {
        title = has('Infinite combat phases') ? 'Extra combat phases' : 'Combat damage';
        caption = 'Combat combo';
        text = has('Infinite combat phases') ? 'Keep attacking through the extra combats. You still need attackers that can get through.' : 'Repeat the attack while you can connect with a player.';
        if (has('Infinite creature ETB') && /token copy .* with haste/i.test(v.steps) && /exert it as it attacks/i.test(v.steps)) {
          text = 'Each combat makes a hasty copy. Attack and exert that copy to get another combat and another copy.';
        }
      } else {
        title = has('Infinite magecraft triggers') ? 'Magecraft triggers' : v.results[0] || 'Combo setup';
        conditional = !payoff;
        caption = payoff ? (/loses \d+ life/i.test(payoff.line)?'Life loss payoff':'Damage payoff') : 'Needs a finish';
        text = v.results.slice(1,4).join(' · ');
        if (has('Infinite magecraft triggers')) {
          text = 'Spell copies trigger magecraft. Abilities that require you to cast a spell only count actual casts.';
          const castOnly = pool.find(c=>castDamage.test(c.text) && !copies(c));
          if (!note && castOnly) {
            const names = unique(triggers.filter(h=>h.event==='Infinite magecraft triggers').map(h=>h.card.name.split(',')[0])).slice(0,2);
            note = {card:castOnly.card,title:castOnly.short+' needs a cast',
              text:(names.length ? names.join(' and ')+(names.length===1?' triggers':' trigger')+' on copies. ' : '')+
                'Copies alone won’t trigger '+castOnly.short+'’s damage.'};
          }
        } else if (has('Infinite creature tokens') || has('Infinite creature tokens with haste')) {
          title = 'Creature tokens';
          text = has('Infinite creature tokens with haste') ? 'Attack with the hasty tokens when you can enter combat.' : 'The tokens can attack on a later turn or trigger abilities as they enter.';
        } else if (has('Infinite turns')) {
          title = 'Extra turns';
          text = 'Use the extra turns to attack or assemble another finish.';
        } else {
          const resource = resources.find(([result])=>has(result));
          if (resource) [,title,text] = resource;
        }
        const trigger = triggers[0];
        if (!note && trigger) note = {card:trigger.card,title:trigger.card.name,text:trigger.line};
      }
      const setup = [...v.pieces.flatMap(p=>(p.states||[]).map(s=>p.name+' '+s)), ...(v.prerequisites||[])];
      if (v.mana) setup.push('Mana needed · '+v.mana);
      return {i,pieces,title,caption,conditional,text,note,setup};
    }).sort((x,y)=>Number(x.conditional)-Number(y.conditional));
  }

  // The play-pattern model already recognizes a number of commander-specific
  // finishes. Let players inspect the rest of the deck behind those examples.
  function patternGroups(a, pattern, pool) {
    const groups = model.commanderLinks(a).filter(g=>pattern.cards.includes(g.card))
      .map(({title,rows})=>({label:title,rows}));
    const commander = pool.find(c=>a.leaders.includes(c.card) && pattern.cards.includes(c.card));
    if (!commander) return groups;
    const group = (label,test) => {
      const rows = pool.filter(c=>c!==commander && test(c)).map(c=>c.card);
      if (rows.length) groups.push({label,rows});
    };
    const {text} = commander;
    if (model.rewindsSagas(commander)) {
      group('chapter I removal',c=>c.chapters?.removal);
      group('protection cards',c=>c.card.roles.includes('Protection'));
      return groups;
    }
    if (/assigns combat damage equal to its toughness/i.test(text))
      group('creatures with higher toughness than power',c=>creature(c) && c.power!=null && c.toughness>c.power);
    if (/artifact creatures you control get|artifact creature card or Vehicle/i.test(text))
      group('artifact creatures',c=>creature(c) && /\bArtifact\b/.test(c.type));
    if (/whenever an opponent draws a card/i.test(text))
      group('group draw effects',says(/(?:each player|each opponent) [^.\n]*draws? /i));
    if (/whenever you activate an ability of a creature/i.test(text))
      group('creatures with activated abilities',c=>creature(c) && /: /.test(c.text));
    if (/whenever you cast a noncreature spell with mana value 3 or greater/i.test(text))
      group('noncreature spells costing 3+',c=>!creature(c) && !c.card.land && c.mv>=3);
    if (/whenever you discard one or more land cards/i.test(text))
      group('cards that let you discard',model.canDiscard);
    if (/token|populate|for each other creature you control/i.test(text))
      group('creature token makers',maker);
    if (/\+1\/\+1 counter|with a counter on it|proliferate/i.test(text))
      group('cards using +1/+1 counters',counters);
    if (/-1\/-1 counter/i.test(text)) group('cards using -1/-1 counters',says(/-1\/-1 counter/i));
    if (/charge counter/i.test(text)) group('cards using charge counters',says(/charge counter/i));
    if (/graveyard/i.test(text)) group('cards with graveyard abilities',says(/\bgraveyards?\b/i));
    if (/each enchantment card in your hand has miracle/i.test(text))
      group('enchantment spells',c=>/\bEnchantment\b/.test(c.type) && !c.card.land);
    const tribe = text.match(/(?:[Yy]ou may put a ([A-Z][a-z]+) creature card|[Ww]henever another ([A-Z][a-z]+) you control enters)/);
    if (tribe) {
      const type = tribe[1]||tribe[2];
      group(type+' creatures',c=>creature(c) && c.card.sub.includes(type));
    }
    return groups;
  }

  model.winConditions = function(a, catalog, pattern=model.playPattern(a), requirements={}) {
    // Commander and partner first. Ties never depend on row order, provider,
    // popularity, deck name or the player's saved strategy.
    const pool = a.known.map(model.playFace).sort((x,y)=>
      Number(a.leaders.includes(y.card))-Number(a.leaders.includes(x.card)) || x.name.localeCompare(y.name));
    const leaders = pool.filter(c=>a.leaders.includes(c.card));
    const find = re => pool.find(says(re));
    const all = re => pool.filter(says(re));
    const bodies = pool.filter(maker);
    const recurring = new Set(bodies.filter(model.recurringMaker));
    bodies.sort((x,y)=>
      Number(a.leaders.includes(y.card))-Number(a.leaders.includes(x.card)) ||
      Number(recurring.has(y))-Number(recurring.has(x)));
    const creatures = pool.filter(creature);
    const counterCards = pool.filter(counters);
    const grow = all(/\bproliferate\b/i);
    const spells = pool.filter(spell);
    const combos = comboResults(a,catalog,pool);
    const paths = [];
    // Require a payoff and evidence for it. Prefer commander interactions
    // over secondary lines, then keep a consistent order within each tier.
    function add(title, summary, pieces, groups=[], priority='other') {
      const distinct = new Map();
      for (const [face,tag] of pieces) {
        if (face && !distinct.has(face.card)) distinct.set(face.card,tag);
      }
      if (!distinct.size) return;
      const support = groups.map(([label,faces])=>({label,rows:unique(faces.map(f=>f.card))})).filter(g=>g.rows.length);
      const path={title,summary,pieces:[...distinct].slice(0,3),groups:support,priority};
      paths.push(path);
      return path;
    }
    const lead = c => leaders.includes(c) ? 'commander' : 'supported';
    for(const leader of leaders){
      const rule=leader.text;
      // A mill trigger is a source of playable cards. Evidence for a
      // combat plan comes from payoffs for those cards leaving the graveyard.
      if(/whenever a frog you control attacks, mill three cards/i.test(rule) &&
          /whenever a permanent card is put into your graveyard from your library, exile it with a croak counter/i.test(rule) &&
          /you may play lands and cast spells/i.test(rule)){
        const rewards=all(/whenever one or more creature cards leave your graveyard, create a .+ creature token/i);
        const growth=find(/whenever one or more cards leave your graveyard, put a \+1\/\+1 counter on/i);
        if(rewards.length && (growth || rewards.length>=2)){
          const examples=rewards.slice(0,2).map(f=>f.name).join(' or ');
          add('Turn self-mill into attackers',
            'Attack with a Frog to mill three. '+leader.short+' exiles the milled permanents with croak counters. With '+examples+' in play, creature cards leaving your graveyard make tokens for later attacks. Keep '+leader.short+' in play to cast the exiled spells and make land drops from exile.',
            [[leader,'Mills and exiles permanents'],...rewards.map(f=>[f,'Creates attackers']),[growth,'Grows as cards leave']],[['token payoffs',rewards]],'commander');
        }
      }
      const type=rule.match(/search your library for an? (\w+) card, reveal it, put it into your hand/i)?.[1];
      if(type && rule.toLowerCase().includes((type+' you control get +1/+1 for each other '+type+' you control').toLowerCase()) &&
          /can't be blocked by monocolored creatures/i.test(rule)){
        const switcher=creatures.find(f=>/^changeling\b/im.test(f.text) &&
          /\{X\}: Until end of turn, creatures you control have base power and toughness X\/X and gain all creature types/i.test(f.text));
        const shared=all(/creatures you control are every creature type|creatures you control are the chosen type in addition/i);
        if(switcher && bodies.length){
          add('Attack as one creature type',
            'Build a board of creatures and tokens. When '+leader.short+' enters, find '+switcher.name+' using changeling. Cast it and pay at least one mana for X before combat. With four creatures in play they each get +3/+3 on top of X/X and monocolored creatures cannot block them. Only attack with creatures ready to do so.',
            [[leader,'Boosts each '+type],[switcher,'Grants all creature types'],[shared[0],'Shares a creature type']],[['token makers',bodies],['shared types',shared]],'commander');
        }
      }
      if(/each land with an everything counter on it is every land type/i.test(rule)){
        const big=all(/\{T\}: Add \{C\} for each Locus|If you control an Urza's .*add \{C\}\{C\}/i);
        const army=find(/create a 0\/1 green Plant creature token for each land you control/i);
        const trample=find(/other creatures you control get \+2\/\+2 and gain vigilance and trample until end of turn/i);
        if(big.length && army && trample){
          add('Turn extra land mana into a wide attack',
            'Use '+leader.short+' to give lands the types your mana producers need. '+army.name+' makes a Plant for each land you control. Make more land drops to grow the Plants. On a later turn, '+trample.name+' gives them +2/+2 and trample for the attack.',
            [[leader,'Adds land types'],[army,'Makes Plants'],[trample,'Gives the team trample']],[['lands that scale with land types',big]],'commander');
        }
      }
      if(/or another Dinosaur you control enters, you may discover X, where X is that creature's toughness/i.test(rule) &&
          /do this only once each turn/i.test(rule)){
        const dinos=creatures.filter(f=>f!==leader && /\bDinosaur\b/i.test(f.type));
        const haste=dinos.find(says(/other Dinosaurs you control have haste/i));
        const draw=find(/whenever a creature you control with power \d+ or greater enters, draw a card/i);
        if(dinos.length>=6 && haste){
          add('Attack with a growing Dinosaur board',
            'Use '+leader.short+' to discover as it enters. On later turns, lead with a Dinosaur with high toughness to reach bigger spells. You can discover once each turn. '+haste.name+' lets other Dinosaurs attack immediately.'+(draw?' With '+draw.name+' in play, large creatures also refill your hand.':''),
            [[leader,'Discovers on entry'],[haste,'Gives other Dinosaurs haste'],[draw,'Draws from large creatures']],[['other Dinosaurs',dinos]],'commander');
        }
      }
    }
    for(const leader of leaders){
      const rule=leader.text.match(/(\w+) permanent spells you cast from your hand gain evoke \{(\d+)\}/i);
      if(!rule || !leader.text.toLowerCase().includes('whenever you sacrifice a nontoken '+rule[1].toLowerCase()+', create a token that') ||
        !/token gains haste until end of turn/i.test(leader.text))continue;
      const tribe=rule[1], price=rule[2];
      const choices=creatures.filter(f=>f!==leader &&
        (f.type.toLowerCase().split(' ').includes(tribe.toLowerCase()) || /^changeling\b/im.test(f.text)) &&
        !/as an additional cost to cast|cast this spell only/i.test(f.text));
      const etbs=choices.filter(says(/when(?:ever)? this creature enters(?: or attacks)?, (?!if you cast)/i));
      const drain=etbs.find(says(/whenever this creature enters or attacks, each opponent loses (\d+) life\. You gain (\d+) life and draw a card\./i));
      if(!drain || etbs.length<2)continue;
      const [,loss,gain]=drain.text.match(/whenever this creature enters or attacks, each opponent loses (\d+) life\. You gain (\d+) life and draw a card\./i);
      const draw=etbs.find(says(/when this creature enters, draw two cards\./i));
      const recur=etbs.find(says(/when this creature enters, you may return target (?:creature )?card from your graveyard to your hand\./i));
      let line='With '+leader.short+' in play, evoke '+drain.name+' from hand for {'+price+'} before combat. Its entry and the copy’s entry each drain '+loss+' life from every opponent. Attack with the hasty copy for a third trigger. In total each opponent loses '+(3*Number(loss))+' life, you gain '+(3*Number(gain))+' and draw three cards before combat damage.';
      if(recur)line+=' Evoke '+recur.name+' on another turn. Its copy can return the original to your hand.';
      add('Repeat entry effects and attack with hasty copies',line,
        [[leader,'Copies sacrificed '+tribe+'s'],[drain,'Drains on entry and attack'],recur?[recur,'Returns the original']: [draw,'Draws on both entries']],
        [[tribe+' creatures',choices],['entry effects',etbs]],'commander');
    }
    const first = c => c && leaders.includes(c);
    const tokenGroup = ['creature token makers',bodies];
    const counterGroup = ['cards using +1/+1 counters',counterCards];
    const spellGroup = ['instants and sorceries',spells];
    const guards = all(/creatures you control gain (?:hexproof|indestructible)/i);
    const boost = find(/attacking creatures you control get \+X\/\+X.*number of attacking creatures/i);
    const sneak = find(/power or toughness 1 or less can.t be blocked/i);
    const offspring = leaders.find(says(/creature spells you cast gain offspring \{/i));
    const small = creatures.filter(c=>c.power===1 && c!==offspring);
    if (offspring && creatures.length>1 && (boost || sneak)) {
      const cost = offspring.text.match(/gain offspring ((?:\{[^}]+\})+)/i)?.[1];
      const effect = [`${offspring.short} gives creature spells offspring${cost?' for '+cost:''}.`];
      if (sneak) effect.push(`${sneak.short} lets the 1/1 copies slip through.`);
      if (boost) effect.push(`After blockers are declared, ${boost.short} can give the team +1/+1 per attacker.`);
      add('Win with an army of 1/1s',effect.join(' '),
        [[offspring,'Makes 1/1 copies'],[sneak,'Prevents blocks'],[boost,'Boosts the whole attack']],
        [tokenGroup,['other 1-power creatures',small],['team protection',guards]],'commander');
    }

    const move = leaders.find(says(/move a counter from target creature you control[\s\S]*combat damage to a player[^\n]*proliferate/i));
    const counterSource = pool.find(c=>!model.protectionSpell(c) && /\b(?:put|distribute) [^.\n]*\+1\/\+1 counters? on|enters (?:the battlefield )?with [^.\n]*\+1\/\+1 counters?|\bsupport (?:X|\d+)/i.test(c.text));
    const double = pool.find(doubleAttack);
    const trample = find(/(?:each creature|creatures) you control with (?:a )?\+1\/\+1 counters? on (?:it|them) (?:has|have) (?:reach and )?trample/i);
    const unblock = find(/whenever you put one or more counters on a creature, .*that creature can.t be blocked/i);
    if ((double || trample || unblock) && counterSource && counterCards.length>=2) {
      const setup = move || counterSource;
      const effect = [move ? `${move.short} moves counters and can proliferate after a hit.` : 'Build up +1/+1 counters on your attackers.'];
      if (trample) effect.push(`${trample.short} gives creatures with +1/+1 counters trample.`);
      else if (unblock) effect.push(`${unblock.short} helps them slip past blockers the turn they receive counters.`);
      if (double) effect.push(`${double.short} gives creatures with counters double strike when you attack.`);
      add(double?'Break through with double strike':'Attack with +1/+1 counters',effect.join(' '),
        [[setup,move?'Moves and grows counters':'Adds counters'],[trample||unblock,trample?'Gives trample':'Prevents blocks'],[double,'Gives double strike']],
        [counterGroup,['cards that proliferate',grow]],move||[double,trample,unblock].some(first)?'commander':'supported');
    }

    const casters = all(/whenever you cast (?:an instant or sorcery|a noncreature) spell, create [^.\n]*creature token/i);
    const second = leaders.find(says(/second spell each turn, copy that spell if it targets a permanent or player/i));
    const mage = leaders.find(c=>copies(c) || casters.includes(c));
    if (casters.length && spells.length && (casters.length>=2 || second || mage)) {
      const monks = casters.find(says(/token with prowess/i));
      const hasty = casters.find(says(/token with flying and haste/i));
      const makers = unique([monks,hasty,...casters]);
      const tags = makers.map(c=>[c,c===monks?'Makes tokens with prowess':c===hasty?'Makes hasty flyers':'Makes tokens on cast']);
      const setup = second ? `${second.short} can copy your second spell each turn if it targets a permanent or player. ` : '';
      add('Turn spells into attackers',setup+`Cast instants and sorceries to build an army with ${makers.slice(0,2).map(c=>c.short).join(' and ')}. Copies alone don’t make these tokens.`,
        [second && [second,'Rewards a second spell'], ...tags].filter(Boolean),
        [spellGroup,['token makers on cast',casters]],second||mage?'commander':'supported');
    }

    const outlets = pool.filter(model.sacrificeOutlet);
    const drainers = pool.filter(deathDrain);
    if (drainers.length && outlets.length && bodies.length) {
      const [drain]=drainers, [outlet]=outlets;
      const source = bodies.find(c=>c!==drain && c!==outlet) || bodies[0];
      const describe = (maker,outlet,drain) =>
        `Make creatures with ${maker.short}. Sacrifice them to ${outlet.short} while ${drain.short} is in play to take life from each opponent.`;
      const path=add('Sacrifice creatures for life loss',describe(source,outlet,drain),
        [[drain,'Rewards deaths'],[outlet,'Sacrifice outlet'],[source,'Makes creatures']], [tokenGroup],
        [drain,outlet,source].some(first)?'commander':'supported');
      // Check the entire finish when evaluating a backup. Two cards can
      // still work together even when the third required effect is gone.
      const id=c=>c.card.raw.oracleId || c.card.key;
      const available=options=>options.find(c=>!leaders.some(l=>id(l)===id(c)));
      const roles=[
        ['a creature token source',available(bodies)],
        ['a sacrifice outlet',available(outlets)],
        ['a death trigger that costs each opponent life',available(drainers)]
      ];
      const missing=roles.filter(([,c])=>!c).map(([label])=>label);
      const remaining=roles.map(([,c])=>c);
      path.engine={theme:'Aristocrats',missing,backup:missing.length ? null :
        {cards:unique(remaining.map(c=>c.card)),text:describe(...remaining)}};
    }
    const life = all(/\byou gain (?:\w+ life|life equal to)|\blifelink\b/i);
    const loss = find(/whenever you gain life, (?:target opponent|each opponent) loses (?:that much|\d+) life/i);
    if (loss && life.length) {
      const rule = loss.text.split('\n').find(s=>/whenever you gain life,/i.test(s));
      add('Turn life gain into life loss',`${loss.short} rewards repeated life gain. ${rule}`,
        [[loss,'Life loss'],...[...life].slice(0,2).map(c=>[c,'Gains life'])],[['life gain sources',life]],lead(loss));
    }
    const poison = all(/\btoxic \d+|^infect\b|(?:target (?:player|opponent)|each opponent) gets? (?:a|\w+) poison counters?/im);
    if (poison.length>=4 || first(poison[0]) || (poison.length>=2 && grow.length>=2)) {
      add('Win with poison counters','Give opponents poison counters.'+(grow.length?` Use proliferate from ${grow[0].short} to add to counters already there.`:' Keep attacking poisoned opponents.'),
        [...poison.slice(0,2).map(c=>[c,'Poison counters']),[grow[0],'Proliferates']],[['poison sources',poison],['cards that proliferate',grow]],lead(poison[0]));
    }
    const mill = all(/\b(?:target (?:player|opponent)|each (?:player|opponent)) mills? (?:\w+|\d+) cards?/i);
    if (first(mill[0]) || mill.length>=5 && mill.some(says(/each opponent mills?|target opponent mills?/i))) {
      add('Empty opponents’ libraries','Keep milling an opponent until their library is empty. They lose the next time they try to draw from it.',
        mill.map(c=>[c,'Mills cards']),[['cards that can mill opponents',mill]],lead(mill[0]));
    }

    for (const c of pool) {
      const rule = c.text.split('\n').find(s=>/\byou win the game\b|\beach opponent loses the game\b/i.test(s) && !/if you win the game|rather than|instead of you winning/i.test(s));
      if (!rule) continue;
      const need = requirements?.[c.card.raw.oracleId];
      // Keep the Oracle text readable on the card. No setup means no
      // suggested finish, including when the adviser has no catalog.
      const strict = /your library has no cards in it|(?:you have|there are) no cards in your library|greater than or equal to the number of cards in your library|\d+ or more cards in your library|gates with different names/i.test(rule);
      const helpers = pool.filter(f=>f!==c && need?.sources?.includes(f.card.raw.oracleId));
      // A chance roll never becomes a plan on its own. A measured
      // counter clock belongs in the secondary list, even for a commander.
      if (need?.kind==='dice' || /if you rolled [1-6] exactly \w+ times/i.test(rule)) continue;
      if (['sameName','artifactTotal'].includes(need?.kind) ||
          /if you control \w+ or more artifacts(?: with the same name as one another)?, you win the game/i.test(rule)) {
        // A library route must name the entire loop and the type-changing
        // bridge. Never describe a search for a card already in hand.
        if (need?.chain) {
          const ids=[...need.chain.parts,...need.chain.setup];
          const full=ids.map(id=>pool.find(f=>f.card.raw.oracleId===id));
          if (full.every(Boolean)) {
            const parts=full.slice(0,need.chain.parts.length);
            const bridge=full[parts.length];
            const targets=bridge?bridge.name+' first so '+c.name+' is a Dragon in the library. Then find '+c.name:c.name;
            const text='Use '+parts.map(f=>f.name).join(' + ')+' to make Treasures. Spend five per search to find '+
              targets+'. If a search target is in hand, cast it instead. Keep '+c.name+' and at least '+need.needed+
              ' artifacts through your next upkeep and the trigger’s resolution.';
            add(c.name+' · Treasure loop',text,[[c,'Conditional win']],[['required setup',full]],'secondary');
          }
        } else if (need?.supported && need.byTen>0) {
          const copy=need.kind==='sameName';
          const label=copy?'Matching artifacts':'Artifacts at upkeep';
          const result=copy?'The copy enters before the check. Any group of '+need.needed+
            ' artifacts with one name qualifies.':'The artifacts must already be in play when upkeep begins.';
          const test=' With this card in the opening hand, '+(100*need.byTen).toFixed(1)+
            '% of trials met the condition by turn 10 using lands for mana and up to two spells per turn.';
          add(c.name+' · '+label,rule+' '+result+test,[[c,'Conditional win']],
            [['cards used in successful trials',helpers]],'secondary');
        }
        continue;
      }
      if (['growth','hand','attack'].includes(need?.kind) ||
          /(?:growth counters on it|exactly \w+ cards in your hand), you win the game|you win the game if there are \w+ or more counters on it/i.test(rule)) {
        if (need?.supported && need.byTen>0) {
          const when=need.kind==='attack'?'on attack':'at upkeep';
          const setup=' With this card in the opening hand, '+(100*need.byTen).toFixed(1)+
            '% of unopposed trials met the condition '+when+' by turn 10 using lands for mana and up to two spells per turn.';
          const split=need.kind==='attack'?' Hand only '+(need.handOnly*100).toFixed(1)+
            '%, counters only '+(need.countersOnly*100).toFixed(1)+'%, both '+(need.both*100).toFixed(1)+'%.':'';
          add(c.name+' · '+(need.kind==='attack'?'Attack condition':'Upkeep condition'),rule+setup+split,
            [[c,'Conditional win']],[['cards used in successful trials',helpers]],'secondary');
        }
        continue;
      }
      if (need?.kind==='charge' || /when this artifact has \w+ or more charge counters on it/i.test(rule)) {
        if (need?.supported && need.byTen>0 && helpers.length) {
          const text = rule+' With upkeep alone, casting on curve wins on turn '+need.alone+
            '. With this card in the opening hand, '+(100*need.byTen).toFixed(1)+
            '% of trials reached the goal by turn 10 using lands for mana and one spell per turn.';
          add(c.name+' · Charge counters',text,[[c,'Conditional win']], [['counter support',helpers]],'secondary');
        }
        continue;
      }
      if (need?.kind==='gates' && need.conditionalTypes) {
        const grant=pool.find(f=>need.typeSources?.includes(f.card.raw.oracleId));
        if(grant){
          const alt=add(c.name+' · Conditional Gates',
            `There are ${need.sources.length} distinct Gates in the list. Keep ${grant.name} in play and put everything counters on at least ${need.needed-need.sources.length} other differently named lands. You still need ${need.needed} Gate names when the ability resolves, after returning the source to hand.`,
            [[c,'Conditional win'],[grant,'Adds land types']],[['Gates in the list',helpers]],'secondary');
          alt.label='Conditional win';
        }
        continue;
      }
      if (need?.conditional?.length) {
        const route = need.conditional[0];
        const setup = pool.filter(f=>route.sources.includes(f.card.raw.oracleId));
        if (setup.length===route.sources.length) {
          const alt = add(c.name+' · After self-mill',rule+' '+route.setup,
            [[c,'Conditional win'],...setup.map(f=>[f,'Self-mill loop'])],[['loop pieces',setup]],'secondary');
          alt.label='Conditional win';
        }
        continue;
      }
      if ((need && !need.supported) || (strict && !helpers.length)) continue;
      const supported = helpers.length>0;
      const entry = add(c.name+' · '+(supported?'Alternate win':'Conditional win'),rule,
        [[c,'Win condition'],...helpers.map(f=>[f,'Setup'])],supported?[['setup cards',helpers]]:[],
        supported?lead(c):'conditional');
      if (!supported) entry.label='Conditional win';
    }
    const enter = pool.find(c=>enterDamage.test(c.text) && !once.test(c.text));
    if (enter && (bodies.length || creatures.length>1)) {
      const n = enter.text.match(enterDamage)[1];
      add('Damage on entry',`${enter.short} deals ${n} damage to each opponent when another creature enters under your control.`,
        [[enter,'Damages each opponent'],[bodies.find(c=>c!==enter),'Makes creatures']], [tokenGroup,['creatures',creatures]],lead(enter));
    }
    const burn = pool.find(c=>castDamage.test(c.text) && !once.test(c.text));
    if (burn && spells.length) {
      const [,kind,n] = burn.text.match(castDamage);
      add('Damage on cast',`${burn.short} deals ${n} damage to each opponent when you cast ${kind} spell. Copies alone don’t trigger it.`,
        [[burn,'Damages each opponent'],...spells.slice(0,2).map(c=>[c,'Triggers damage'])],[spellGroup],lead(burn));
    }
    const battery = find(/remove a \+1\/\+1 counter from [^.\n]+: [^.\n]+ deals 1 damage to any target/i);
    if (battery && counterCards.length) {
      add('Direct damage',`${battery.short} turns each +1/+1 counter on it into a point of damage to any target.`,
        [[battery,'Spends counters'],[move,'Moves counters'],[grow[0],'Proliferates']], [counterGroup],lead(battery));
    }
    // A boost limited to a subtype or to commanders need not affect any tokens.
    const army = bodies.find(c=>c.chapters?.army);
    if (army) {
      const {tokens,through}=army.chapters.army;
      add('Attack with Saga tokens',`Chapters I–${through} of ${army.name} each create ${tokens}. Build up attackers, then let chapter ${army.chapters.last} boost the team when you can push through damage.`,
        [[army,'Makes repeated waves of attackers']], [['team protection',guards]],lead(army));
    }
    const wide = boost || pool.find(c=>!c.chapters?.army && /(?:^|[.:,—] )(?:other |attacking )?creatures you control get \+(?:[1-9]\d*|X)\/\+(?:\d+|X)/im.test(c.text));
    if (bodies.length>=2 && wide && !offspring) {
      const source = bodies.find(c=>c!==wide);
      add('Overwhelm blockers with tokens',`Build an army with ${source.short}. Use ${wide.short} to increase the damage from a wide attack.`,
        [[wide,'Boosts attackers'],[source,'Makes creatures'],[bodies.find(c=>c!==wide && c!==source),'Makes creatures']],
        [tokenGroup,['team protection',guards]],lead(wide));
    }
    const evade = find(/target creature (?:you control )?(?:can.t be blocked this turn|gains [^.\n]*and it can.t be blocked this turn)/i);
    const equipment = pool.filter(c=>/\bEquipment\b/.test(c.type) && /equipped creature gets \+/i.test(c.text));
    for (const c of leaders.filter(creature)) {
      const scales = /gets \+X\/\+0, where X is the number of other creatures you control with base power 1/i.test(c.text);
      const equip = equipment.length>=3 && /equipped|equipment|attached to/i.test(c.text);
      if (!(scales && (small.length || bodies.length)) && !(move===c && evade && counterSource) && !equip) continue;
      const why = scales ? `Each other creature with base power 1 adds a point to ${c.short}’s power.` :
        equip ? `Increase ${c.short}’s power with Equipment such as ${equipment[0].short}.` :
        `${evade.short} can make ${c.short} unblockable. Move +1/+1 counters onto ${c.short} before attacking.`;
      add('Commander damage',why+` Deal 21 combat damage with ${c.short} to eliminate one player.`,
        [[c,'Commander'],[equip?equipment[0]:scales?small[0]:evade,equip?'Boosts power':scales?'Base power 1':'Prevents blocks']],
        equip?[['power-boosting Equipment',equipment]]:scales?[tokenGroup,['1-power creatures',small]]:[counterGroup],equip?'commander':'other');
    }
    if (unblock && trample && counterSource && counterCards.length>=2)
      add('Unblockable attackers',`${unblock.short} makes a creature unblockable for the turn when you put counters on it.`,
        [[unblock,'Prevents blocks'],[move,'Moves counters']],[counterGroup]);
    const growOnEntry = creatures.find(c=>/whenever another creature you control enters, double this creature.s power until end of turn/i.test(c.text));
    const growOnCopy = find(/whenever you cast or copy an instant or sorcery spell, [^.\n]*gets \+1\/\+1 until end of turn/i);
    if (growOnEntry && bodies.length)
      add('One large attacker',`${growOnEntry.short} doubles its power for the turn each time another creature enters under your control.`,
        [[growOnEntry,'Doubles its power'],[bodies[0],'Makes creatures']],[tokenGroup]);
    if (growOnCopy && spells.length && creature(growOnCopy))
      add('One large attacker',`${growOnCopy.short} grows with each instant or sorcery you cast or copy. It still needs to get through blockers.`,
        [[growOnCopy,'Grows with spells'],[second,'Copies a spell']],[spellGroup]);

    // Either half of a split spell can be cast. Don't use an inaccessible back face.
    const blasts = pool.filter(c=>/deals X damage to (?:any target|each opponent|target player)/i.test(
      ['split','aftermath'].includes(c.card.raw.layout) ? c.card.raw.text : c.text));
    const artist = find(/whenever you cast or copy an instant or sorcery spell, create a Treasure token/i);
    if (artist && blasts.length && spells.length)
      add('Treasures into damage',`${artist.short} makes Treasures from instant and sorcery casts and copies. Spend them on ${blasts[0].card.name} to increase X.`,
        [[artist,'Makes Treasures'],...blasts.map(c=>[c,'Scalable damage'])],[['X damage spells',blasts],spellGroup]);

    let primary = paths.find(p=>p.priority==='commander');
    if (!primary && pattern?.finish) {
      const groups = patternGroups(a,pattern,pool);
      primary = {title:pattern.finishTitle||pattern.title,summary:pattern.play+' '+pattern.finish,groups,
        pieces:pattern.cards.slice(0,3).map((c,i)=>[c,pattern.labels?.[i] || (a.leaders.includes(c)?'Commander':'Supporting card')])};
    }
    primary ||= paths.find(p=>p.priority==='supported') || paths.find(p=>p.priority==='other');
    if (!primary && !combos.length) {
      const attackers = creatures.filter(c=>c.power>=4 && !/your library has no cards in it/i.test(c.text) && !/\bdefender\b/i.test(c.text)).sort((a,b)=>b.power-a.power);
      if (attackers.length) primary = {title:'Combat damage',label:'Potential attackers',
        summary:'These creatures have the highest printed power in the deck.',
        pieces:attackers.slice(0,3).map(c=>[c,`${c.power} power`]),groups:[{label:'creatures with 4+ power',rows:attackers.map(c=>c.card)}]};
    }
    if (!primary && !combos.length) primary = paths.find(p=>p.priority==='conditional');
    const featured = new Set(primary?.pieces.map(([card])=>card));
    const more = paths.filter(p=>p!==primary &&
      !(p.pieces[0][1]==='Win condition' && featured.has(p.pieces[0][0]))).map(p=>{
      const card = p.pieces[0][0];
      const allies = unique([...p.pieces.map(([c])=>c), ...p.groups.flatMap(g=>g.rows)]).filter(c=>c!==card);
      return {title:p.title,why:p.summary,card,allies};
    });
    return {primary,more,combos};
  };
})(window.DeckAnalysisModel);
