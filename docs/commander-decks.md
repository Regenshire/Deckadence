# Commander Decks

Open **Cards → Decks → Commander Decks**. The library uses active Commander decks saved in Deck Builder. Choose a row to see the report or use **Open in Builder** to edit the actual deck. The crown in Deck Builder links back to the report. Its **Print / Export** menu includes **Print Report Card**.

## Analyze a deck

Choose **Deck Analysis** below the report card or in the Deck Builder toolbar. Commander Decks reads the saved list. Deck Builder analyzes the cards currently on screen, including unsaved changes. Opening or closing analysis leaves the deck untouched.

- **Overview** lets you draw a sample hand and select a Game Changer to read its Oracle text. **Mana & draws** shows land odds before mulligans. The commander and partner count toward deck size and stay out of the library. Sideboards and maybeboards are excluded.
- **Sample play pattern** shows one way to use the commander with cards in the current list. Choose a card to read its rules. **How it wins** describes a possible finish. If Deckadence cannot identify a supported interaction, it shows your saved strategy or commander text when available.
- **[Deck Strategy](#deck-strategy)** shows the main archetype, secondary strategies, card synergies, commander dependency, weaknesses and ways to win.
- **Card roles** uses Scryfall Oracle Tags and card rules. A card can fill several roles. Choose a card in **Card explorer** and expand **Why these roles?** to see the tag or rule behind each assignment. A permanent’s own indestructible keyword does not count as protection. Fetch lands and ordinary land faces do not count as ramp. A spell that finds only lands counts toward Ramp, even if the land goes to hand.
- **Power & bracket** shows saved reports for the current Commander list, a local Deckadence estimate when the cards are fully identified, and any personal bracket override separately. Opening analysis leaves saved scores and overrides unchanged and never submits the deck for scoring.
- **Power & bracket → Deckadence → Turn estimates** shows setup odds from turns two through eight. Expand an estimate to see which cards qualify and their mana costs. Natural draws and land drops determine these odds. The calculation skips mana colors, tapped lands, mulligans, ramp and extra draws. Combo rows count the cards drawn from the library. Expand Setup to see the other requirements. These figures describe setup only and do not change your score or predict when you will win.
- **Power & bracket → Deckadence → Test a change** lets you replace one copy of a card or move another eligible commander from the library into the command zone. The latter option appears when the deck has a legal alternative. Both versions are scored locally using the cards currently open in Analysis, including unsaved changes in the builder. Compare power, automatic bracket, speed, consistency, interaction, win conditions and resilience. Close the test to discard it.
- **Card roles → Commander interactions** groups cards by a supported interaction with a commander. Expand a group to read the commander's ability and inspect the cards. These matches use local Oracle text. EDHREC rank remains a separate popularity measure.
- **Detailed charts** includes Balance, Types & subtypes and EDHREC. **Deck data** explains missing printings, unknown mana values and incomplete lists. It also flags Commander card pool, color identity, copy limit and commander selection issues. You can keep editing and saving with any of these notes present.
- **Deck data → Possible companions** shows sideboard cards with the companion ability. Select one to read its restriction. Check the starting deck against that restriction before declaring a companion. Sideboard cards stay out of the library, deck total, combo checks and scoring.

### Suggest Upgrades

In **Commander Decks** or **Deck Builder**, open a Commander deck and choose **Deck Analysis → Suggest Upgrades**. Start with nine additions or change the count. Choose Auto, Mana Base, Game Plan, Interaction, Speed, or a removal category. Mixed Removal looks for answers to creatures, artifacts and enchantments.

**Only available cards from Upgrades** starts on. This uses unreserved owned cards and proxies in eligible binders. Turn it off to search the wider card library. Cards already in the deck or sideboard are excluded across printings.

Deckadence ranks cards locally using the commander’s abilities, card text and patterns in bundled Commander decks. Choose a target bracket and whether to allow new Game Changers. The current deck counts toward the limits. The cEDH option favors early plays and uses the uncapped bracket. Check timing and combo intent in Bracket Lab.

- Select a row for its reasoning and printing. Use the checkboxes to choose cards.
- **Add to Sideboard** keeps the main deck intact. **Suggest cards to remove** starts off. Turn it on to review one-for-one swaps and their trade-offs. You can undo the changes before closing the suggestions.
- **Print Selected** creates a new editable print run named `YYYY-MM-DD UPGRADE - DECK NAME`. Only the checked additions go into the run, even when viewing swaps. Printing leaves the deck unchanged.

### Deck Strategy

Open a Commander deck and select **Deck Analysis → Deck Strategy**. You can also follow **Deck Strategy** from the sample play pattern on **Overview**. Deck Builder includes your unsaved edits. Reopen analysis after changing the list.

Select the **primary archetype** or a **secondary strategy** to see the cards behind it. **Enablers** set up an interaction, and **payoffs** reward it. A card can do both. For example, Zinnia gives creature spells offspring. If you pay that cost for Spirited Companion, the original and its copy each draw a card. Select a row in **Card synergies** to read both cards’ Oracle text.

**Card synergies** puts examples from the main strategy first, with extra weight for cards in the sample play and likely finish. When choosing between token makers, the analyzer favors a source you can use repeatedly. Keep protection spells available for threats, even if casting one would also trigger another card.

**Commander dependency** checks what still works after setting aside the commander and any partner. Open the rating to see the supporting cards. A surviving interaction can keep part of the strategy going even when you lose a specific way to win.

| Rating | What it means |
| --- | --- |
| High | The main deck lacks an identified pairing for the primary strategy or a required part of a checked finish. |
| Moderate | A commander contributes and the main deck also has a way to continue the strategy. |
| Low | The identified primary interactions work independently of the command zone. |

For a sacrifice finish based on creature tokens, the analyzer checks for a token maker, a sacrifice outlet and a death trigger that makes opponents lose life. If a piece is missing, **What still works** shows any surviving pairs. **Separate strategy** identifies an alternative from another theme. It does not lower the dependency rating.

**Strategy weaknesses** highlights likely disruptions and relevant protection. **Cards with low synergy** appears only when the analyzer finds narrow abilities with at most one other identified source of support. Check the card’s other uses before considering a cut. Select **View payoff support** in **Card synergies** to see the main strategy’s payoffs, starting with those that have the fewest matching enablers. Expand a payoff to see those enablers. If some cards are unidentified, the support list stays available and the low-synergy flags are withheld.

### Find ways to win

In **Deck Strategy**, select a card under **Likely win condition** to read its Oracle text. Select a count to see the matching cards, or open a row under **Other ways to win** to inspect an alternative finish.

**Combos in this deck** shows Commander Spellbook matches with all named pieces present. Expand another match to see its outcome. Select **Combo setup** for the required zones, mana, counters, steps and link to that specific combo.

- **Repeatable damage** means the sequence itself can deal damage repeatedly.
- **Combat combo** gives you repeated attacks or combat damage. Check how the attackers can get through blockers.
- **Needs a finish** means the sequence produces a resource or trigger and you still need a way to win with it. For example, copying a spell can trigger magecraft. Guttersnipe deals damage when you cast an instant or sorcery, so those copies alone won't trigger it.

These are suggestions based on the identified cards, commander interactions and locally cached combos. They can miss unusual interactions or depend on a particular board state. They leave your saved strategy, scores and bracket unchanged.

### Test 500 opening hands

For a Commander deck, open **Deck Analysis → Mana & draws** from Commander Decks or Deck Builder. **Opening consistency** and **Mana by turn** share a set of 500 simulated starts. Builder includes unsaved main deck edits. Commanders stay in the command zone.

- **Opening consistency** shows how often you would mulligan. The default looks for two to four lands. A hand that misses gets one free redraw. Select **Looking for 2–4 lands** to change the land range, require mana colors, or look for a low-cost play or ramp. Changing requirements reuses the same shuffles. **Run 500 starts** shuffles again.
- **Mana by turn** shows games that met your requirements before or after the free redraw. Select a turn to see lands played, missed land drops in red, and how often you could pay for your commander. **Mana Starved** separates too little mana from the wrong colors. With two commanders, select either name to check its cost.
- **T1 Play** and **T2 Play** count games where you added to your board on that specific turn. Creatures, mana rocks, other permanents, token makers and commanders can count. Land drops, interaction and draw-only spells are excluded.
- Select a row or bar to inspect examples. Use **See the new hand** to compare a mulligan with the original hand. **Practice hand** opens the displayed seven in the practice simulator.

These estimates use one draw per turn through turn five and one board-building play per turn. A modal card with a land back can fill a land slot or be cast as a spell. Special costs, extra draws, opponents and triggered abilities can change the result. Select the timer for details.

### Try an opening hand

**Maximize analysis** gives the report the full window. On wide screens, **Overview** places the opening seven beside the deck profile, with **Opening plays** and **Mana curve** below.

Select **Expand opening hand** on **Overview** or **Mana & draws** to see larger cards. Commanders appear separately to the right. Select a turn to highlight the land drop and spells, see which sources pay for them, and spot any cast from the command zone marked **(Commander)**. Select a card for a closer look and its Oracle text.

1. Commander practice uses multiplayer rules automatically. You get a free first mulligan and draw on turn one. Other formats keep the game type and **Play** / **Draw** controls. See [Magic rules 103.5 and 103.8](https://magic.wizards.com/en/rules).
2. **Mulligan** reshuffles the whole library and deals seven. After any free mulligan, each mulligan costs one card. Select the cards to put back in the order you want to draw them from the bottom. Select a numbered card again to undo that choice. **Keep** confirms the remaining hand.
3. **Draw next card** puts the turn’s draw in your hand. Starting with a manual move takes any pending turn-one draw first. The **Hand** curve uses only cards currently in hand. Land odds account for the cards on the bottom.
4. **Play T1** applies the suggested plays for turn one. **Play & draw** applies the current suggestion and draws for the next turn in one step. **Pass** skips the suggested plays. Selecting a row under **Opening plays** previews it. Completed turns stay fixed.
5. To play manually, double-click a card in hand or the command zone, or drag it onto **Battlefield**. A manual play takes over the rest of that turn. You can continue playing cards yourself. **Undo** reverses the last action, including a combined play and draw.
6. **New hand** starts a fresh sample. The left arrow recalls up to 20 previous samples with their zones and remaining library. Press **Esc** to return to Deck Analysis. Closing Deck Analysis clears the practice session.

Lands and permanents move to **Battlefield**. Resolving instants and sorceries go to **Graveyard** on the right. Drag a card there to discard or sacrifice it. Drag a card back to hand, put a permanent from the graveyard onto the battlefield, or move your commander back to the command zone. A single click opens the card and its available moves.

Use **Draw 1** for an extra draw this turn and **Mill 1** to move the top card of the library into the graveyard. Resolve other effects manually. Manual moves leave mana costs and timing to you. Suggestions cover the first five turns, common tapped lands, mana rocks, mana creatures and some filters. Double-faced cards use their front face.

### Compare bracket guidance

Open **Power & bracket → Bracket evidence → Compare rules**. The comparison uses the same list for the [February](https://magic.wizards.com/en/news/announcements/commander-brackets-beta-update-february-9-2026) and [December](https://magic.wizards.com/en/news/announcements/commander-brackets-beta-update-december-14-2026) editions. It shows Game Changers added or removed, Permanent Fast Mana, limits exceeded and changes in expected game pace. The two editions remain reproducible even if the local Game Changer catalog changes.

Inspect the matching Oracle text for extra turns and possible mass land denial. Conditional effects, recurring spells and a player's intentions matter. These are prompts for discussing a game. Your provider rating and personal override stay separate.

While Deckadence is running it checks Wizards’ public format and announcements pages in the background, normally once per day. The check sends no deck information. A changed page or a new Commander announcement links to Wizards for review. Verified rules stay in effect until a new edition is added.

### Try changes in Bracket Lab

In **Deck Analysis → Bracket Lab**, choose a target from B1 to B5. The preview starts at B3. Compare the original counts with the preview, then choose a row to inspect cards, Oracle text or two-card combo setups. **Over limit** flags a count above the target’s cap. **Review** asks you to consider the setup and how you plan to play.

Choose **Exclude** beside a card or search for it under **What if?**. Commanders stay in the command zone. A combo stays in the preview while at least one copy of each piece remains. Use **Restore** for a card or **Reset all** to undo every exclusion.

The preview lasts until you close Deck Analysis. It leaves the deck, provider scores and bracket override unchanged. **Select in Deck Builder** highlights the excluded copies when their printings are available. You can then use the Builder’s usual controls to move them to the sideboard.

### Read a combo

Open **Power & bracket → Combo pieces**. Choose a match to see the starting zones, mana, setup, results and steps from Commander Spellbook. Where Deckadence recognizes a related trigger, you can read the ability from your deck alongside the result. In **Combo setup**, select **Open on Commander Spellbook** to go straight to that combo.

A match means the deck contains all named pieces in the required quantities, including any required commander. You may still need another spell, counters or a specific board state. Check **Other requirements** for special conditions such as interchangeable pieces or a different commander. **One card short** shows in-color combinations missing one copy. Each group requires at least two distinct identified pieces and can show up to 150 entries.

**Self-contained pair** means the listed setup uses one copy of each of two named pieces without an extra requirement, apart from attaching one piece to the other. Mana and timing still matter. Pairs with an opponent condition or additional setup have separate labels. Multiple sequences with the same pair count once in Bracket evidence.

These findings are independent of the scoring provider. When a provider reports a higher bracket due to restrictions, Deckadence shows the reported reason if available. A combo match alone cannot establish what the provider flagged or whether the deck was built to use that combo.

The app refreshes public reference data in the background. Deck Analysis checks the deck locally. With no cached data yet, it uses narrower Oracle text checks for roles and marks combo data unavailable. Reopen analysis after the download finishes. If a refresh fails, the previous catalogs stay available.

## Save and refresh a deck list

Choose **New list**, enter a name, and optionally paste a public Moxfield profile URL in the format `https://moxfield.com/users/ExamplePlayer`. Switch lists above the search box. Each list has its own saved membership and import sources. Filtering, printing and random draws use the open list.

**Bulk Import** adds a profile to the selected destination. **Refresh list** reads its linked profiles again. You can also open **Import Deck** and choose a destination for a single Moxfield deck or pasted text list. Keep the page open while importing. Progress is saved deck by deck, so you can stop and retry.

- Deckadence matches Moxfield decks by public ID, even after a rename. Pasted decks match previously pasted entries by deck name. New decks are added. Unchanged sources leave local edits intact.
- A changed import replaces the matching deck's cards and updates its name, date and report while retaining the Deck Builder record and custom strategy notes. A previously linked, unfiled deck can be adopted into a list. A missing source deck is left in place.
- Check decks and use **Add to list** or **Remove from list** to manage membership. Use the gear to rename the list, unlink a profile, or delete the list. Removing an entry or deleting a list keeps the underlying decks in Deck Builder.

### Set a list’s default scoring provider

Open the gear beside **Refresh list**, choose **Default scoring** and select **Save**. You can also choose a default when creating a list. Deckadence applies it immediately and whenever the list opens. The buttons above the library let you compare other scores temporarily. **Browser preference** restores the previous behavior for that list.

## Sync one linked deck

Select **Moxfield ↗** beside **Score details** to open a linked deck in a new tab. This leaves the saved deck unchanged.

Click the circular arrows at the end of a linked deck’s row or **Sync from Moxfield** below its report card. Deck Builder also has a sync button beside the Moxfield link. Each uses the saved deck ID and downloads only that public deck, even after a rename. There is no need to paste a URL again.

When the source changes, the sync replaces the local deck name, main deck and sideboard. It keeps the same Deck Builder record, list memberships and custom strategy notes. Changes to the scored cards trigger a lookup with the selected provider. If the source is unchanged, local edits stay intact. If the download fails or cards cannot be resolved, the saved deck stays intact.

## Import details

- The importer reads every public results page. It cannot discover private or unlisted decks from a profile.
- Deck Builder matches printings against the local card database. It imports commanders, partners, main deck, sideboard and companions. Tokens and maybeboards are excluded. If a card is missing, the import reports that deck as failed and continues. Refresh the local card data and retry the profile.
- Other formats are available under **Manage**. Moxfield formats without a corresponding Deck Builder format use Eternal and retain their original format in the source link record.
- For a single deck, use **Import Deck** to enter a Moxfield deck link or choose **Paste a list** to paste or open a text file. Specify the commander separately or include a Commander section above a Deck section.

## Reports and privacy

**Deckadence** is the default scorer and appears first. To use **ArcMind** or **EDHPowerLevel**, open **Config → Advanced → Card Scoring**, enable the services you want and choose **Save Settings**. Reopen Commander Decks or Deck Builder to see the choices. **ScryCheck** appears only with a configured key.

Choose a scorer above the library, in Print Studio or beside the crown in Deck Builder. The browser remembers your choice for lists without a saved default. A list whose scorer is disabled opens with Deckadence. Its saved reports are kept. The active provider supplies the power and automatic bracket. **Score details** compares saved ratings for the same deck version. A dash means there is no verified score from that provider.

Opening a list or switching providers in the library queues complete 100-card decks from the open list. **All Commander decks** covers the whole library, including decks hidden by filters. Opening a single report from Deck Builder requests that deck only. Imports and edits also request reports automatically. Deckadence calculates scores on this device using the local catalog. External providers receive commanders, main deck card names and quantities. Deck names, profile links, sideboards and strategy notes stay local. Portraits use the commander printing's Scryfall ID and are cached locally.

- **Deckadence** is an experimental offline estimate. It uses [ArcMind’s published weights](https://arcmind.cards/) for speed (34%), consistency (28%), interaction (19%) and win conditions (19%). The local formulas and final scale were fitted to 29 saved reports. Resilience describes protection and recovery separately. The local result needs a complete deck and the local card and combo indexes. **Power & bracket → How power is calculated** shows the arithmetic for the current cards, including unsaved Builder edits.
  - Select a rating and **See cards** to inspect individual roles, global EDHREC rank, mana cost adjustments and matches to the commander's abilities. The arrow between two weights shows the effect of a match. Expand **How this rating adds up** for actual point contributions.
  - Use the link to EDHREC and select the relevant tag to examine [Inclusion](https://edhrec.com/faq) and [Lift](https://edhrec.com/articles/from-synergy-to-lift-the-math-behind-edhrecs-new-era) for that strategy. These statistics are separate from global EDHREC rank. The scorer runs locally without fetching those live figures. A match with the commander's rules can offset a low rank. Missing ranks contribute a neutral weight.
  - Treat estimated access by turn seven as a mana and draw check. Actual winning turns also depend on sequencing, timing restrictions, blockers and opponents' answers.
- [EDHPowerLevel](https://edhpowerlevel.com/button/) provides efficiency, score out of 1,000, tipping point and average playability. Deckadence checks the returned card quantities and commanders.
- [ArcMind](https://arcmind.cards/mtg-bracket-calculator) provides speed, consistency, interaction, resilience and win condition ratings out of 10. The final bracket may differ from the score-based bracket. **Score details** shows both and the restrictions bracket when available. Deckadence checks the card table, commander and returned list. [ArcMind stores analysis results](https://arcmind.cards/privacy).
- [ScryCheck](https://scrycheck.com/docs/api) provides velocity, consistency, interaction, efficiency and lethality out of 100. **Score details** also shows the reported confidence interval, win speed, bracket explanation and link to the analysis when available. Deckadence checks commander names, distinct card and slot counts, completeness and import warnings.

### Check why a deck received its bracket

For **Deckadence**, see **Power & bracket** for the cards that set the final bracket. For other providers, use the provider link beside **Score details** to open the selected deck’s analysis in a new tab. Deckadence also shows the provider’s explanation in **Score details** when available. For older reports, refresh that deck to collect the additional information.

- **ArcMind** opens the saved analysis. For reports without a saved link, Deckadence requests a fresh analysis for that deck. Select a lower bracket on ArcMind to see the rules and cards it flags. When the restrictions bracket is higher than the power bracket, Deckadence shows the flags from the power bracket.
- **EDHPowerLevel** runs the current commander and main deck through its public calculator. The URL includes the list and may appear in browser history. Open **Your Bracket Details** to compare its minimum and recommended brackets.
- **ScryCheck** opens the analysis link returned by the API.

Each provider supplies its own power level and final bracket. Changes to commanders or main deck cards invalidate all saved ratings for that deck. On opening a list or deck, Deckadence checks EDHPowerLevel and ScryCheck results older than a day or ArcMind results older than a week, depending on the active provider. ArcMind lookups run at least ten seconds apart. ScryCheck uses its saved deck hash for routine checks. A failed refresh keeps the last verified score for the same list. Use **Score details** to retry or request an updated rating.

### Tag a report card

Select a deck and choose **Strategy & tag** under the report card. Type any label up to 40 characters, or pick a suggestion such as **Upgraded**, **Precon** or a tag you’ve used before. Choose **Save changes**. Clear the field and save to remove the tag.

Each deck has one optional tag. It appears in the upper left of report and draw cards, including printed copies. You can search for it in Commander Decks. Tags stay local, survive Moxfield sync and apply wherever that deck appears.

The same editor lets you change the strategy and game plan. The printed date is the last deck revision in local time. Editing only the tag, switching providers or updating scores leaves it unchanged.

### Deck notes and bracket overrides

Click the sticky note on a deck row or in the Report Card header. Use **Deck notes** for reminders and possible card swaps. The icon turns gold when a note is saved. Notes stay in Deckadence and are excluded from scoring requests and printouts.

Choose **Bracket override** to set a bracket from 1 to 5, then **Save changes**. A pencil marks the bracket in the library. Sorting, filters, Deck Builder, random draws and printouts use your bracket. Report and draw cards show **Override** to the right of the date. **Score details** still shows each provider’s original result. Choose **Automatic** to use the selected provider’s bracket again.

Notes and overrides belong to the saved deck. They survive Moxfield syncs and provider changes without changing the printed deck date. Separate copies can have different notes and overrides.

The source installation needs the packages in `requirements.txt` and an installed Microsoft Edge, Chrome or Playwright Chromium browser. If none is available, run `python -m playwright install chromium` in the project environment.

### Enable ScryCheck

On the computer running Deckadence, open **Config → Advanced → Card Scoring**, or use the gear in **Commander Decks → Scoring API key**. Paste your [ScryCheck partner API key](https://scrycheck.com/docs/api) and select **Save key**. This enables the option for all lists. Saving checks the key format locally. ScryCheck verifies access on the first lookup.

**[ScryCheck can publish submitted decklists](https://scrycheck.com/terms).** Saving a key leaves the scorer unchanged. Choosing ScryCheck starts automatic scoring of eligible decks.

**Replace key** and **Remove key** work in either location. Removing the key hides ScryCheck and clears list defaults that used it. Saved scores stay in the database. Deckadence uses the operating system credential store for the current user and installation. The key stays out of exported settings and deck backups. A server configured with `SCRYCHECK_API_KEY` uses that value and disables key editing in Settings.

## Game night and printing

Filter by name, commander, tag, colors, strategy or bracket. Check the rows you want to use. **Random Draw** draws without repeats from the selection, or from all filtered rows when nothing is checked.

**Print Decks** opens Print Studio for the current deck, selected rows, filtered results or the whole list. Use **Report Cards** for the full breakdown, **Draw Cards** for simpler faces, or **Matching Backs** to print separate identical backs. The **Deck Roster** is a separate Letter or A4 handout.

Select **Print / Export**. Use **Settings** in the shared print dialog to choose your usual card template, backs, resolution, guides and cutter registration. Choose **Print to PDF** to see progress, then **Open PDF** or **Download PDF**. Print at **Actual size (100%)**.

Report cards, draw cards and matching backs have **63 × 88 mm** trim and **3 mm of artwork beyond every edge**. Deckadence processes each 69 × 94 mm source through the same full-bleed card workflow as other cards. The print template controls the final trim, bleed allowance and cut positions. The preview shows the trimmed cards.
