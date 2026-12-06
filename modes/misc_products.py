"""Open each misc product as one collection, including its randomized boosters."""
import json
from contextlib import closing

from db.database import get_db_connection
from db.misc_products import PREFIX, ensure_schema


def identity(row):
    return {'set_code': row['set_code'], 'booster_name': PREFIX + row['id'],
            'product_kind': 'misc', 'product_id': row['id'], 'set_name': row['name'],
            'expansion_name': row['set_name'], 'label': 'Misc Product', 'release_date': row['release_date']}


def catalog(conn):
    ensure_schema(conn)
    return [identity(row) for row in conn.execute('SELECT * FROM simulator_misc_products ORDER BY release_date DESC,name')]


def load(code, booster_name):
    from modes.pack_simulator import load_product, open_included_cards, describe_product
    with closing(get_db_connection()) as conn:
        ensure_schema(conn)
        row = conn.execute('SELECT * FROM simulator_misc_products WHERE id=? AND set_code=?',
                           (booster_name.removeprefix(PREFIX), code)).fetchone()
    if not row:
        raise ValueError('This product is no longer in the catalog. Refresh the card database.')
    product = identity(row)
    product.update(components=[], sheets={}, slots=[], boxes=[], min_cards=0, max_cards=0)
    fixed_count, booster_count = 0, 0
    for index, item in enumerate(json.loads(row['recipe_json'])):
        count = item['count']
        if 'cards' in item:
            sheets = {}
            for card in open_included_cards(item)['cards']:
                finish = card['finish_type']
                sheet = sheets.setdefault(finish, {'sheet_name': finish, 'sheet_is_foil': int(finish != 'normal'),
                                                   'finish_type': finish, 'fixed': True, 'cards': {}})
                entry = sheet['cards'].setdefault(card['card_uuid'], {**card, 'card_weight': 0})
                entry['card_weight'] += count
            for sheet in sheets.values():
                sheet['cards'] = list(sheet['cards'].values())
            contents = {key: sum(c['card_weight'] for c in sheet['cards']) for key, sheet in sheets.items()}
            component = {'set_code': item['set_code'], 'booster_name': 'included-cards',
                         'set_name': item['label'], 'label': 'Fixed cards', 'release_date': product['release_date'],
                         'product_kind': 'precon', 'sheets': sheets, 'boxes': [],
                         'variants': [{'booster_index': 0, 'booster_weight': 1, 'contents': contents}]}
            fixed_count += sum(contents.values())
            count = 1  # Fixed quantities are already multiplied in their sheets.
            label = item['label']
        else:
            component = load_product(item['set_code'], item['booster_name'])
            booster_count += count
            label = f"{count} × {component['set_name']} · {component['label']}"
        detail = describe_product(component)
        product['min_cards'] += detail['min_cards'] * count
        product['max_cards'] += detail['max_cards'] * count
        names = {}
        for slot in detail['slots']:
            name = f"{index}:{slot['name']}"
            names[slot['name']] = name
            sheet = component['sheets'][slot['name']]
            product['sheets'][name] = {**sheet, 'sheet_name': name}
            finish_label = {'normal': 'Nonfoil', 'foil': 'Foil', 'etched': 'Etched foil'}
            slot_label = finish_label[slot['name']] if 'cards' in item else slot['label']
            product['slots'].append({**slot, 'name': name, 'label': f'{label} · {slot_label}',
                                     'min': slot['min'] * count, 'max': slot['max'] * count,
                                     'note': 'Fixed contents' if 'cards' in item else f'{count} booster(s) · Randomized cards'})
        product['components'].append({'product': component, 'count': count, 'names': names})
    if not product['max_cards'] or product['max_cards'] > 3000:
        raise ValueError('This product is empty or exceeds the opening limit.')
    summary = []
    if fixed_count:
        summary.append(f'{fixed_count} fixed cards')
    if booster_count:
        summary.append(f'{booster_count} booster' + ('s' if booster_count != 1 else ''))
    product['contents_summary'] = ' + '.join(summary)
    return product


def describe(product):
    return {key: product[key] for key in ('set_code', 'booster_name', 'set_name', 'label', 'release_date',
            'product_kind', 'product_id', 'expansion_name', 'slots', 'boxes', 'min_cards', 'max_cards', 'contents_summary')}


def open_collection(product):
    from modes.pack_simulator import open_product
    cards = []
    for component in product['components']:
        for _ in range(component['count']):
            for card in open_product(component['product'])['cards']:
                cards.append({**card, 'sheet_name': component['names'][card['sheet_name']]})
    return {'set_code': product['set_code'], 'booster_name': product['booster_name'], 'product_kind': 'misc',
            'name': product['set_name'], 'cards': cards, 'variant_index': None}
