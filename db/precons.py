"""Import physical preconstructed decklists from the existing AllPrintings data."""
import json
import logging
import os
from contextlib import closing
from uuid import NAMESPACE_URL, uuid5

from db.database import get_db_connection
from paths import ALL_PRINTINGS_PATH

PREFIX = 'precon-'
DECK_TYPES = {
    'Commander Deck', 'Theme Deck', 'Intro Pack', 'Duel Deck', 'Planeswalker Deck',
    'World Championship Deck', 'Event Deck', 'Challenger Deck', 'Starter Deck',
    'Game Night Deck', 'Starter Kit', 'Planechase Deck', 'Guild Kit', 'Clash Pack',
    'Archenemy Deck', 'Pro Tour Deck', 'Pioneer Challenger Deck', 'Brawl Deck',
    'Spellslinger Starter Kit', 'Premium Deck', 'Modern Event Deck', 'Dandan Deck',
    'Arena Starter Kit', 'Welcome Deck',
}
SECTIONS = {'commander': 'Commander', 'mainBoard': 'Main deck', 'sideBoard': 'Sideboard',
            'planes': 'Planes', 'schemes': 'Schemes'}
SOURCE_KEY = 'simulator_precons_source'


def ensure_schema(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS simulator_precons (
        id TEXT PRIMARY KEY, set_code TEXT NOT NULL, name TEXT NOT NULL,
        set_name TEXT NOT NULL, deck_type TEXT NOT NULL, release_date TEXT NOT NULL,
        contents_json TEXT NOT NULL, unavailable_reason TEXT NOT NULL
    )''')


def source_version():
    stat = os.stat(ALL_PRINTINGS_PATH)
    return f'1:{stat.st_mtime_ns}:{stat.st_size}'


def import_precons(conn, all_sets):
    ensure_schema(conn)
    rows, prices = [], []
    products = {p['uuid']: p for data in all_sets.values() for p in data.get('sealedProduct', [])}
    for code, data in all_sets.items():
        if data.get('isOnlineOnly'):
            continue
        for deck in data.get('decks', []):
            if deck.get('type') not in DECK_TYPES or not deck.get('releaseDate'):
                continue
            uid = str(uuid5(NAMESPACE_URL, f"deckadence:precon:{code.upper()}:{deck['type']}:{deck['name']}"))
            contents, reason = {}, ''
            try:
                for section in SECTIONS:
                    entries = []
                    for card in deck.get(section, []):
                        count = card.get('count')
                        if type(count) is not int or not 1 <= count <= 250 or not card.get('uuid'):
                            raise ValueError('This decklist is incomplete. Refresh the card database.')
                        entries.append({'uuid': card['uuid'], 'count': count,
                                        'finish': 'etched' if card.get('isEtched') else 'foil' if card.get('isFoil') else 'normal'})
                    if entries:
                        contents[section] = entries
                if not contents.get('mainBoard') or sum(c['count'] for entries in contents.values() for c in entries) > 250:
                    raise ValueError('This decklist is incomplete or exceeds the deck size limit.')
            except ValueError as exc:
                reason = str(exc)
            rows.append((uid, code.upper(), deck['name'], data.get('name', code), deck['type'],
                         deck['releaseDate'], json.dumps(contents), reason))
            # Map prices only to an explicitly linked, individual deck product.
            # A deck can also link to cases or multi-deck bundles.
            for product_id in deck.get('sealedProductUuids') or []:
                product = products.get(product_id, {})
                refs = (product.get('contents') or {}).get('deck', [])
                if (product.get('category') != 'deck' or len(refs) != 1
                        or refs[0].get('name') != deck['name']
                        or str(refs[0].get('set', '')).upper() != code.upper()
                        or refs[0].get('count', 1) != 1):
                    continue
                ids = product.get('identifiers') or {}
                prices.append((product_id, code.upper(), PREFIX + uid, 'precon', product['name'],
                               str(ids.get('cardKingdomId') or ''), str(ids.get('tcgplayerProductId') or '')))
    conn.execute('DELETE FROM simulator_precons')
    conn.executemany('INSERT INTO simulator_precons VALUES (?,?,?,?,?,?,?,?)', rows)
    conn.execute("DELETE FROM simulator_sealed_products WHERE category='precon'")
    conn.executemany('INSERT OR REPLACE INTO simulator_sealed_products VALUES (?,?,?,?,?,?,?)', prices)
    return len(rows)


def backfill_precons():
    """Upgrade precons and misc products together from one local download read."""
    from db.pack_simulator import ensure_simulator_schema
    from db.misc_products import SOURCE_KEY as MISC_SOURCE_KEY, import_products
    try:
        version = source_version()
        with closing(get_db_connection()) as conn:
            ensure_simulator_schema(conn)
            previous = conn.execute('SELECT metadata_value FROM import_metadata WHERE metadata_key=?',
                                    (SOURCE_KEY,)).fetchone()
            misc_previous = conn.execute('SELECT metadata_value FROM import_metadata WHERE metadata_key=?',
                                         (MISC_SOURCE_KEY,)).fetchone()
            precons_current = previous and previous[0] == version
            misc_current = misc_previous and misc_previous[0] == version
            if precons_current and misc_current:
                return 0
        with open(ALL_PRINTINGS_PATH, encoding='utf-8') as source:
            all_sets = json.load(source).get('data')
        if not isinstance(all_sets, dict) or not all_sets:
            raise ValueError('AllPrintings.json has no set data')
        with closing(get_db_connection()) as conn, conn:
            count = 0 if precons_current else import_precons(conn, all_sets)
            if not misc_current:
                import_products(conn, all_sets)
            conn.execute('INSERT OR REPLACE INTO import_metadata (metadata_key,metadata_value) VALUES (?,?)',
                         (SOURCE_KEY, version))
            conn.execute('INSERT OR REPLACE INTO import_metadata (metadata_key,metadata_value) VALUES (?,?)',
                         (MISC_SOURCE_KEY, version))
        return count
    except FileNotFoundError:
        return 0  # Fresh installs populate decks during their first card import.
    except (OSError, ValueError):
        logging.getLogger(__name__).exception('Could not import precons and misc products from the local card download')
        return 0
