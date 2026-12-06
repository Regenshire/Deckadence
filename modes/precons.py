"""Expose exact precon decklists through the simulator's fixed-sheet contract."""
import json
from contextlib import closing

from db.database import get_db_connection
from db.card_finishes import card_promo_types
from db.precons import PREFIX, SECTIONS, ensure_schema


def identity(row):
    return {'set_code': row['set_code'], 'booster_name': PREFIX + row['id'],
            'product_kind': 'precon', 'product_id': row['id'], 'set_name': row['name'],
            'expansion_name': row['set_name'], 'label': row['deck_type'],
            'release_date': row['release_date']}


def catalog(conn):
    ensure_schema(conn)
    return [identity(row) for row in conn.execute('SELECT * FROM simulator_precons ORDER BY release_date DESC,name')]


def load(code, booster_name):
    with closing(get_db_connection()) as conn:
        ensure_schema(conn)
        row = conn.execute('SELECT * FROM simulator_precons WHERE id=? AND set_code=?',
                           (booster_name.removeprefix(PREFIX), code)).fetchone()
        if not row:
            raise ValueError('This precon is no longer in the catalog. Refresh the card database.')
        if row['unavailable_reason']:
            raise ValueError(row['unavailable_reason'])
        product, sheets = identity(row), {}
        for section, entries in json.loads(row['contents_json']).items():
            for entry in entries:
                found = conn.execute('SELECT * FROM chaos_cards WHERE card_uuid=?', (entry['uuid'],)).fetchone()
                if not found:
                    raise ValueError('An exact printing in this precon is missing. Refresh the card database before opening it.')
                card = dict(found)
                card['promo_types'] = card_promo_types(card)
                card['colors'] = json.loads(card.get('colors_json') or '[]')
                card['card_weight'] = entry['count']
                finish = entry['finish']
                name = SECTIONS[section] + {'normal': '', 'foil': ' · Foil', 'etched': ' · Etched foil'}[finish]
                sheet = sheets.setdefault(name, {'sheet_name': name, 'sheet_is_foil': int(finish != 'normal'),
                                                  'finish_type': finish, 'fixed': True, 'cards': []})
                # Repeated rows (e.g. basic lands) are quantities, not draw odds.
                existing = next((c for c in sheet['cards'] if c['card_uuid'] == card['card_uuid']), None)
                if existing:
                    existing['card_weight'] += entry['count']
                else:
                    sheet['cards'].append(card)
    contents = {name: sum(c['card_weight'] for c in sheet['cards']) for name, sheet in sheets.items()}
    if not contents:
        raise ValueError('This precon has no imported decklist. Refresh the card database.')
    product.update(sheets=sheets, variants=[{'booster_index': 0, 'booster_weight': 1, 'contents': contents}], boxes=[])
    return product
