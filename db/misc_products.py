"""Import openable collections, beginner boxes, and other multi-part products."""
import json
import re

from db.sealed_recipes import SealedRecipeCatalog

PREFIX = 'misc-'
SOURCE_KEY = 'simulator_misc_products_source'


def ensure_schema(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS simulator_misc_products (
        id TEXT PRIMARY KEY, set_code TEXT NOT NULL, name TEXT NOT NULL,
        set_name TEXT NOT NULL, release_date TEXT NOT NULL, recipe_json TEXT NOT NULL
    )''')


def import_products(conn, all_sets):
    ensure_schema(conn)
    recipes, rows, prices = SealedRecipeCatalog(all_sets), [], []
    for code, data in all_sets.items():
        if data.get('isOnlineOnly'):
            continue
        for product in data.get('sealedProduct', []):
            if (product.get('category') not in {'box_set', 'multiple_decks'}
                    or product.get('subtype') in {'mtgo_redemption', 'secret_lair', 'secret_lair_bundle'}
                    or re.search(r'\b(case|display)\b', product.get('name', ''), re.I)):
                continue
            try:
                recipe, _ = recipes.resolve(product, include_fixed=True)
            except ValueError:
                # Never offer a partial collection when its contents cannot be resolved.
                continue
            uid = product['uuid']
            rows.append((uid, code.upper(), product['name'], data.get('name', code),
                         product.get('releaseDate') or data.get('releaseDate', ''), json.dumps(recipe)))
            ids = product.get('identifiers') or {}
            prices.append((uid, code.upper(), PREFIX + uid, 'misc', product['name'],
                           str(ids.get('cardKingdomId') or ''), str(ids.get('tcgplayerProductId') or '')))
    conn.execute('DELETE FROM simulator_misc_products')
    conn.executemany('INSERT INTO simulator_misc_products VALUES (?,?,?,?,?,?)', rows)
    conn.execute("DELETE FROM simulator_sealed_products WHERE category='misc'")
    conn.executemany('INSERT OR REPLACE INTO simulator_sealed_products VALUES (?,?,?,?,?,?,?)', prices)
    return len(rows)
