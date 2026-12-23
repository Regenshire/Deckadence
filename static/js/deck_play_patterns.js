/* Explain an example line from the current cards. Never infer deck intent from
   its name, external ratings, or an incidental subtype on the commander. */
(function (model) {
  'use strict';

  // Read one face at a time. A shared I, II, ... line describes each of
  // those chapters. Never credit a later anthem to a Saga's opening turn.
  function sagaChapters(text) {
    const chapters = new Map();
    for (const [,numbers,effect] of text.matchAll(/^([IVX]+(?:, [IVX]+)*) [—–-] (.+)$/gm)) {
      for (const n of numbers.split(', ')) chapters.set(n,effect.trim());
    }
    const first = chapters.get('I') || '';
    const last = [...chapters.keys()].pop();
    const removal = first.split(' — ').pop().match(/^(Exile|Destroy) (?:up to one )?target ((?:nontoken )?(?:artifact, enchantment, or tapped creature|artifact or creature|artifact|enchantment|creature|permanent)(?: an opponent controls)?(?: with (?:mana value|power) \d+ or greater)?)(?: until this Saga leaves the battlefield)?\.$/i);
    const returns = /^Return the exiled card to the battlefield/i.test(chapters.get('III') || '');
    const tokens = first.match(/^Create ((?:two|three|four|five|six|\d+) \d+\/\d+ [^.]+ creature tokens)\.$/i);
    const repeated = [];
    for (const [n,effect] of chapters) {
      if (effect!==first) break;
      repeated.push(n);
    }
    const army = tokens && repeated.length>1 && repeated.at(-1)!==last &&
      /^Other creatures you control get \+\d+\/\+\d+ until end of turn\./i.test((chapters.get(last)||'').split(' — ').pop());
    return {first, last, returns, untilLeaves:/until this Saga leaves the battlefield/i.test(first),
      removal:removal && last!=='I' ? removal[1].toLowerCase()+' '+(/^[aeiou]/i.test(removal[2])?'an ':'a ')+removal[2] : '',
      army:army ? {tokens:tokens[1],through:repeated.at(-1)} : null};
  }

  const printedNumber = n => /^\d+$/.test(String(n)) ? Number(n) : null;
  function front(card) {
    const raw = card.raw;
    const face = raw.faces_json?.find(f => f.face_index === 0 || f.side === 'a') || raw.faces_json?.[0];
    const name = face?.face_name || card.name.split(' // ')[0];
    const text = (face ? face.oracle_text || '' : raw.text || '').replace(/\([^()]*\)/g, '').trim();
    const type = (face?.type_line || raw.type_line || '').split(' // ')[0];
    return {
      card, name, short: name.split(',')[0], mv: card.mv,
      text, type, chapters:/\bSaga\b/.test(type) ? sagaChapters(text) : null,
      power: printedNumber(face ? face.power : raw.power),
      toughness: printedNumber(face ? face.toughness : raw.toughness),
    };
  }

  model.playFace = front;

  // Prefer the most specific interaction. Resolve ties consistently even
  // when the Builder changes the visual ordering of a deck.
  function pick(cards, ...preferences) {
    for (const matches of preferences) {
      const selected = cards.find(matches);
      if (selected) return selected;
    }
    return null;
  }
  const says = pattern => c => pattern.test(c.text);
  const creature = c => /\bCreature\b/.test(c.type);
  const artifactCreature = c => creature(c) && /\bArtifact\b/.test(c.type);
  const saga = c => /\bSaga\b/.test(c.type);
  const spell = c => /\b(?:Instant|Sorcery)\b/i.test(c.type);
  const createsBodies = /\bcreate (?:a|an|one|two|three|four|five|six|X|\d+|that many) [^.;\n]*(?:creature tokens?\b|token that.s a copy of (?:another |target |a |that |equipped )?creature)|\boffspring \{/i;
  // The local score shows access to name thresholds. These are not
  // automatic token sources for an unrestricted attack recommendation.
  const tokenLine = line => createsBodies.test(line) &&
    !/if you control \w+ or more lands with different names/i.test(line) &&
    !/(?:opponents?|target player|they|its controller|its owner) (?:may )?create /i.test(line);
  model.makesCreatureTokens = c => createsBodies.test(c.text) && c.text.split('\n').some(tokenLine);

  // Require a repeatable event and its effect on the same ability. A
  // permanent with a one-time entry effect is still a one-time source.
  model.recurringMaker = c => !spell(c) && c.text.split('\n').some(line=>tokenLine(line) &&
    /^(?:[^.\n]* — )?(?:whenever |at the beginning of )|^[^.\n]*: create |\boffspring \{/i.test(line) &&
    !/sacrifice (?:this |it\b)|exile this /i.test(line));
  model.protectionSpell = c => spell(c) && (c.card.roles.includes('Protection') ||
    /\b(?:gain|gains|have|has) [^.\n]*(?:hexproof|indestructible|protection from)|\bphases? out\b/i.test(c.text));

  // A forced sacrifice or a death trigger is not an activated outlet.
  model.sacrificeOutlet = c => !spell(c) &&
    /^(?:[^.\n:]* — )?(?:(?:\{[^}]+\})+, )*sacrifice (?:another|a) creature:/im.test(c.text);

  const makesBodies = says(/\bcreate (?:a|an|one|two|three|four|five|six|X|\d+) [^.;\n]*creature tokens?\b/i);
  const buffsTeam = says(/(?:other )?creatures you control get \+\d+\/\+\d+/i);
  const addsCounters = says(/\bput (?:a|one|two|three|X|\d+) \+1\/\+1 counters? on (?:each|target|up to|any)/i);
  const hasCounters = says(/enters (?:the battlefield )?with [^.\n]*\+1\/\+1 counters? on it|\b(?:unleash|undying|modular|graft)\b/i);
  const deathDrain = says(/whenever (?:another |a )?creature you control dies, each opponent loses \d+ life|whenever a token you control leaves the battlefield, each opponent loses \d+ life/i);
  const tokenDrain = says(/whenever you create or sacrifice a token, each opponent loses \d+ life/i);
  const mills = says(/(?:^|[,.:—] )(?:(?:you|each player) )?mills? (?:[a-z]+|\d+)\b/im);

  const threat = c => creature(c) && c.power >= 4;
  const biggest = cards => [...cards].sort((a,b) => (b.power || 0) - (a.power || 0))[0];
  const attackTrigger = says(/whenever (?:you attack|[^,.\n]* attacks?\b)/i);
  const landReturn = says(/(?:play|return|put)[^.\n]*land (?:cards?|permanents?)[^.\n]*from your graveyard/i);
  const counterDraw = says(/whenever you put one or more \+1\/\+1 counters on a creature you control, you may draw that many cards/i);

  model.rewindsSagas = c => {
    const trigger = c.text.match(/whenever ([^\n]+?) attacks, you may remove a lore counter from each of any number of Sagas you control\. Put a \+1\/\+1 counter on ([^\n]+?) for each lore counter removed/i);
    const self = name => name===c.short || name===c.name || /^this creature$/i.test(name);
    return !!trigger && self(trigger[1]) && self(trigger[2]);
  };
  model.flyingGuard = c => /\bAura\b/.test(c.type) && /Enchant creature(?: you control)?\s+Enchanted creature has flying and hexproof\./i.test(c.text);
  model.counterProtection = c => /\bInstant\b/.test(c.type) && /put a \+1\/\+1 counter on target creature(?: you control)?\. It gains hexproof until end of turn/i.test(c.text);

  function sagaPattern(leader, pool, line) {
    const {short, text} = leader;
    const sagas = pool.filter(saga);
    if (!sagas.length) return;
    if (model.rewindsSagas(leader)) {
      // Prefer repeatable removal to evasion. When possible, exile a
      // creature without a size restriction or a leaves-play condition.
      const removal = sagas.filter(c=>c.chapters.removal);
      const control = pick(removal, c=>c.chapters.removal==='exile a creature' && !c.chapters.untilLeaves,
        c=>!c.chapters.untilLeaves, ()=>true);
      if (control) {
        const guard = pick(pool,model.flyingGuard);
        const play = `Use chapter I of ${control.name} to ${control.chapters.removal} before combat. Attack an exposed opponent with ${short} and remove one lore counter from each Saga you want to repeat. Taking this Saga from one to zero sets up chapter I again next turn.`;
        const finish = `${short} gets a +1/+1 counter per lore counter removed. An opponent loses after taking 21 total combat damage from ${short}.`;
        const plan = line('Repeat chapter I to remove threats', [control,guard], play, finish, `Commander damage with ${short}`);
        plan.labels = ['Commander','Chapter I removal','Flying and hexproof'];
        return plan;
      }
      // A final chapter normally finishes before combat, so use chapter II
      // only if a later chapter exists on this same face.
      const middle = sagas.filter(c => /^II — /m.test(c.text) && /^III — /m.test(c.text));
      const lift = pick(middle, says(/^II — Target creature you control gets \+\d+\/\+\d+ and gains flying until end of turn\./m));
      const grow = pick(middle, says(/^II — Put (?:a|two|three) \+1\/\+1 counters? on target creature you control\./m));
      const army = pick(sagas, says(/^I(?:, [IV]+)* — Create [^\n]*creature tokens?\./m));
      const source = lift || grow || army || sagas[0];
      const draw = pick(pool, counterDraw);
      let setup, finish;
      if (lift || grow) {
        const bonus = lift?.text.match(/^II — .*?(\+\d+\/\+\d+)/m)?.[1];
        setup = `Use chapter II of ${source.name} to ${lift ? `give ${short} ${bonus} and flying` : `put counters on ${short}`}. Attack with ${short} and remove a lore counter from that Saga. Its next lore counter repeats chapter II.`;
        finish = lift ? `Keep ${short} flying over blockers and focus commander damage on one opponent at a time.` :
          `Stack those counters on ${short} and attack the player with the fewest blockers for commander damage.`;
      } else if (army) {
        setup = `Let ${army.name} make creatures, then attack with ${short} and take a lore counter off the Saga. Its next counter can repeat the token chapter.`;
        finish = `Force blockers to choose between a growing ${short} and the army your Sagas produce.`;
      } else {
        setup = `Attack with ${short} before ${source.name} reaches its last chapter. Remove a lore counter so the next one repeats the current chapter.`;
        finish = `Build up ${short} across attacks and concentrate commander damage on one opponent at a time.`;
      }
      const reward = `${short} gets a +1/+1 counter for each Saga you rewind${draw ? `, and ${draw.short} can draw that many cards once each turn` : ''}.`;
      return line('Repeat Saga chapters', [source, draw], `${setup} ${reward}`, finish,
        lift||grow||!army ? 'Commander damage from Saga chapters' : 'Attack with Saga tokens');
    }
    if (/whenever the final chapter ability of a Saga you control resolves/i.test(text) &&
        /until you reveal a Saga card/i.test(text) && sagas.length >= 2) {
      const takeover = pick(sagas, says(/put target creature (?:or planeswalker )?card from a graveyard onto the battlefield under your control/i));
      const start = sagas.find(c => c !== takeover);
      const next = takeover || sagas.find(c => c !== start);
      return line('Chain final chapters', [start, next],
        `Stagger your Sagas so they finish on different turns. When ${start.name} finishes, ${short} can put the next Saga from your library straight onto the battlefield. The first chapter starts immediately.`,
        takeover ? `Use ${takeover.name} to bring back a threat from any graveyard, then attack while your chapters keep resolving.` :
          `Let Sagas like ${next.name} keep generating value while you spend your mana developing attackers.`);
    }
  }

  // Separate the action from a permanent that only watches it happen.
  model.conniveCombat = c => c.text.match(/at the beginning of combat on your turn, target (\w+) you control gains menace until end of turn\. It connives\./i)?.[1];
  model.conniveTeam = c => c.text.match(/whenever a creature you control connives, put a \+1\/\+1 counter on each (\w+) you control\./i)?.[1];
  model.discardChoice = c => c.text.match(/whenever you discard a card, choose one that hasn.t been chosen this turn [^\n]*\n(?:• [^\n]*\n)*?• each opponent loses (\d+) life\./i)?.[1];
  model.canConnive = c => /(?:^|, |: |\. )(?:(?:it|this creature|target creature you control|each creature that convoked this spell|[^,\n]+?) connives|you may have it connive)\./im.test(c.text)
    && !/target creature an opponent controls connives|opponent.* may have .* connive/i.test(c.text);
  model.canDiscard = c => model.canConnive(c) || /(?:^|, |: |then |you may )discard (?:a |two |three |your hand)/im.test(c.text);

  function pattern(leader, pool, trigger) {
    const {short, text} = leader;
    if (!text || !pool.length) return;
    const line = (title, support, play, finish, finishTitle=title) => ({
      title, play, finish, finishTitle,
      cards: [...new Set([leader, ...support.filter(Boolean)].map(c => c.card))]
    });
    const find = (...preferences) => pick(pool, ...preferences);
    const sagas = sagaPattern(leader, pool, line);
    if (sagas) return sagas;

    // Extra draws, casting windows and noncombat damage.
    if (/whenever an opponent draws a card, .*deals? \d+ damage to that player/i.test(text)) {
      const wheel = find(says(/each player discards (?:their|his or her) hand, then draws seven cards/i),
        says(/each player (?:discards|shuffles)[^\n]*hand[^\n]*draws? /i), says(/each player draws (?:an additional|two|three)/i));
      const pain = find(says(/whenever (?:a player|an opponent) draws a card, [^\n]*(?:damage to that player|that player loses)/i));
      if (wheel) return line('Punish extra draws', [wheel, pain],
        `Get ${short} onto the battlefield before using ${wheel.name}. Each card an opponent draws triggers ${short} separately.${pain ? ` ${pain.short} punishes those same draws.` : ''}`,
        'Chain group draws to damage the whole table, even when nobody can attack profitably.');
    }
    if (/whenever you cast a noncreature spell with mana value 3 or greater/i.test(text) &&
        /deals 2 damage to each opponent/i.test(text)) {
      const spells = pool.filter(c => !creature(c) && !c.card.land && c.mv >= 3);
      const draw = pick(spells, says(/\bdraw (?:a|two|three|four|X) cards?\b/i)) || spells[0];
      const instant = pick(spells, c => c !== draw && /\bInstant\b/.test(c.type));
      if (draw) return line('Cast spells to drain the table', [draw, instant],
        `Cast ${draw.name} with ${short} in play to deal 2 to each opponent.${instant ? ` Hold ${instant.name} for a second trigger when you need it.` : ''}`,
        `Two qualifying spells in a turn deal 4 to each opponent.${/if a player lost 4 or more life this turn, you draw/i.test(text) ? ' That also sets up the end-step draw.' : ''}`);
    }
    if (/whenever an opponent loses life for the first time during each of their turns/i.test(text)) {
      const tax = find(says(/at the beginning of each opponent.s upkeep, [^\n]*(?:damage to that player|that player loses)/i),
        says(/whenever (?:a player|an opponent) (?:draws a card|casts a spell|taps a land)[^\n]*(?:damage to that player|that player loses)/i));
      if (tax && /\+1\/\+1 counter.*draw a card/i.test(text)) return line('Pressure every turn', [tax],
        `Set up ${tax.name} to cost opponents life on their own turns. The first time each opponent loses life on their turn, ${short} grows and you draw a card.`,
        `Keep the life loss going around the table, then attack with a much larger ${short}.`);
    }
    if (/targets only .+, copy that spell for each other creature you control/i.test(text)) {
      const pump = pick(pool.filter(c=>/\b(?:Instant|Sorcery)\b/.test(c.type)),says(/target creature gets \+[^\n]+draw a card|draw a card[^\n]+target creature gets \+/i),
        says(/target creature (?:you control )?gets \+/i));
      const bodies = find(c=>!c.card.land && c!==pump && makesBodies(c));
      if (pump) return line('Copy a combat trick', [bodies, pump],
        `${bodies ? `Build a board with ${bodies.name}` : 'Build a board of small creatures'}, then cast ${pump.name} targeting only ${short}. Each other creature it could target gets a copy.${/draw a card/i.test(pump.text) ? ' The copies can draw cards too.' : ''}`,
        'Turn one pump spell into a team-wide boost and attack before it wears off.', 'Boost the whole attack with one spell');
    }
    if (/whenever you cast your second spell each turn, copy that spell if it targets a permanent or player/i.test(text)) {
      const cheap = find(c => !c.card.land && c.mv === 1);
      const removal = pick(pool.filter(c => c !== cheap && /\b(?:Instant|Sorcery)\b/.test(c.type)),
        says(/^Exile target creature/i), says(/(?:destroy|exile|return) target (?:creature|nonland permanent)/i));
      const mage = find(says(/whenever you cast or copy an instant or sorcery spell, [^\n]*gets \+1\/\+1/i));
      if (removal && mage) return line('Copy spells for magecraft', [removal,mage],
        `With ${mage.short} alongside your commander, cast a cheap spell first. Make ${removal.name} your second spell and target a creature. Use the copy from ${short} to target another blocker.`,
        `Each instant or sorcery you cast or copy grows ${mage.short} for the turn. Chain spells before combat and attack through the openings you create.`);
      if (cheap && removal) return line('Double the second spell', [cheap, removal],
        `Lead with ${cheap.name}, then cast ${removal.name} targeting a creature. ${short} can copy it and choose a new target.`,
        `Clear two blockers with one spell and keep attacking with ${short}.`);
    }

    // Tokens being created, leaving the battlefield, or being sacrificed
    // are three different events. Only describe a payoff for its own event.
    if (/tokens plus that many .*Squirrel creature tokens/i.test(text) && /sacrifice X Squirrels/i.test(text)) {
      const maker = find(says(/whenever another creature you control dies, create a Treasure token/i), makesBodies,
        says(/\bcreate (?:a|two|three) (?:Treasure|Food|Clue) tokens?/i));
      const drain = find(tokenDrain, deathDrain);
      if (maker) return line('Tokens and sacrifice', [maker, drain],
        `Use ${maker.name} to make tokens. ${short} adds a Squirrel for each one, even when the original is a Treasure. Sacrifice Squirrels to shrink blockers.`,
        drain ? `${drain.short} makes each opponent lose life as you sacrifice Squirrels. Attack with the ones you keep.` :
          'Spend only the Squirrels you need to clear a path. Send the rest into combat together.');
    }
    if (/sacrifice another creature: create X [^\n]*creature tokens[^\n]*sacrificed creature.s power/i.test(text)) {
      const fodder = biggest(pool.filter(threat));
      const drain = find(deathDrain, buffsTeam);
      if (fodder) return line('Trade power for an army', [fodder, drain],
        `Sacrifice ${fodder.name} to ${short}. At its printed power of ${fodder.power}, that makes ${fodder.power} creature tokens from a single body.`,
        drain && deathDrain(drain) ? `Attack with the tokens. With ${drain.short} out, even creatures that die in combat can cost opponents life.` :
          `${drain ? `Use ${drain.name} to boost the team. ` : ''}Attack with more creatures than opponents can block.`);
    }
    if (/\bPopulate\b/i.test(text) && /gain life equal to that creature.s toughness/i.test(text)) {
      const maker = find(says(/create (?:a|an) [4-9]\/[4-9] [^.\n]*creature token/i), makesBodies);
      const payoff = find(says(/whenever you gain life, put a \+1\/\+1 counter on each creature you control/i));
      if (maker) return line('Populate big tokens', [maker, payoff],
        `Make a creature token with ${maker.name}. Use ${short} to copy your best token and gain life equal to the new creature’s toughness.`,
        payoff ? `${payoff.short} turns life gain into counters across your board. Attack with the growing army.` :
          'Keep copying your largest threat until a single blocker can’t hold off the attack.');
    }

    // Combat. An attack trigger does not require connecting with a player.
    if (/creature attacking causes a triggered ability[^\n]*trigger|attacking causes a triggered ability/i.test(text) &&
        /triggers an additional time/i.test(text)) {
      const attacker = find(c => attackTrigger(c) && makesBodies(c), c => attackTrigger(c) && creature(c));
      const boost = find(c => c !== attacker && /whenever a creature you control attacks,[^\n]*gets? \+/i.test(c.text));
      if (attacker) return line('Attack triggers', [attacker, boost],
        `Attack with ${attacker.short} while ${short} is in play. Its attack ability triggers twice, before blockers are declared.${boost ? ` ${boost.name} can double up its attack triggers too.` : ''}`,
        makesBodies(attacker) ? 'Use the extra bodies to overwhelm blockers. Creatures that enter already attacking don’t trigger attack abilities themselves.' :
          'Repeat the attack each turn to get value even when the defending player can block.');
    }
    if (/artifact creatures you control get \+\d+\/\+\d+/i.test(text)) {
      const boost = text.match(/artifact creatures you control get (\+\d+\/\+\d+)/i)[1];
      const unit = find(c => artifactCreature(c) && /flying|menace|trample|can.t be blocked/i.test(c.text), artifactCreature);
      const anthem = find(c => c !== unit && /artifact creatures you control get \+\d+\/\+\d+/i.test(c.text));
      if (unit) return line(/assimilate that card/i.test(text) ? 'Assimilate and attack' : 'Artifact attackers', [unit, anthem],
        `${short} gives artifact creatures like ${unit.name} ${boost}.${/enters or attacks,[^\n]*assimilat/i.test(text) ? ' Each entry or attack can turn an opposing creature card into another artifact attacker that gets the same bonus.' : ''}`,
        anthem ? `Add the bonus from ${anthem.name} and attack with the whole artifact army.` :
          'Spread the bonus across several attackers so a single blocker can’t absorb it all.');
    }
    if (/assigns combat damage equal to its toughness/i.test(text)) {
      const wall = pool.filter(c => creature(c) && c.power != null && c.toughness > c.power &&
        (/attack as though they didn.t have defender/i.test(text) || !/\bdefender\b|can.t attack/i.test(c.text)))
        .sort((a,b)=>b.toughness-a.toughness)[0];
      const pump = find(says(/(?:target creature|creatures you control) gets? \+0\/\+[2-9]/i));
      if (wall) return line('Attack with toughness', [wall, pump],
        `Deploy ${wall.name} before ${short}. ${/target creature you control assigns/i.test(text) ? `Target ${wall.short} with ${short}’s ability before damage` : `Attack with ${wall.short}`} to assign ${wall.toughness} combat damage at its printed toughness instead of ${wall.power}.`,
        pump ? `Use ${pump.name} in combat. The extra toughness also increases the damage you assign.` :
          'Turn defensive creatures into attackers that hit far harder than their printed power suggests.');
    }
    if (/draw a card for each equipped attacking creature/i.test(text)) {
      const gear = pool.filter(c => /\bEquipment\b/.test(c.type));
      const big = pick(gear, says(/equipped creature gets \+(?:[4-9]|10)\//i), says(/equipped creature gets \+/i)) || gear[0];
      const extra = pick(gear, c => c !== big && /double strike|trample|can.t be blocked|flying/i.test(c.text));
      if (big) return line('Equip the attack', [big, extra],
        `${/when [^\n]+ enters, attach .*equipment/i.test(text) ? `Play ${big.name} first so ${short} can attach it on entry.` : `Equip ${short} with ${big.name}.`} ${extra ? `Put ${extra.name} on a second attacker. ` : ''}Attack with ${short} to draw for every equipped attacker.`,
        'Keep drawing into Equipment, then concentrate the strongest boosts on your commander to finish one opponent at a time.');
    }
    if (/whenever [^,\n]+ attacks, reveal the top card/i.test(text) && /mana value is odd/i.test(text)) {
      const hit = biggest(pool.filter(c => threat(c) && c.mv >= 5 && c.mv % 2 === 1));
      const arrange = find(says(/(?:put|return) [^\n]*on top of your library/i), says(/\bscry [1-9]/i));
      if (hit) return line('Set up the top card', [arrange, hit],
        `${arrange ? `Use ${arrange.name} to influence your next reveal. ` : ''}Attack with ${short}. Revealing ${hit.name} lets you cast a mana value ${hit.mv} threat for free because that value is odd.`,
        'Keep attacking to put expensive threats into play while leaving mana open to protect the board.', 'Attack with high-cost threats');
    }

    // Counter placement and movement matter even before a creature connects.
    if (/move a counter from target creature you control/i.test(text) && /combat damage to a player[^\n]*proliferate/i.test(text)) {
      const setup = find(says(/next cast a creature spell[^\n]*additional \+1\/\+1 counters/i), addsCounters, hasCounters);
      const pass = find(says(/whenever you put one or more counters on a creature[^\n]*can.t be blocked/i));
      if (setup) return line('Move counters through blockers', [setup, pass],
        `Start with counters from ${setup.short}. At the beginning of combat, use ${short} to move one onto an attacker.${pass ? ` ${pass.short} can make that creature unblockable for the turn.` : ''}`,
        'Connect with a creature carrying a counter to draw and proliferate once each turn. Spread +1/+1 counters so the whole attack grows.');
    }
    if (/whenever one or more -1\/-1 counters are put on a creature/i.test(text) && /its controller loses 1 life/i.test(text)) {
      const place = find(says(/put (?:a|two|three) -1\/-1 counters? on (?:each|target) creature/i));
      if (place) return line('Turn blight into pressure', [place],
        `Use ${place.short} to put -1/-1 counters on opposing creatures. ${short} costs their controller 1 life per affected creature. Putting counters on your own creatures can draw cards instead.`,
        'Wear down blockers and their controllers together, then attack through the gaps.');
    }
    if (/whenever a creature you control with a counter on it dies, draw a card/i.test(text) ||
        /permanent you control is put into a graveyard[^\n]*if it had one or more counters/i.test(text)) {
      const body = find(c => creature(c) && (hasCounters(c) || /\bravenous\b/i.test(c.text)), addsCounters);
      const draw = /dies, draw a card/i.test(text);
      if (body) return line(draw ? 'Turn trades into cards' : 'Pass counters forward', [body],
        `Develop creatures with counters using ${body.short}. With ${short} in play, ${draw ? 'a creature with a counter on it draws you a card when it dies' : 'a permanent going to the graveyard can pass its counters on as +1/+1 counters to a creature'}.`,
        draw ? 'Keep attacking. Trading creatures in combat refills your hand for the next wave.' :
          'Move the power onto a surviving attacker so that trading creatures in combat still advances your attack.', 'Attack with counter-boosted creatures');
    }
    if (/counter on each creature you control/i.test(text) && /whenever a token you control enters/i.test(text)) {
      const source = find(makesBodies);
      if (source) return line('Grow the whole team', [source],
        `Let ${source.name} create tokens with ${short} in play. The first token each turn can put a +1/+1 counter on every creature you control.`,
        /gain menace, trample, and lifelink/i.test(text) ? 'Activate the team bonus before blockers. Menace stretches their defenses and trample pushes damage through.' :
          'Make tokens on successive turns so each new wave strengthens the creatures already attacking.');
    }
    if (/proliferate/i.test(text)) {
      const permanent = find(c => /enters with [^\n]*\+1\/\+1 counter/i.test(c.text) && /remove a \+1\/\+1 counter[^\n]*damage/i.test(c.text));
      const grow = find(says(/\bproliferate\b/i));
      if (permanent) return line('Build up counters', [permanent, grow],
        `Start ${permanent.name} with at least one +1/+1 counter. ${short}${grow ? ` and ${grow.name}` : ''} can proliferate to add more.`,
        'Spend spare counters on damage. Leave one in place so the next proliferation can build it back up.');
    }

    // Repeated land drops and cards leaving the graveyard.
    if (/whenever you sacrifice a land, each opponent loses/i.test(text)) {
      const land = find(c => c.card.land && /sacrifice this land: search your library/i.test(c.text),
        c => c.card.land && /sacrifice this land:/i.test(c.text) && !/threshold/i.test(c.text));
      const replay = find(landReturn);
      if (land || replay) return line('Sacrifice and replay lands', [land, replay],
        `${/station/i.test(text) ? `Station ${short} to unlock its land sacrifice ability. ` : ''}${replay ? `Use ${replay.name} to recover lands from your graveyard.` : `Use ${land.name} as a sacrifice outlet.`}`,
        `Once the life-loss ability is active, every land you sacrifice${land ? `, including ${land.name},` : ''} drains each opponent.`);
    }
    if (/whenever one or more cards leave your graveyard, create/i.test(text) && landReturn(leader)) {
      const land = find(c => c.card.land && /sacrifice [^:\n]*:/i.test(c.text));
      const replay = find(c => !c.card.land && (landReturn(c) || c.card.roles.includes('Recursion')));
      if (land || replay) return line('Turn the graveyard into an army', [land, replay],
        `${land ? `Sacrifice ${land.name}, then attack with ${short} to return the land tapped.` : `Attack with ${short} to bring back a land.`} Each time one or more cards leave your graveyard together, you get a creature token.`,
        `${replay ? `Use ${replay.name} for another chance to make a token. ` : ''}Keep the lands flowing and attack with the growing army.`);
    }
    if (/mill (?:two|three|five) cards/i.test(text) && /from (?:among them|your graveyard)[^\n]*battlefield/i.test(text)) {
      const small = /power 3 or less/i.test(text);
      const targets = pool.filter(c => creature(c) && (small ? c.power !== null && c.power <= 3 : threat(c)));
      const hit = small ? pick(targets, says(/when [^,\n]+ enters,/i)) : biggest(targets);
      const fuel = find(c => c !== hit && mills(c));
      if (hit) {
        const when = small ? `Connect with ${short} and pay for the combat damage trigger` :
          /four or more card types/i.test(text) ? 'Exile cards spanning four card types at your end step, including that creature,' :
          `Cast ${short} and resolve its cast trigger`;
        return line('Fill the graveyard', [fuel, hit],
          `${fuel ? `Use ${fuel.name} to mill cards. ` : ''}Aim to get ${hit.name} into the graveyard. ${when} to bring it onto the battlefield.`,
          small ? 'Keep connecting to rebuild your board and reuse entry abilities without recasting those creatures.' :
            'Attack with the large creatures you bring back while saving mana for the next threat.', 'Attack with creatures from the graveyard');
      }
    }

    // A repeatable resource and the outlet that converts it into an attack.
    if (/at the beginning of your upkeep, investigate\./i.test(text) &&
        /whenever you draw your second card each turn, put two \+1\/\+1 counters on /i.test(text)) {
      const sneak=find(says(/tap two untapped artifacts you control: target creature can.t be blocked this turn/i));
      const hit=find(says(/whenever this creature or another artifact you control enters, put a \+1\/\+1 counter on this creature\. it can.t be blocked this turn/i));
      if (sneak || hit) return line('Investigate and grow attackers',[sneak,hit],
        'Investigate at upkeep. After your normal draw, pay {2} and sacrifice a Clue for your second card to put two +1/+1 counters on '+short+'.',
        (sneak?'Before blockers, use '+sneak.name+' to tap two untapped artifacts so '+short+' can deal commander damage. ':'')+
        (hit?'Each new Clue also grows '+hit.name+' and lets it attack unblocked that turn.':''),
        'Turn Clues into unblocked attacks');
    }
    if (/whenever you cast an artifact spell, you get \{E\}/i.test(text)) {
      const make=find(says(/pay \{E\}\{E\}\{E\}: create a tapped 3\/3 colorless robot artifact creature token/i));
      const boost=find(c=>artifactCreature(c) && /when this creature enters, you get \{E\}\{E\}\s*\./i.test(c.text));
      if (make && boost) return line('Build a Robot army',[boost,make],
        'Cast '+boost.name+' while '+short+' is in play. The cast gives you one energy and the creature gives you two more when it enters.',
        'Spend three energy on '+make.name+' to create a tapped 3/3 Robot. Attack on a later turn.'+
        (/whenever one or more artifact creatures you control deal combat damage to a player, you get \{E\}/i.test(make.text)?
          ' Connecting with artifact creatures replenishes energy once per player hit in that damage step.':''),
        'Turn energy into artifact attackers');
    }
    // Prefer outlets that convert the repeatable combat trigger into a board.
    // A printed win at twenty counters has a separate timing check.
    if (/two charge counters on up to one other target artifact/i.test(text)) {
      const token = /^(?:\{T\}, )?remove three charge counters from this artifact: create a (\d+\/\d+) [^.\n]*artifact creature token\./im;
      const factory = find(c=>token.test(c.text) && /whenever you cast an artifact spell, you may put a charge counter on this artifact/i.test(c.text),says(token));
      const anthem = find(says(/\{T\}: put a \+1\/\+1 counter on each artifact creature you control/i));
      if (factory) {
        const size=factory.text.match(token)[1];
        const tap=/^\{T\}, Remove three charge counters/im.test(factory.text);
        const setup=/whenever you cast an artifact spell, you may put a charge counter on this artifact/i.test(factory.text)
          ? 'Cast another artifact to supply the third counter.' : 'Use a second combat trigger if you still need another counter.';
        return line('Charge an artifact token maker',[factory,anthem],
          (/\bstation\b/i.test(text)?'Station '+short+' before combat. ':'')+
          'Put two charge counters on '+factory.name+' at the start of combat. '+setup,
          (tap?'Tap it and remove':'Remove')+' three counters to make a '+size+' artifact creature. '+
          (anthem?'Use '+anthem.name+' to grow the team. ':'')+'Attack with the new tokens on later turns.',
          'Build an army of artifact creatures');
      }
    }
    const explored = text.match(/at the beginning of combat on your turn, each (\w+) creature you control explores\./i);
    if (explored) {
      const members=pool.filter(c=>creature(c) && c.card.sub.includes(explored[1]));
      const more=find(says(/if a creature you control would explore, instead it explores, then it explores again/i));
      const through=find(says(/creatures you control with \+1\/\+1 counters on them can.t be blocked/i));
      if (members.length>=2) return line('Explore before attacking',[through||members[0],more||members.find(c=>c!==through && c!==members[0])],
        'Play '+explored[1]+' creatures before combat so each one explores. A land goes to your hand. Leave a nonland on top to give the next explorer a +1/+1 counter too.',
        (more?more.name+' lets each creature explore twice. ':'')+(through?through.name+' lets your creatures with +1/+1 counters attack without being blocked.':'Attack with your growing team.'),
        'Grow the team through exploration');
    }
    const tribe = text.match(/[Yy]ou may put a ([A-Z][a-z]+) creature card from among them onto the battlefield/);
    if (tribe) {
      const members = pool.filter(c => creature(c) && c.card.sub.includes(tribe[1]));
      const finisher = biggest(members);
      const trigger = pick(members, c => c !== finisher && /whenever another .*enters/i.test(c.text));
      if (finisher && members.length > 1) return line(`Deploy ${tribe[1]}s`, [finisher, trigger],
        `Use ${short} to look for a ${tribe[1]} like ${finisher.name}. Putting it straight onto the battlefield saves the mana you would need to cast it.`,
        `${trigger ? `Look for additional entry triggers from ${trigger.short}. ` : ''}Pressure opponents with the large creatures you put into play.`);
    }
    if (/[Ww]henever another ([A-Z][a-z]+) you control enters/.test(text) && /put a \+1\/\+1 counter on that/i.test(text)) {
      const kind = text.match(/whenever another ([A-Z][a-z]+) you control enters/i)[1];
      const members = pool.filter(c=>creature(c) && c.card.sub.includes(kind));
      if (members.length) return line(`${kind} reinforcements`, members.slice(0,2),
        `Get ${short} in play before casting ${members[0].short} so the new ${kind} picks up a +1/+1 counter.`,
        'Keep adding attackers and use the permanent power boosts to put opponents under pressure.');
    }
    if (/creature spells you cast gain offspring/i.test(text)) {
      const value = find(c => creature(c) && /when (?:this creature|[^,\n]+) enters, (?:you may )?(?:draw|create|return)/i.test(c.text));
      if (value) return line('Double entry abilities', [value],
        `With ${short} in play, pay the offspring cost as you cast ${value.name}. The 1/1 copy gets its own entry trigger.`,
        `Build an army of small copies.${/base power 1/i.test(text) ? ` Each one also increases ${short}’s power for a commander damage attack.` : ''}`);
    }
    if (/whenever you cast (?:an? )?(?:artifact or )?enchantment spell|each enchantment card in your hand has miracle/i.test(text)) {
      const cards = pool.filter(c=>/\bEnchantment\b/.test(c.type));
      const miracle = /miracle/i.test(text);
      const payoff = pick(cards, c=>threat(c) || makesBodies(c), c=>c.mv >= 4);
      if (payoff) return line('Build with enchantments', [payoff],
        miracle ? `Use the upkeep surveil to leave ${payoff.name} on top when you see it. Draw it as your first card that turn and use ${short}’s miracle discount.` :
          `Cast enchantments such as ${payoff.name} after ${short} resolves so you also get the cast trigger.`,
        (creature(payoff) || makesBodies(payoff)) ? 'Build up attackers while keeping mana for the next enchantment.' : '');
    }
    if (/whenever you cast a spell, target opponent draws a card/i.test(text) && /gains flying.*second time/i.test(text)) {
      const drain=find(says(/whenever you draw a card, each opponent loses 1 life\./i));
      const draw=find(c=>/^you and target opponent each draw three cards\./im.test(c.text));
      if (drain && draw && /you draw two cards/i.test(text)) return line('Draw cards and grow an attacker',[drain,draw],
        'With '+drain.name+' in play, each card you draw costs every opponent 1 life. '+draw.name+' draws you three. Keep cards in hand so '+drain.short+' survives.',
        'Resolve '+short+'’s trigger twice in one turn to draw two more cards. Give your best attacker the counters and flying before combat.',
        'Drain the table and attack in the air');
      const pair = pool.filter(c=>/\bInstant\b/.test(c.type) && c.mv > 0 && c.mv <= 2).slice(0,2);
      if (pair.length === 2) return line('Cast spells in pairs', pair,
        `Cast ${pair[0].name} and ${pair[1].name} in the same turn when you have legal targets. Split the gifts between opponents. The second resolution of ${short}’s ability draws you two cards.`,
        `Put the counters on ${short} and keep attacking in the air for commander damage.`, 'Flying commander damage');
    }
    if (/whenever you activate an ability of a creature, draw a card/i.test(text)) {
      const body = find(c=>creature(c) && /\{T\}: Add/i.test(c.text), c=>creature(c) && /\{T\}:/.test(c.text));
      const hit = biggest(pool.filter(threat));
      if (body) return line('Activate on each turn', [body, hit],
        `Activate ${body.short} while ${short} is in play to draw a card. Save other creature activations for opponents’ turns to draw again.`,
        hit ? `Use the extra cards to keep pressure on with threats like ${hit.short}.` : '', 'Keep attacking with large creatures');
    }
    if (/whenever you attack, exile the top X cards/i.test(text) && /opponents you attacked/i.test(text)) {
      const maker = find(c => makesBodies(c) && !/whenever a creature deals combat damage to you/i.test(c.text), makesBodies);
      if (maker) return line('Attack multiple opponents', [maker],
        `Use ${maker.name} to build up attackers. Send them at different opponents so ${short} gives you more cards to play.`,
        'Keep the attacks going by spending the cards you exile before they expire.');
    }
    if (/whenever [^,\n]+ attacks, mill [^\n]*artifact creature card or Vehicle/i.test(text)) {
      const hit = biggest(pool.filter(artifactCreature));
      if (hit) return line('Find artifact creatures', [hit],
        `Attack with ${short} before casting your next threat. If the attack mills ${hit.name}, you can put it into your hand.`,
        'Turn repeated attacks into a supply of artifact creatures and replace threats that get removed.', 'Attack with artifact creatures');
    }
    if (/whenever you discard one or more land cards/i.test(text) && /each opponent loses/i.test(text)) {
      const tribe = model.conniveCombat(leader);
      const loss = text.match(/whenever you discard one or more land cards, each opponent loses (\d+) life/i)?.[1];
      if (tribe && loss && [leader,...pool].some(c=>creature(c) && c.card.sub.includes(tribe))) {
        const grow = find(c=>model.conniveTeam(c)===tribe);
        const drain = find(model.discardChoice);
        const attacker = find(c=>creature(c) && c.card.sub.includes(tribe) && c!==grow);
        if (grow || drain || attacker) {
          const play = `At the start of combat, your commander gives a ${tribe} menace and makes it connive. Discard a spare land and each opponent loses ${loss} life.`;
          const finish = [
            drain && `Once per turn, ${drain.short} can make each opponent lose ${model.discardChoice(drain)} more on that discard.`,
            grow ? `${grow.short} puts a +1/+1 counter on every ${tribe} you control each time one of your creatures connives.`
                 : 'Attack with menace to force opponents to block with at least two creatures.'
          ].filter(Boolean).join(' ');
          const plan = line('Connive before attacking', [drain,grow||attacker], play, finish,
            `Drain opponents and attack with ${tribe}s`);
          plan.labels = ['Connive and menace',...(drain?['Life loss on discard']:[]),grow?'Grows your team':'Attacker'];
          return plan;
        }
      }
      const loot = find(says(/draw [^\n]*then discard (?:a|two|three) cards?/i));
      if (loot) return line('Discard lands for life loss', [loot],
        `Use ${loot.name} to draw and discard a spare land while ${short} is in play. Each opponent loses life.`,
        'Discard lands in separate events to trigger the ability repeatedly and pressure the whole table.');
    }
    if (/whenever another historic permanent you control with mana value 3 or greater enters, draw/i.test(text)) {
      const source = find(c => c.mv >= 3 && /\b(?:Legendary|Artifact|Saga)\b/.test(c.type));
      const ship = find(c=>c.card.sub.includes('Spacecraft'));
      if (source) return line('Draw from historic permanents', [source,ship],
        `Play ${source.name} after your draw step with ${short} out. As a historic permanent with mana value at least three, it gives you another draw.`,
        ship && /second card each turn[^\n]*charge counters/.test(text) ? `Use the second draw to put charge counters on ${ship.name} and bring it online for combat.` : '');
    }
    if (/number of differently named lands you control/i.test(text) &&
        /enters or attacks, reveal the top card of your library\. You may cast that card without paying its mana cost/i.test(text)) {
      const measured = trigger?.kind==='reveal' && Array.isArray(trigger.entryLimit);
      if (measured && !trigger.active) return;
      if (/if it.s a land card, you may put it onto the battlefield tapped/i.test(text)) {
        const payoffs = pool.filter(c=>creature(c) && /whenever a land you control enters,/i.test(c.text));
        const tokens = pick(payoffs,
          says(/whenever a land you control enters, create (?:two|three|four) [^.\n]*creature tokens/i),
          says(/whenever a land you control enters, create (?:a|an) [^.\n]*creature token/i));
        const grow = pick(payoffs.filter(c=>c!==tokens),
          c=>/\btrample\b/i.test(c.text) && /whenever a land you control enters, put (?:a|two|three) \+1\/\+1 counters? on target creature you control/i.test(c.text),
          says(/whenever a land you control enters, put (?:a|two|three) \+1\/\+1 counters? on target creature you control/i));
        if (tokens && grow) {
          const result = line('Attack with a growing landfall army', [tokens,grow],
            'Play lands with different names to raise '+short+'’s free spell limit. A land revealed when '+short+' enters or attacks can enter tapped and trigger landfall.',
            'With '+tokens.name+' in play, land drops build an army. Use '+grow.name+' to grow an attacker. New tokens can attack on later turns.');
          result.labels=['Reveals extra lands','Makes creature tokens','Grows an attacker'];
          return result;
        }
      }
      // Rank an illustrative threat by mana saved at reachable thresholds.
      // The table measures the limit, never a guarantee of drawing a card.
      const reachable = c=>measured ? ((trigger.entryLimit[c.mv]||0)*trigger.active +
        (trigger.attackLimit?.[c.mv]||0)*trigger.repeat)*c.mv : 0;
      const hit = measured ? pool.filter(c=>threat(c) && trigger.targets?.includes(c.card.raw.oracleId) &&
        reachable(c)>0).sort((a,b)=>reachable(b)-reachable(a))[0] :
        biggest(pool.filter(c=>threat(c) && c.mv>0 && c.mv<=leader.mv));
      if (hit) return line('Build up different land names', [hit],
        `Prioritize differently named lands. Once you have ${hit.mv} names, ${short} can cast ${hit.name} for free if the entry or attack trigger reveals it.`,
        'Keep attacking to turn the top of the library into extra threats.');
    }
    if (/creature or planeswalker card[^\n]*put that card onto the battlefield/i.test(leader.card.raw.text || '')) {
      const hit = biggest(pool.filter(threat));
      const back = leader.card.raw.faces_json?.find(f=>f.face_index === 1 && /beginning of your upkeep/i.test(f.oracle_text));
      if (hit && (back || /−3: Exile another target/.test(text))) return line('Put big threats into play', [hit],
        back ? `Cast the reverse face, ${back.face_name}. Each upkeep can put a creature or planeswalker like ${hit.name} straight into play.` :
          `Use ${short}’s −3 on a spare creature or planeswalker. You could turn it into a threat like ${hit.name}.`,
        'Put pressure on opponents with large threats while keeping mana open to defend them.');
    }
  }

  function fallback(cards) {
    const engine = pick(cards,model.recurringMaker,model.makesCreatureTokens);
    const outlet = cards.find(c=>c!==engine && model.sacrificeOutlet(c));
    const drain = cards.find(c=>c!==engine && c!==outlet && deathDrain(c));
    if (engine && outlet && drain) return {title:'Sacrifice tokens', cards:[engine.card,outlet.card,drain.card],
       play:`Make creature tokens with ${engine.name} and sacrifice them to ${outlet.name} with ${drain.name} in play.`,
       finish:'Turn each sacrificed token into life loss for the table.'};
  }

  model.playPattern = function (analysis, trigger) {
    const cards = analysis.known.map(front).sort((a,b) =>
      (a.mv ?? Infinity) - (b.mv ?? Infinity) || a.name.localeCompare(b.name));
    // Check both command-zone abilities before trying a generic main-deck
    // pattern. Reordering the list must not promote a fallback over a partner.
    const leaders = cards.filter(c=>analysis.leaders.includes(c.card) && c.text)
      .sort((a,b)=>Number(a.card.raw.role==='partner')-Number(b.card.raw.role==='partner'));
    for (const leader of leaders) {
      const result = pattern(leader,cards.filter(c=>c.card.key!==leader.card.key),trigger);
      if (result) return result;
    }
    if (!leaders.length) return null;
    return fallback(cards.filter(c=>!analysis.leaders.includes(c.card))) || null;
  };
  // These are inspectable interactions, independent of popularity or deck name.
  // Match the front face that can be cast, including for modal double-faced cards.
  const interactions = [
    [/creature spells you cast gain offspring/i, 'Offspring can repeat these entry triggers',
      c=>creature(c) && /when this (?:artifact |enchantment )?creature enters,/i.test(c.text)],
    [/remove a lore counter from [^.]*sagas you control/i, 'Saga chapters you can repeat', saga],
    [/whenever the final chapter ability of a saga you control resolves/i, 'Sagas with final chapters', saga],
    [/tokens would be created under your control/i, 'Spells and abilities that make creature tokens', makesBodies],
    [/whenever you gain life,/i, 'Life gain that can trigger your commander',
      says(/\byou gain (?:\w+ life|life equal to)|\blifelink\b/i)],
    [/whenever you cast (?:an? )?(?:artifact or )?enchantment spell/i, 'Enchantment spells that trigger your commander',
      c=>/\bEnchantment\b/.test(c.type)&&!/\bLand\b/.test(c.type)],
    [/whenever you cast your second spell each turn, copy that spell if it targets/i,
      'Targeted spells to cast second', c=>/\b(?:Instant|Sorcery)\b/.test(c.type)&&
        /\btarget (?:creature|artifact|enchantment|permanent|opponent|player|planeswalker|land)\b|\bany target\b/i.test(c.text)],
    [/whenever you cast (?:or copy )?an instant or sorcery spell,/i, 'Instant and sorcery triggers',
      c=>/\b(?:Instant|Sorcery)\b/.test(c.type)],
    [/whenever a land you control enters|whenever a land enters (?:the battlefield )?under your control/i,
      'Extra land drops and lands brought into play',
      says(/play (?:an|one|two) additional lands?|(?:put|return) [^.\n]*(?:land card|lands? from your hand)[^.\n]*onto the battlefield|search your library for [^.\n]*land cards?[^.\n]*onto the battlefield/i)],
  ];
  model.commanderLinks = function(analysis) {
    const groups = [];
    const pool = analysis.known.filter(c=>!analysis.leaders.includes(c)).map(front);
    for (const card of analysis.leaders) {
      if (card.raw.unknown) continue;
      const leader = front(card);
      for (const [trigger,title,matches] of interactions) {
        const line = leader.text.split('\n').find(line=>trigger.test(line));
        if (!line) continue;
        const rows = pool.filter(matches).map(c=>c.card).sort((a,b)=>a.name.localeCompare(b.name));
        if (rows.length) groups.push({card,title,line,rows});
      }
    }
    return groups;
  };
  // Show the exact matching trigger, including its limits. A repeated
  // event alone cannot tell us if the player can (or wants to) win.
  const triggers = [
    ['Infinite magecraft triggers', /whenever you cast or copy an instant or sorcery spell,/i],
    ['Infinite card draw', /whenever you draw a card,/i],
    ['Infinite creature ETB', /whenever (?:another |a |one or more (?:other )?)creatures? (?:you control )?enters?(?: the battlefield)?(?: under your control)?,/i],
    ['Infinite creature LTB', /whenever (?:another |a |one or more (?:other )?)creatures? you control leaves? the battlefield,/i],
    ['Infinite creature tokens', /whenever (?:one or more |a )(?:creature )?tokens? (?:you control enters?|enters? (?:the battlefield )?under your control),/i],
    ['Infinite artifact tokens', /whenever (?:one or more |an? )(?:artifact(?: token)?|token)s? (?:you control enters?|enters? (?:the battlefield )?under your control),/i],
    ['Infinite lifegain', /whenever you gain life,/i],
    ['Infinite lifegain triggers', /whenever you gain life,/i],
    ['Infinite death triggers', /whenever (?:another |a |one or more (?:other )?)creatures? (?:you control )?dies?,/i],
    ['Infinite landfall triggers', /whenever a land (?:you control enters|enters (?:the battlefield )?under your control),/i],
    ['Infinite artifact ETB', /whenever (?:another |an? )artifact (?:you control enters|enters (?:the battlefield )?under your control),/i],
  ];
  model.comboPayoffs = function(analysis, variant) {
    const relevant = triggers.filter(([event]) => variant.results.includes(event));
    const seen = new Set(variant.pieces.map(p => p.oracleId));
    const hits = [];
    if (!relevant.length) return hits;
    for (const card of analysis.known) {
      if (!card.raw.oracleId || seen.has(card.raw.oracleId)) continue;
      for (const line of front(card).text.split('\n')) {
        const trigger = relevant.find(([,test]) => test.test(line));
        if (!trigger) continue;
        seen.add(card.raw.oracleId);
        hits.push({card, line, event:trigger[0]});
      }
    }
    return hits;
  };
})(window.DeckAnalysisModel);
