import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from pipeline.audit.household_evidence import load_households

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "data/archive/households"


class HouseholdEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.archive = Path(self.tmp.name)
        self.folder = self.archive / "households"
        self.folder.mkdir()
        self.release = json.loads((SOURCE / "manifest.json").read_text())["releases"][0]
        self.raw = (SOURCE / self.release["file"]).read_bytes()

    def write(self):
        (self.folder / self.release["file"]).write_bytes(self.raw)
        (self.folder / "manifest.json").write_text(json.dumps({"releases": [self.release]}))

    def altered(self, before, after):
        self.assertIn(before.encode(), self.raw)
        self.raw = self.raw.replace(before.encode(), after.encode(), 1)
        self.release["sha256"] = hashlib.sha256(self.raw).hexdigest()

    def test_values_and_sections(self):
        self.write()
        result = load_households(self.archive)
        p = self.release["period"]
        nominal = result["nbs-income-disposable", p, "ytd_yoy"]
        real = result["nbs-income-disposable", p, "real_yoy"]
        self.assertEqual((nominal["value"], real["value"]), (5.2, 4.2))
        self.assertIn("括号内", real["locator"])
        self.assertNotEqual(
            result["nbs-income-disposable-urban", p, "ytd"]["locator"],
            result["nbs-income-median-urban", p, "ytd"]["locator"],
        )
        self.assertEqual(nominal["published"], self.release["published"])

    def test_corrupt_checksum(self):
        self.raw += b" "
        self.write()
        with self.assertRaisesRegex(ValueError, "checksum"):
            load_households(self.archive)

    def test_wrong_period_date_and_source(self):
        for key, value in [
            ("period", "2026-Q1"),
            ("published", "2026-07-16"),
            ("url", "https://example.com/report"),
        ]:
            with self.subTest(key=key):
                original = self.release[key]
                self.release[key] = value
                self.write()
                with self.assertRaises(ValueError):
                    load_households(self.archive)
                self.release[key] = original

    def test_wrong_section_label(self):
        self.altered("（二）全国居民人均可支配收入中位数", "（二）全国居民人均可支配收入错误数")
        self.write()
        with self.assertRaises(ValueError):
            load_households(self.archive)

    def test_changed_rate_is_read_from_cell(self):
        # Mutate only the first data cell while retaining a valid checksum.
        start = self.raw.index(b"22981", self.raw.index(b"<table"))
        at = self.raw.index(b">4.2</span>", start)
        self.raw = self.raw[:at] + self.raw[at:].replace(b">4.2</span>", b">3.2</span>", 1)
        self.release["sha256"] = hashlib.sha256(self.raw).hexdigest()
        self.write()
        self.assertEqual(
            load_households(self.archive)["nbs-income-disposable", "2026-Q2", "real_yoy"]["value"], 3.2
        )


if __name__ == "__main__":
    unittest.main()
