import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from simuflow.core import load_batch, ingest, summarize, ValidationError
from simuflow.cli import main


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.manifest = self.root / 'manifest.json'
        self.db = self.root / 'test.sqlite'
        self.csv = self.root / 'a.csv'
        self.raw = 'time,temp\n0,20\n10,22\n20,24\n'
        self.csv.write_text(self.raw, encoding='utf-8')
        self.data = {'schema_version': 1, 'time': {'start': 0, 'step': 10, 'count': 3}, 'signals': ['temp'], 'runs': [{'id': 'a', 'file': 'a.csv', 'parameters': {'size': 2}}]}
        self.save()

    def save(self):
        self.manifest.write_text(json.dumps(self.data), encoding='utf-8')

    def test_valid(self):
        self.assertEqual(len(load_batch(self.manifest)[0]['rows']), 3)

    def test_idempotence_and_summary(self):
        self.assertEqual(ingest(self.manifest, self.db)['inserted'], 1)
        self.assertEqual(ingest(self.manifest, self.db)['skipped'], 1)
        result = summarize(self.db)[0]
        self.assertEqual(result['count'], 3)
        self.assertEqual(result['signals']['temp'], {'min': 20, 'max': 24, 'mean': 22, 'final': 24})

    def test_nonfinite(self):
        self.csv.write_text(self.raw.replace('22', 'nan'))
        with self.assertRaisesRegex(ValidationError, 'non-finite'):
            load_batch(self.manifest)

    def test_wrong_grid(self):
        self.csv.write_text(self.raw.replace('10,22', '11,22'))
        with self.assertRaisesRegex(ValidationError, 'time grid'):
            load_batch(self.manifest)

    def test_missing_row(self):
        self.csv.write_text(self.raw.split('20,24')[0])
        with self.assertRaisesRegex(ValidationError, 'expected 3 rows'):
            load_batch(self.manifest)

    def test_extra_row(self):
        self.csv.write_text(self.raw + '30,26\n')
        with self.assertRaises(ValidationError):
            load_batch(self.manifest)

    def test_wrong_columns(self):
        self.csv.write_text(self.raw.replace('temp', 'other'))
        with self.assertRaisesRegex(ValidationError, 'columns'):
            load_batch(self.manifest)

    def test_duplicate_run_id(self):
        self.data['runs'].append(dict(self.data['runs'][0]))
        self.save()
        with self.assertRaisesRegex(ValidationError, 'unique'):
            load_batch(self.manifest)

    def test_sha256(self):
        self.data['runs'][0]['sha256'] = hashlib.sha256(self.csv.read_bytes()).hexdigest()
        self.save()
        load_batch(self.manifest)
        self.csv.write_text(self.raw.replace('22', '23'))
        with self.assertRaisesRegex(ValidationError, 'SHA-256'):
            load_batch(self.manifest)

    def test_path_escape(self):
        self.data['runs'][0]['file'] = '../outside.csv'
        self.save()
        with self.assertRaisesRegex(ValidationError, 'escapes'):
            load_batch(self.manifest)

    def test_atomic_conflict(self):
        ingest(self.manifest, self.db)
        self.csv.write_text(self.raw.replace('22', '23'))
        self.data['runs'].insert(0, {'id': 'b', 'file': 'a.csv'})
        self.save()
        with self.assertRaisesRegex(ValidationError, 'identity'):
            ingest(self.manifest, self.db)
        self.assertEqual([r['id'] for r in summarize(self.db)], ['a'])

    def test_metadata_conflict(self):
        ingest(self.manifest, self.db)
        self.data['runs'][0]['parameters']['size'] = 3
        self.save()
        with self.assertRaisesRegex(ValidationError, 'metadata'):
            ingest(self.manifest, self.db)

    def test_invalid_batch_no_db(self):
        self.data['runs'].append({'id': 'b', 'file': 'missing.csv'})
        self.save()
        with self.assertRaises(OSError):
            ingest(self.manifest, self.db)
        self.assertFalse(self.db.exists())

    def test_cli_returns_error(self):
        self.assertEqual(main(['validate', str(self.root / 'missing.json')]), 2)

    def test_summary_no_new_db(self):
        with self.assertRaises(sqlite3.Error):
            summarize(self.db)
        self.assertFalse(self.db.exists())


if __name__ == '__main__':
    unittest.main()
