"""Score the production evidence decisions against a frozen labeled fixture.

Run with `python -m pipeline.tests.test_archive_benchmark` for denominators,
per-label precision and recall, abstentions, and false-alert counts.
"""
from collections import Counter
import hashlib
import json
from pathlib import Path

import pytest

from pipeline import evidence

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = Path(__file__).parent / 'fixtures' / 'archive_benchmark.json'
CASES = json.loads(FIXTURE.read_text(encoding='utf-8'))['cases']
CATEGORIES = {
    'revisions', 'combined-periods', 'missingness', 'changed-definitions',
    'duplicate-lineage', 'incompatible-claims',
}
CRITICAL_LABELS = ('suspended', 'review')


def decisions(case):
    operation = evidence.gap if case['category'] == 'missingness' else evidence.classify
    return operation(**case['inputs'])


@pytest.mark.parametrize('case', CASES, ids=[case['id'] for case in CASES])
def test_archive_evidence_case(case):
    assert decisions(case) == case['expected']


def test_benchmark_partition_and_source_identity():
    assert len({case['id'] for case in CASES}) == 60
    assert Counter((case['category'], case['split']) for case in CASES) == {
        (category, split): count
        for category in CATEGORIES
        for split, count in (('development', 6), ('challenge', 4))
    }
    development = [case for case in CASES if case['split'] == 'development']
    challenge = [case for case in CASES if case['split'] == 'challenge']
    for subset in (development, challenge):
        assert {case['kind'] for case in subset} == {'archive', 'synthetic'}
    hash_sets = []
    for subset in (development, challenge):
        hashes = set()
        for case in subset:
            sources = case['source']
            for source in sources if isinstance(sources, list) else [sources]:
                if isinstance(source, dict):
                    capture = ROOT / source['path']
                    actual_sha256 = hashlib.sha256(capture.read_bytes()).hexdigest()
                    assert actual_sha256 == source['sha256']
                    hashes.add(actual_sha256)
        hash_sets.append(hashes)
    assert hash_sets[0].isdisjoint(hash_sets[1])


def score(cases):
    outcomes = [(case, decisions(case)) for case in cases]
    actual_counts = Counter(actual for _, actual in outcomes)
    expected_counts = Counter(case['expected'] for case, _ in outcomes)
    correct_counts = Counter(actual for case, actual in outcomes if case['expected'] == actual)
    labels = sorted(expected_counts.keys() | actual_counts.keys())
    return {
        'cases': len(cases),
        'correct': correct_counts.total(),
        'abstentions': actual_counts['unknown'],
        'abstentions_with_a_known_expected_label': sum(
            actual == 'unknown' and case['expected'] != 'unknown' for case, actual in outcomes
        ),
        'false_stops': sum(
            actual == 'suspended' and case['expected'] != 'suspended' for case, actual in outcomes
        ),
        'false_conflict_flags': sum(
            actual == 'review' and case['expected'] != 'review' for case, actual in outcomes
        ),
        'labels': {
            label: {
                'correct': correct_counts[label],
                'actual': actual_counts[label],
                'expected': expected_counts[label],
                'precision': correct_counts[label] / actual_counts[label] if actual_counts[label] else None,
                'recall': correct_counts[label] / expected_counts[label] if expected_counts[label] else None,
            }
            for label in labels
        },
        'critical_positive_coverage': {
            label: expected_counts[label] for label in CRITICAL_LABELS
        },
        'errors': [
            {'id': case['id'], 'expected': case['expected'], 'actual': actual}
            for case, actual in outcomes if case['expected'] != actual
        ],
    }


if __name__ == '__main__':
    print(json.dumps({
        'fixture_sha256': hashlib.sha256(FIXTURE.read_bytes()).hexdigest(),
        'development': score([case for case in CASES if case['split'] == 'development']),
        'challenge': score([case for case in CASES if case['split'] == 'challenge']),
    }, indent=2))
