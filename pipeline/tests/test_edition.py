import csv
import json
import sqlite3
import subprocess
import sys

import pytest

from pipeline.edition import publisher_as_of, replay_edition, restore_edition, verify_edition, write_edition


def sample():
    return {"metrics":[{"id":"s", "name":"示例", "fields":{"m":["月度", "%"]}, "rows":[{"p":"2023-01", "m":1.2}]}],
            "archive":{"vintages":[
                {"reference_month":"2023-01", "release_date":"2023-02-15", "retail_mom_sa_pct":"1.2", "sha256":"abc", "archive_path":"data/archive/a.html", "html_table":1, "table_row_including_header":2},
                {"reference_month":"2023-01", "release_date":"2023-03-15", "retail_mom_sa_pct":"1.4", "sha256":"def", "archive_path":"data/archive/b.html", "html_table":1, "table_row_including_header":2}],
                "events":[{"id":"e", "date":"2023-02-15", "kind":"notice", "title":"test", "note":"note", "url":"https://example.test", "locator":"para 1"}],
                "auto":[{"id":"a", "date":"2023-02-15", "label":"cars", "origin":"test", "url":"https://example.test", "locator":"table", "amount":"1", "unit":"unit", "yoy":"2"}]}}


def build(tmp_path, name, data):
    out = tmp_path / name
    out.mkdir()
    (out / 'index.html').write_text('standalone')
    write_edition(tmp_path, out, data)
    return out


def test_deterministic_snapshot_and_full_fields(tmp_path):
    data = sample()
    first, second = build(tmp_path, 'first', data), build(tmp_path, 'second', data)
    for name in ('index.html', 'edition.sqlite', 'vintages.csv', 'edition-manifest.json'):
        assert (first/name).read_bytes() == (second/name).read_bytes()
    assert replay_edition(first) == data
    with sqlite3.connect(first/'edition.sqlite') as db:
        assert json.loads(db.execute('select metadata_json from series').fetchone()[0])['fields']['m'][1] == '%'
        assert json.loads(db.execute('select record_json from events').fetchone()[0])['locator'] == 'para 1'
        assert json.loads(db.execute('select record_json from auto').fetchone()[0])['unit'] == 'unit'
    with (first/'vintages.csv').open() as f:
        assert list(csv.DictReader(f))[0]['archive_path'] == 'data/archive/a.html'


def test_as_of_and_edition_replay_do_not_leak_later_correction(tmp_path):
    old = sample()
    first = build(tmp_path, 'old', old)
    corrected = sample()
    corrected['archive']['vintages'][0]['retail_mom_sa_pct'] = '1.3'
    second = build(tmp_path, 'corrected', corrected)
    assert publisher_as_of(first, '2023-02-14') == []
    with pytest.raises(ValueError):
        publisher_as_of(first, '20230214')
    assert [v['retail_mom_sa_pct'] for v in publisher_as_of(first, '2023-02-15')] == ['1.2']
    assert [v['retail_mom_sa_pct'] for v in publisher_as_of(second, '2023-02-15')] == ['1.3']
    assert replay_edition(first) == old
    assert replay_edition(second) == corrected
    assert verify_edition(first)['edition_id'] != verify_edition(second)['edition_id']


def test_restore_and_tampering_refusal(tmp_path):
    source = build(tmp_path, 'source', sample())
    restored = tmp_path/'restore'
    restore_edition(source, restored)
    assert verify_edition(source) == verify_edition(restored)
    assert replay_edition(restored) == sample()
    with pytest.raises(ValueError):
        restore_edition(source, restored)
    (source/'edition.sqlite').write_bytes(b'tampered')
    with pytest.raises(ValueError, match='checksum'):
        verify_edition(source)
    with pytest.raises(ValueError):
        restore_edition(source, tmp_path/'bad')
    assert not (tmp_path/'bad').exists()
    result = subprocess.run([sys.executable, '-m', 'pipeline.edition', 'verify', str(restored)], capture_output=True)
    assert result.returncode == 0
    assert json.loads(result.stdout)['edition_id'] == verify_edition(restored)['edition_id']


def test_manifest_rejects_path_injection(tmp_path):
    out = build(tmp_path, 'source', sample())
    path = out/'edition-manifest.json'
    manifest = json.loads(path.read_text())
    manifest['files']['../outside'] = 'x'
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError):
        verify_edition(out)
