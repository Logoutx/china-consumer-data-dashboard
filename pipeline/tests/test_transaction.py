import json
from pathlib import Path

from pipeline.audit.html_archive import ArchivedPage, pages_for_src
from pipeline.transaction import update
from pipeline.tests.test_vintages import page, row


def test_fiscal_only_checks_matching_reporting_month():
    release = ArchivedPage(Path('2023-09.html'), 'fiscal', '国有土地使用权出让收入')
    manifest = ArchivedPage(Path('manifest.json'), 'fiscal', 'metadata')
    pool = [release, manifest]
    for period in ['2022-02', '2023-08', '2023-10']:
        assert pages_for_src(pool, 'legacy:' + period, period, series_id='mof-land-transfer-revenue') == []
    assert pages_for_src(pool, 'mof:fiscal:2023-09', '2023-09', series_id='mof-land-transfer-revenue') == [release]


def test_appendix_only_deploy_and_rollback(tmp_path):
    archive = tmp_path / 'data/archive'
    scratch = tmp_path / 'temp'
    scratch.mkdir()
    for name in ('retail-tables', 'retail-combined', 'nbs-retail', 'captures'):
        (archive / name).mkdir(parents=True)
    (archive / 'retail-tables/urls.json').write_text(json.dumps({}))
    (archive / 'retail-combined/sources.json').write_text(json.dumps({}))
    marker = scratch / 'retail-appendix-nbs_retail'
    release = archive / 'nbs-retail/2027-03-15_release.html'
    original = page(row(2027, 1, '0.1') + row(None, 2, '0.20'))

    def run(path, body, code=0):
        def ingest():
            path.write_text(body)
            (archive / 'captures/body').write_text(body)
            return code
        return update(tmp_path, scratch, ingest, retail=True)

    assert run(release, original) == 0
    assert marker.exists()
    marker.unlink()
    duplicate = release.with_name('2027-03-17_copy.html')
    assert run(duplicate, original) == 0
    assert not marker.exists()
    assert run(duplicate, original.replace('0.20', '0.22')) == 1
    assert duplicate.read_text() == original
    assert run(release, 'blocked', 2) == 2
    assert release.read_text() == original
    assert (archive / 'captures/body').read_text() == 'blocked'
    assert not marker.exists()
