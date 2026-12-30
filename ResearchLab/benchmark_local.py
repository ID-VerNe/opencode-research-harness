"""Offline bridge timings on synthetic data only. Run with the project's test dependencies."""

import json
from pathlib import Path
from statistics import median
import sqlite3
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

import bridge


def request(op, args):
    return bridge.handle(dict(session='ses_bench', op=op, args=args))


def measure(title, op, arguments):
    samples = []
    for i in range(20):
        args = arguments(i)
        start = perf_counter()
        result = request(op, args)
        samples.append((perf_counter() - start) * 1000)
    print(title, dict(median_ms=round(median(samples), 2), max_ms=round(max(samples), 2),
                      chars=len(json.dumps(result, ensure_ascii=False))))


def main():
    with TemporaryDirectory(prefix='research-bench-') as tmp, patch.object(bridge, 'ROOT', Path(tmp).resolve()):
        request('resume', {})
        db = sqlite3.connect(bridge.ROOT / '.research' / 'ses_bench.sqlite3')
        rows = []
        try:
            with db:
                for i in range(1, 1001):
                    src = bridge.record(db, 'paper', f'{i}.pdf p.1 chars 1-6000', '', 'x' * 6000)
                    if i <= 250:
                        rows.append(dict(id=f'E{i}', kind='observed', quote='xxx', url='', locator=src['locator'],
                                         observation_id=src['observation_id'], claim='test'))
        finally:
            db.close()
        requirement = dict(id='R1', status='unresolved', condition='test', evidence=[])
        request('commit', dict(base_version=0, patch=dict(requirements=dict(add=[requirement]), evidence=dict(add=rows))))
        measure('commit', 'commit', lambda i: dict(base_version=i+1, patch=dict(next_checks=dict(add=[str(i)]))))
        measure('resume', 'resume', lambda _: {})
        measure('latest', 'recall', lambda _: {})
        measure('evidence', 'recall', lambda i: dict(version=i+1, evidence_id='E2'))
        measure('query', 'recall', lambda i: dict(version=i+1, query='E250'))
        measure('unlinked', 'recall', lambda _: dict(unlinked_after=0))
        end = request('resume', {})
        if (end['version'], end['sources'], end['unlinked_count'], end['progress']['counts']['evidence']) != (21, 1000, 750, 250):
            raise RuntimeError('Unexpected fixture counts')


if __name__ == '__main__':
    main()
