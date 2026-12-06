# *** SEALED PRODUCTS - Read Product Contents ***
import re


class SealedRecipeCatalog:
    def __init__(self, all_sets):
        self.sets = all_sets
        self.products = {p['uuid']: p for data in all_sets.values()
                         for p in data.get('sealedProduct', []) if p.get('uuid')}

    @staticmethod
    def count(value):
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 100:
            raise ValueError('The published product quantity is unsupported.')
        return value

    def resolve(self, product, seen=(), *, include_fixed=False):
        uid = product.get('uuid')
        if not uid or uid in seen or len(seen) > 5:
            raise ValueError('The published product contents are incomplete.')
        contents = product.get('contents') or {}
        if any(value for key, value in contents.items() if key not in {'pack', 'sealed', 'card', 'deck', 'other'}):
            raise ValueError('Some published contents cannot yet be simulated.')
        packs = []
        if include_fixed:
            for extra in contents.get('other', []):
                name = extra.get('name', '').lower()
                if (re.search(r'\b(lands?|boosters?|decks?)\b', name)
                        and not re.search(r'\b(box|boxes|tokens?|sleeves?|guide|booklet|reference|list|playmats?|spindowns?|counters?)\b', name)):
                    raise ValueError('Some included cards have no published card list.')
            from db.precons import SECTIONS
            for ref in contents.get('deck', []):
                code = str(ref.get('set', '')).upper()
                decks = [d for d in self.sets.get(code, {}).get('decks', []) if d.get('name') == ref.get('name')]
                if len(decks) != 1:
                    raise ValueError('An exact decklist for this product is missing or ambiguous.')
                cards = [self.fixed_card(c, deck=True) for section in SECTIONS for c in decks[0].get(section, [])]
                if not cards:
                    raise ValueError('An included decklist is empty.')
                packs.append({'set_code': code, 'booster_name': 'included-cards', 'label': ref['name'],
                              'count': self.count(ref.get('count', 1)), 'cards': cards})
            if contents.get('card'):
                packs.append({'set_code': str(product.get('setCode', '')).upper(),
                              'booster_name': 'included-cards', 'label': 'Included cards', 'count': 1,
                              'cards': [self.fixed_card(c) for c in contents['card']]})
        for pack in contents.get('pack', []):
            code, booster = str(pack.get('set', '')).upper(), pack.get('code')
            if booster not in self.sets.get(code, {}).get('booster', {}):
                raise ValueError('A required booster definition is missing.')
            packs.append({'set_code': code, 'booster_name': booster,
                          'count': self.count(pack.get('count', 1))})
        for child in contents.get('sealed', []):
            nested, _ = self.resolve(self.products.get(child.get('uuid'), {}), (*seen, uid), include_fixed=include_fixed)
            count = self.count(child.get('count', 1))
            packs.extend({**p, 'count': self.count(p['count'] * count)} for p in nested)
        # Existing box/bundle openings remain booster-only. Misc products opt in
        # to exact decks and fixed cards; tokens and accessories are not cards.
        if not packs or sum(p['count'] for p in packs) > 100:
            raise ValueError('The published contents are missing or exceed the opening limit.')
        if sum(p['count'] * sum(c['count'] for c in p.get('cards', [])) for p in packs) > 3000:
            raise ValueError('The published card collection exceeds the opening limit.')
        return packs, []

    @staticmethod
    def fixed_card(card, *, deck=False):
        count = card.get('count', 1)
        if type(count) is not int or not 1 <= count <= 3000 or not card.get('uuid'):
            raise ValueError('An included card has no exact printing or quantity.')
        if deck:
            finish = 'etched' if card.get('isEtched') else 'foil' if card.get('isFoil') else 'normal'
        else:
            finishes = card.get('finishes') or ['etched' if card.get('etched') else 'foil' if card.get('foil') else 'nonfoil']
            if len(finishes) != 1 or finishes[0] not in {'nonfoil', 'foil', 'etched'}:
                raise ValueError('An included card has an ambiguous finish.')
            finish = 'normal' if finishes[0] == 'nonfoil' else finishes[0]
        return {'uuid': card['uuid'], 'count': count, 'finish': finish}
