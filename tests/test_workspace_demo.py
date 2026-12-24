"""Offline synthetic fixture tests; no server, model, or default database."""
import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from third_party.lablens.render import available_font
from workspace import demo, store

TODAY = date(2026, 12, 17)


class DemoTests(unittest.TestCase):
    def setUp(self):
        self.db = store.connect(':memory:')
        self.addCleanup(self.db.close)
        store.initialize(self.db)

    def test_only_seed_reserved_id_once(self):
        self.db.execute('INSERT INTO profiles(id,name) VALUES(?,?)', ('other', demo.DEMO_NAME))
        other = store.snapshot(self.db, 'other')
        pid = demo.seed(self.db, TODAY)
        self.assertEqual(store.snapshot(self.db, 'other'), other)
        self.assertEqual(pid, demo.DEMO_ID)
        self.db.execute("UPDATE profiles SET name='改过名' WHERE id=?", (pid,))
        before = store.snapshot(self.db, pid)
        demo.seed(self.db, TODAY + timedelta(days=1))
        self.assertEqual(store.snapshot(self.db, pid), before)
        self.assertEqual(len(before['sessions']), 1)
        self.assertEqual(len(before['records']), 18)
        daily = [r for r in before['records'] if r['kind'] == 'daily']
        self.assertEqual([r['date'] for r in daily], [(TODAY - timedelta(days=i)).isoformat() for i in range(1, 15)])
        self.assertEqual(sum(r['payload']['fields']['med_taken'] == '漏服' for r in daily), 3)

    def test_invalid_seed_rolls_back_without_touching_outer_transaction(self):
        self.db.execute("INSERT INTO profiles(id,name) VALUES('other','虚构乙')")
        with patch.object(store, 'save_record', side_effect=ValueError('bad record')):
            with self.assertRaisesRegex(ValueError, 'bad record'):
                demo.seed(self.db, TODAY)
        self.assertTrue(self.db.in_transaction)
        self.assertEqual(store.rows(self.db, 'SELECT id FROM profiles'), [{'id': 'other'}])
        self.assertEqual(store.rows(self.db, 'SELECT id FROM sessions'), [])

    def test_ground_truth_matches_seeded_records(self):
        try:
            available_font()
        except RuntimeError as error:
            self.skipTest(str(error))
        pid = demo.seed(self.db, TODAY)
        records = store.snapshot(self.db, pid)['records']
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            demo.generate(directory, TODAY)
            truth = json.loads((directory / 'ground_truth.json').read_text(encoding='utf-8'))
            self.assertEqual(set(truth), {name for group in demo.EXAMPLES.values() for _, name in group})
            for name, case in truth.items():
                with self.subTest(name=name), Image.open(directory / name) as image:
                    self.assertEqual(image.format, 'PNG')
                    self.assertLessEqual(max(image.size), 1800)
                    image.verify()
                    saved, = [r['payload'] for r in records if (r['kind'], r['date']) == (case['kind'], case['date'])]
                    for key, value in case['fields'].items():
                        self.assertEqual(saved['fields'][key], value)
                    for row in case.get('observations', []):
                        self.assertIn(row, saved['observations'])
            self.assertEqual([r['value'] for r in truth['hba1c.png']['observations']], [7.2, 6.9])
