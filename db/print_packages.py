"""Small, saved print jobs. These tables are independent of packs and campaigns."""
import json
from contextlib import closing
from datetime import datetime, timezone

from db.database import (get_db_connection, ensure_column_exists, ensure_isolation_storage_schema,
                         isolation_operation, IsolationStorage, clone_alternate_image_scope)


def ensure_schema(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS print_packages (
        package_id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS print_package_cards (
        print_package_card_id INTEGER PRIMARY KEY AUTOINCREMENT,
        package_id INTEGER NOT NULL REFERENCES print_packages(package_id),
        card_order INTEGER NOT NULL, card_uuid TEXT NOT NULL, card_json TEXT NOT NULL,
        sheet_is_foil INTEGER NOT NULL DEFAULT 0, foil_type TEXT NOT NULL DEFAULT '')''')
    conn.execute('CREATE INDEX IF NOT EXISTS print_package_cards_package ON print_package_cards(package_id, card_order)')
    conn.execute('''CREATE TABLE IF NOT EXISTS print_package_history (
        history_id INTEGER PRIMARY KEY AUTOINCREMENT, package_id INTEGER NOT NULL,
        created_at TEXT NOT NULL, message TEXT NOT NULL)''')
    ensure_column_exists(conn.cursor(), 'print_packages', 'alternate_image_scope_id', 'TEXT')
    ensure_isolation_storage_schema(conn)


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _require(conn, package_id):
    row = conn.execute('SELECT * FROM print_packages WHERE package_id=?', (package_id,)).fetchone()
    if not row:
        raise LookupError('Custom print run not found.')
    return dict(row)


def _record(conn, package_id, message):
    now = _now()
    conn.execute('UPDATE print_packages SET updated_at=? WHERE package_id=?', (now, package_id))
    conn.execute('INSERT INTO print_package_history(package_id,created_at,message) VALUES (?,?,?)',
                 (package_id, now, message))


def _name(value):
    value = str(value or '').strip()
    if not value or len(value) > 160:
        raise ValueError('Enter a print run name between 1 and 160 characters.')
    return value


def _card(conn, card_uuid):
    row = conn.execute('SELECT * FROM chaos_cards WHERE card_uuid=?', (card_uuid,)).fetchone()
    if not row:
        raise ValueError('Choose a card from the card library.')
    row = dict(row)
    return {key: row.get(key) for key in ('card_uuid', 'card_name', 'set_code', 'collector_number',
            'rarity', 'type_line', 'image_url', 'scryfall_id', 'mana_cost', 'mana_value', 'is_dual_faced')}


def list_packages():
    with closing(get_db_connection()) as conn:
        ensure_schema(conn)
        return [dict(r) for r in conn.execute('''SELECT p.*, COUNT(c.print_package_card_id) AS total_cards
            FROM print_packages p LEFT JOIN print_package_cards c ON c.package_id=p.package_id
            GROUP BY p.package_id ORDER BY p.updated_at DESC, p.package_id DESC''')]


def get_package(package_id):
    with closing(get_db_connection()) as conn:
        ensure_schema(conn)
        package = _require(conn, package_id)
        cards = []
        for row in conn.execute('SELECT * FROM print_package_cards WHERE package_id=? ORDER BY card_order, print_package_card_id', (package_id,)):
            card = json.loads(row['card_json'])
            card.update(print_package_card_id=row['print_package_card_id'], card_order=row['card_order'],
                        sheet_is_foil=row['sheet_is_foil'], foil_type=row['foil_type'],
                        finish_type='foil' if row['sheet_is_foil'] else 'normal',
                        image_scope_id=package['alternate_image_scope_id'])
            cards.append(card)
        # Keep physical copies for printing/export, and one editable tile per
        # printing/finish. Existing packages need no lossy conversion.
        groups = {}
        for card in cards:
            key = (card['card_uuid'], card['sheet_is_foil'], card['foil_type'])
            if key not in groups:
                groups[key] = dict(card, quantity=0)
            groups[key]['quantity'] += 1
        package.update(cards=cards, total_cards=len(cards), history=[dict(r) for r in conn.execute(
            'SELECT created_at,message FROM print_package_history WHERE package_id=? ORDER BY history_id DESC LIMIT 100', (package_id,))])
        package['card_groups'] = list(groups.values())
        return package


@isolation_operation
def create_package(name, entries=None):
    name = _name(name)
    with closing(get_db_connection()) as conn, conn:
        ensure_schema(conn)
        now = _now()
        package_id = conn.execute('INSERT INTO print_packages(name,created_at,updated_at) VALUES (?,?,?)',
                                  (name, now, now)).lastrowid
        _record(conn, package_id, 'Created custom print run.')
        if entries is not None:
            _add_cards(conn, package_id, entries)
        return package_id


@isolation_operation
def copy_package(package_id):
    """Copy a saved run and its artwork choices in one transaction."""
    with closing(get_db_connection()) as conn, conn:
        ensure_schema(conn)
        conn.execute('BEGIN IMMEDIATE')
        source = _require(conn, package_id)
        number = 1
        while True:
            suffix = ' (copy)' if number == 1 else f' (copy {number})'
            name = source['name'][:160-len(suffix)].rstrip() + suffix
            if not conn.execute('SELECT 1 FROM print_packages WHERE name=?', (name,)).fetchone():
                break
            number += 1
        scope_id = clone_alternate_image_scope(conn, source['alternate_image_scope_id'])
        now = _now()
        copied_id = conn.execute('''INSERT INTO print_packages
            (name,created_at,updated_at,alternate_image_scope_id) VALUES (?,?,?,?)''',
            (name, now, now, scope_id)).lastrowid
        conn.execute('''INSERT INTO print_package_cards
            (package_id,card_order,card_uuid,card_json,sheet_is_foil,foil_type)
            SELECT ?,card_order,card_uuid,card_json,sheet_is_foil,foil_type
            FROM print_package_cards WHERE package_id=? ORDER BY card_order,print_package_card_id''',
            (copied_id, package_id))
        _record(conn, copied_id, 'Copied from ' + source['name'] + '.')
        return copied_id


def rename_package(package_id, name):
    name = _name(name)
    with closing(get_db_connection()) as conn, conn:
        ensure_schema(conn)
        _require(conn, package_id)
        conn.execute('UPDATE print_packages SET name=? WHERE package_id=?', (name, package_id))
        _record(conn, package_id, 'Renamed to ' + name + '.')


@isolation_operation
def delete_package(package_id):
    with closing(get_db_connection()) as conn, conn:
        ensure_schema(conn)
        _require(conn, package_id)
        conn.execute('DELETE FROM print_package_cards WHERE package_id=?', (package_id,))
        conn.execute('DELETE FROM print_package_history WHERE package_id=?', (package_id,))
        conn.execute('DELETE FROM print_packages WHERE package_id=?', (package_id,))
    IsolationStorage.collect(scan=True)


@isolation_operation
def add_cards(package_id, entries):
    """Insert quantities together; an invalid printing rolls back the whole import."""
    if not entries:
        raise ValueError('Choose at least one card to add.')
    with closing(get_db_connection()) as conn, conn:
        ensure_schema(conn)
        conn.execute('BEGIN IMMEDIATE')
        _require(conn, package_id)
        return _add_cards(conn, package_id, entries)


def _add_cards(conn, package_id, entries):
    count = 0
    order = conn.execute('SELECT COALESCE(MAX(card_order),0) FROM print_package_cards WHERE package_id=?', (package_id,)).fetchone()[0]
    for entry in entries:
        quantity = entry.get('quantity', 1)
        if type(quantity) is not int or not 1 <= quantity <= 10000 or count + quantity > 10000:
            raise ValueError('Import between 1 and 10,000 cards at a time.')
        card = _card(conn, str(entry.get('card_uuid') or ''))
        foil = entry.get('is_foil') is True
        conn.executemany('''INSERT INTO print_package_cards
            (package_id,card_order,card_uuid,card_json,sheet_is_foil,foil_type) VALUES (?,?,?,?,?,?)''',
            [(package_id, order+i+1, card['card_uuid'], json.dumps(card), int(foil), 'foil' if foil else '') for i in range(quantity)])
        order += quantity
        count += quantity
    _record(conn, package_id, f'Added {count} card(s).')
    return count


@isolation_operation
def edit_card(package_id, card_id, action, payload, *, all_copies=False):
    with closing(get_db_connection()) as conn, conn:
        ensure_schema(conn)
        conn.execute('BEGIN IMMEDIATE')
        _require(conn, package_id)
        row = conn.execute('SELECT * FROM print_package_cards WHERE package_id=? AND print_package_card_id=?',
                           (package_id, card_id)).fetchone()
        if not row:
            raise LookupError('This card is no longer in this custom print run. Refresh and try again.')
        original = json.loads(row['card_json'])
        members = conn.execute('''SELECT print_package_card_id FROM print_package_cards
            WHERE package_id=? AND card_uuid=? AND sheet_is_foil=? AND foil_type=?
            ORDER BY card_order, print_package_card_id''',
            (package_id, row['card_uuid'], row['sheet_is_foil'], row['foil_type'])).fetchall()
        ids = [r[0] for r in members] if all_copies or action == 'quantity' else [card_id]
        placeholders = ','.join('?' for _ in ids)
        if action == 'quantity':
            quantity = payload.get('quantity')
            if type(quantity) is not int or not 1 <= quantity <= 10000:
                raise ValueError('Quantity must be a whole number from 1 to 10,000.')
            if quantity > len(ids):
                order = conn.execute('SELECT COALESCE(MAX(card_order),0) FROM print_package_cards WHERE package_id=?', (package_id,)).fetchone()[0]
                conn.executemany('''INSERT INTO print_package_cards
                    (package_id,card_order,card_uuid,card_json,sheet_is_foil,foil_type) VALUES (?,?,?,?,?,?)''',
                    [(package_id, order+i+1, row['card_uuid'], row['card_json'], row['sheet_is_foil'], row['foil_type'])
                     for i in range(quantity-len(ids))])
            elif quantity < len(ids):
                conn.executemany('DELETE FROM print_package_cards WHERE print_package_card_id=?',
                                 [(id,) for id in ids[quantity:]])
            if quantity != len(ids):
                _record(conn, package_id, f'Set quantity of {original["card_name"]} to {quantity}.')
            total = conn.execute('SELECT COUNT(*) FROM print_package_cards WHERE package_id=?', (package_id,)).fetchone()[0]
            return {'quantity':quantity, 'total_cards':total}
        if action == 'remove':
            conn.execute(f'DELETE FROM print_package_cards WHERE print_package_card_id IN ({placeholders})', ids)
            copies = 'copy' if len(ids) == 1 else 'copies'
            _record(conn, package_id, f'Removed {len(ids)} {copies} of {original["card_name"]}.')
            return {}
        if action == 'printing':
            card = _card(conn, str(payload.get('card_uuid') or ''))
            if card['card_name'].casefold() != original['card_name'].casefold():
                raise ValueError('Choose another printing of the same card.')
            conn.execute(f'UPDATE print_package_cards SET card_uuid=?,card_json=? WHERE print_package_card_id IN ({placeholders})',
                         [card['card_uuid'], json.dumps(card), *ids])
            _record(conn, package_id, 'Changed printing of ' + card['card_name'] + '.')
            return card
        if action == 'foil':
            foil = payload.get('is_foil') is True
            foil_type = str(payload.get('foil_type') or 'foil') if foil else ''
            if foil_type not in {'', 'foil', 'surge', 'chocobo'}:
                raise ValueError('Choose a supported foil finish.')
            conn.execute(f'UPDATE print_package_cards SET sheet_is_foil=?,foil_type=? WHERE print_package_card_id IN ({placeholders})',
                         [int(foil), foil_type, *ids])
            _record(conn, package_id, 'Changed finish of ' + original['card_name'] + '.')
            return {'card_uuid':row['card_uuid'], 'is_foil':foil, 'sheet_is_foil':int(foil), 'foil_type':foil_type}
        raise ValueError('Unknown card action.')
