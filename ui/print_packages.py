"""Print package pages and actions, sharing card tools without creating packs."""
import sqlite3
from contextlib import closing
from functools import wraps

from flask import abort, g, jsonify, render_template, request, send_file, url_for
from db import print_packages as storage
from db.database import get_db_connection, resolve_most_recent_chaos_card_printing_for_import_item, isolation_operation


def register_print_package_routes(app, services):
    def api_errors(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            try:
                return fn(*args, **kwargs)
            except LookupError as exc:
                return jsonify(ok=False, message=str(exc)), 404
            except ValueError as exc:
                return jsonify(ok=False, message=str(exc)), 400
            except RuntimeError as exc:
                return jsonify(ok=False, message=str(exc)), 409
            except sqlite3.Error:
                app.logger.exception('Print package operation failed')
                return jsonify(ok=False, message='Could not save the custom print run. Please try again.'), 503
        return wrapped

    def body():
        value = request.get_json(silent=True)
        if not isinstance(value, dict):
            raise ValueError('Invalid request.')
        return value

    def package_or_404(package_id):
        try:
            return storage.get_package(package_id)
        except LookupError:
            abort(404)

    @app.get('/print-packages')
    def print_packages_index():
        return render_template('print_packages.html', packages=storage.list_packages())

    @app.post('/print-packages')
    @api_errors
    def print_packages_create():
        package_id = storage.create_package(body().get('name'))
        return jsonify(ok=True, package_id=package_id, view_url=url_for('print_package_detail', package_id=package_id))

    @app.get('/print-packages/<int:package_id>')
    def print_package_detail(package_id):
        package = package_or_404(package_id)
        config = services['get_request_config']()
        enabled, source = services['get_pack_price_preferences'](config)
        cards = services['add_alternate_state_to_cards'](services['add_upscaled_state_to_cards'](
            services['enrich_pack_cards_with_prices'](package['card_groups'], display_prices=enabled, price_source=source)))
        return render_template('campaign_pack_detail.html',
            pack={**package, 'is_print_package':True, 'pack_display_name':package['name'], 'is_preview':False},
            cards=cards, package=package, display_pack_prices=enabled, pack_price_source=source,
            pack_edit_url=url_for('print_package_cards', package_id=package_id, all_copies=1), pack_edit_revision='',
            print_export_defaults=services['get_print_export_defaults_from_config'](config))

    @app.post('/print-packages/<int:package_id>/rename')
    @api_errors
    def print_package_rename(package_id):
        storage.rename_package(package_id, body().get('name'))
        return jsonify(ok=True)

    @app.post('/print-packages/<int:package_id>/delete')
    @api_errors
    def print_package_delete(package_id):
        storage.delete_package(package_id)
        return jsonify(ok=True, view_url=url_for('print_packages_index'))

    @app.post('/print-packages/<int:package_id>/copy')
    @api_errors
    def print_package_copy(package_id):
        copied_id = storage.copy_package(package_id)
        return jsonify(ok=True, package_id=copied_id,
                       view_url=url_for('print_package_detail', package_id=copied_id))

    @app.post('/print-packages/<int:package_id>/cards')
    @api_errors
    def print_package_cards(package_id):
        data = body()
        action = data.get('action')
        if action == 'add':
            storage.add_cards(package_id, [data])
        elif action == 'remove':
            storage.edit_card(package_id, data.get('card_id'), action, data,
                              all_copies=request.args.get('all_copies') == '1')
        else:
            raise ValueError('Choose Add or Remove.')
        return jsonify(ok=True, inserted=action=='add', total_cards=storage.get_package(package_id)['total_cards'],
                       message='Card added to custom print run.' if action=='add' else 'Card removed from custom print run.')

    @app.get('/print-packages/<int:package_id>/cards/<int:card_id>/printings')
    @api_errors
    def print_package_card_printings(package_id, card_id):
        package = storage.get_package(package_id)
        card = next((c for c in package['cards'] if c['print_package_card_id']==card_id), None)
        if not card:
            raise LookupError('Card not found in this custom print run.')
        with closing(get_db_connection()) as conn:
            rows = conn.execute('''SELECT cc.*, s.release_date, NULL AS sort_price,
                CASE WHEN cc.card_uuid=? THEN 1 ELSE 0 END AS already_in_set
                FROM chaos_cards cc LEFT JOIN sets s ON s.set_code=cc.set_code
                WHERE LOWER(cc.card_name)=LOWER(?) ORDER BY COALESCE(s.release_date,'') DESC''',
                (card['card_uuid'], card['card_name'])).fetchall()
        return jsonify(ok=True, results=[services['serialize_custom_draft_card_search_result'](r) for r in rows])

    @app.post('/print-packages/<int:package_id>/cards/<int:card_id>/<action>')
    @api_errors
    def print_package_card_update(package_id, card_id, action):
        if action not in {'printing', 'foil', 'quantity'}:
            raise ValueError('Unknown card action.')
        result = storage.edit_card(package_id, card_id, action, body(),
                                   all_copies=request.args.get('all_copies') == '1')
        return jsonify(ok=True, message='Card updated.', **result)

    @app.post('/print-packages/<int:package_id>/import')
    @api_errors
    def print_package_import(package_id):
        storage.get_package(package_id)
        text = services['read_import_text_from_request']()
        if not text:
            raise ValueError('Paste a card list or choose a text or CSV file.')
        if len(text) > 1000000:
            raise ValueError('Choose a card list smaller than 1 MB.')
        parsed = services['parse_custom_draft_bulk_import_text'](text)
        if not parsed:
            raise ValueError('No card names could be read from this list.')
        matches, unmatched = [], []
        total = 0
        for item in parsed:
            quantity = services['parse_custom_draft_bulk_import_quantity'](item.get('quantity') or 1)
            total += quantity
            if total > 10000:
                raise ValueError('Import up to 10,000 cards at a time.')
            row = resolve_most_recent_chaos_card_printing_for_import_item(item)
            # Do not silently replace a named card with another card at a mistyped collector number.
            if not row or row['card_name'].casefold() != str(item.get('card_name') or '').casefold():
                unmatched.append({'card_name':item.get('card_name'), 'quantity':quantity})
            else:
                matches.append({'card_uuid':row['card_uuid'], 'card_name':row['card_name'], 'quantity':quantity,
                                'set_code':row['set_code'], 'collector_number':row['collector_number']})
        count = sum(item['quantity'] for item in matches)
        if request.form.get('action') == 'add':
            count = storage.add_cards(package_id, matches)
        return jsonify(ok=True, matches=matches, unmatched=unmatched, card_count=count,
                       message=f'Added {count} card(s).' if request.form.get('action')=='add' else f'{count} card(s) ready to add.')

    @app.post('/print-packages/<int:package_id>/export-list')
    @api_errors
    def print_package_export_list(package_id):
        package = storage.get_package(package_id)
        export_format = str(body().get('export_format') or '').lower()
        if not services['is_valid_chaos_copy_export_format'](export_format):
            raise ValueError('Choose a supported export format.')
        text = services['build_chaos_pack_export_text']({'cards':package['cards']}, export_format)
        filename = services['safe_filename'](package['name']) + '_' + export_format + '.txt'
        return jsonify(ok=True, export_text=text, filename=filename)

    @app.route('/print-packages/<int:package_id>/print', methods=['GET','POST'])
    @isolation_operation
    def print_package_print(package_id):
        package = package_or_404(package_id)
        if not package['cards']:
            return 'Add cards to this custom print run before printing.', 400
        if request.method == 'POST':
            services['set_request_print_export_overrides_from_form'](request.form, default_label_text=package['name'])
        g.print_export_include_pack_label_cards_override = False
        try:
            pdf = services['build_chaos_pack_pdf'](package['cards'], package['name'], include_pack_labels=False,
                                                 pack_tracking_code=None)
            return services['build_inline_pdf_response'](pdf, services['safe_filename'](package['name']) + '.pdf')
        except (ValueError, LookupError, RuntimeError) as exc:
            return str(exc), 400

    @app.post('/print-packages/<int:package_id>/export-images')
    @isolation_operation
    def print_package_export_images(package_id):
        package = package_or_404(package_id)
        if not package['cards']:
            return 'Add cards to this custom print run before exporting.', 400
        services['set_request_print_export_overrides_from_form'](request.form, default_label_text=package['name'])
        g.print_export_include_pack_label_cards_override = False
        try:
            rows = services['build_campaign_preview_image_export_rows']({'cards':package['cards'], 'display_name':package['name']})
            for row in rows:
                row.update(pack_tracking_code='', pack_booster_name='')
            result = services['build_chaos_card_image_export_zip'](export_rows=rows, separate_special_slots=False)
            return send_file(result['zip_path'], mimetype='application/zip', as_attachment=True,
                             download_name=services['safe_filename'](package['name']) + '.zip', max_age=0)
        except (ValueError, LookupError, RuntimeError) as exc:
            return str(exc), 400
