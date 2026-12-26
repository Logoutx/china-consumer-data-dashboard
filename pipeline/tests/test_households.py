import json
from pathlib import Path
import shutil
import tempfile
import unittest

from pipeline import households as h


class HouseholdTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.series = self.dir / 'series'
        self.series.mkdir()
        for name, _ in h.ROWS:
            shutil.copy(h.SERIES / (name + '.json'), self.series)
        shutil.copytree(h.ARCHIVE, self.dir / 'archive')
        self.manifest = self.dir / 'archive/manifest.json'

    def test_release_table_and_cumulative_values(self):
        q2 = h.parse_release((h.ARCHIVE / '2026-q2.html').read_bytes(), '2026-Q2')
        q3 = h.parse_release((h.ARCHIVE / '2026-q3.html').read_bytes(), '2026-Q3')
        self.assertEqual(q2['nbs-income-disposable'], (22981, 5.2, 4.2))
        self.assertEqual(q3['nbs-consumption-expenditure-rural'], (15218, 4.3, 3.5))
        self.assertEqual(len(q2), 21)
        with self.assertRaises(ValueError): h.parse_release((h.ARCHIVE / '2026-q2.html').read_bytes(), '2026-Q3')

    def test_reimport_idempotent_and_conflicts_never_overwrite(self):
        self.assertEqual(h.import_manifest(self.manifest, self.series), 0)
        path = self.series / 'nbs-income-disposable.json'
        data = json.loads(path.read_text())
        next(o for o in data['observations'] if o['period'] == '2026-Q2')['ytd'] = 1
        path.write_text(json.dumps(data, ensure_ascii=False))
        before = {p.name: p.read_bytes() for p in self.series.glob('*.json')}
        with self.assertRaisesRegex(ValueError, 'conflicting existing'): h.import_manifest(self.manifest, self.series)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.series.glob('*.json')})

    def test_tampered_archive_fails_before_writes(self):
        path = self.dir / 'archive/2026-q3.html'; path.write_bytes(path.read_bytes() + b'x')
        with self.assertRaisesRegex(ValueError, 'hash mismatch'): h.import_manifest(self.manifest, self.series)

    def test_explicit_reconciliation_logs_old_and_new(self):
        path = self.series / 'nbs-income-disposable.json'
        text = path.read_text().replace('"period": "2026-Q2", "ytd": 22981.0', '"period": "2026-Q2", "ytd": 1.0')
        path.write_text(text)
        log = self.dir / 'corrections.json'
        self.assertEqual(h.reconcile(self.manifest, self.series, log), 1)
        correction = json.loads(log.read_text())['corrections'][0]
        self.assertEqual(correction['before']['ytd'], 1)
        self.assertEqual(correction['after']['ytd'], 22981)
        with self.assertRaisesRegex(ValueError, 'already exists'): h.reconcile(self.manifest, self.series, log)


if __name__ == '__main__': unittest.main()
