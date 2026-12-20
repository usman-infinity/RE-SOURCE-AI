"""Initialize operations storage or import a legacy JSON export without overwriting rows."""
import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from database import operations_connection, validate_inventory, _inventory_store, add_surplus_entry, save_dispatch_event
from forecasting import initialize_forecast, save_input


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--import-json', type=Path, help='JSON array of listings or object with listings and dispatch_events')
    parser.add_argument('--seed-demo', action='store_true', help='Add clearly marked, fictional demo fixtures')
    args = parser.parse_args()
    operations_connection().close()
    initialize_forecast()
    if args.import_json:
        payload = json.loads(args.import_json.read_text(encoding='utf-8-sig'))
        listings = payload if isinstance(payload, list) else payload.get('listings', [])
        events = [] if isinstance(payload, list) else payload.get('dispatch_events', [])
        normalized = validate_inventory(listings)
        with _inventory_store(write=True) as rows:
            existing = {r['record_id'] for r in rows}
            added = [r for r in normalized if r['record_id'] not in existing]
            rows.extend(added)
        for event in events:
            record_id = event['listing_id']
            data = {k: v for k, v in event.items() if k != 'listing_id'}
            with _inventory_store() as rows:
                exists = any(r['record_id'] == record_id for r in rows)
            if not exists:
                print('Skipped event for missing listing', record_id)
                continue
            from database import dispatch_events
            if any(e['stage'] == data['stage'] for e in dispatch_events(record_id)):
                continue
            save_dispatch_event(record_id, data)
        print(f'Imported {len(added)} listings. Existing IDs were preserved.')
    if args.seed_demo:
        with _inventory_store(write=True) as rows:
            if not any(r['record_id'] == 'DEMO-CAMPUS-100' for r in rows):
                record = add_surplus_entry(rows, hotel='Demo Campus Cafeteria', food_item='Demo meal boxes',
                    quantity='100 meals', pickup_deadline='Within 2 hours', location='Campus District',
                    category='Hot Meal', storage_condition='Hot Holding', record_id='DEMO-CAMPUS-100')
                record['is_demo'] = True
        for offset in range(1, 8):
            save_input((date.today()-timedelta(days=offset)).isoformat(), 'Hot Meal', 'history',
                130+offset*3, 90+offset, is_demo=True)
        print('Demo fixtures ready. Open the app in Demo mode.')
    print('Operations database initialized.')


if __name__ == '__main__':
    main()
