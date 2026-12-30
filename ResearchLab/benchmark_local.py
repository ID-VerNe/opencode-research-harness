"""Offline bridge timings on synthetic data only. Run with the project's test dependencies."""

import json
import os
from pathlib import Path
import shutil
from statistics import median
import sqlite3
import subprocess
import sys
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


def startup():
    """Compare fresh processes with the same data and isolation as the plugin."""
    with TemporaryDirectory(prefix='research-startup-') as tmp:
        root = Path(tmp)
        for name in ('bridge.py', 'measurements.py', 'know_layer.py', 'prep_papers.py', 'requirements.txt'):
            shutil.copyfile(bridge.ROOT / name, root / name)
        (root / 'papers').mkdir()
        (root / 'papers' / 'fixture.md').write_text('Group A signal mean 3.20 ± 0.12 mM (SD) n=24\n', encoding='utf8')
        commands = {'uv': ['uv', 'run', '--no-config', '--no-project', '--offline', '--python',
                           os.environ.get('UV_PYTHON', '3.12'), '--with-requirements', 'requirements.txt', 'python'],
                    'direct': [sys._base_executable]}
        samples = {k: [] for k in commands}
        for i in range(7):
            for name in list(commands)[::1 if i % 2 == 0 else -1]:
                data = json.dumps(dict(op='paper', session='ses_'+name, args=dict(file='fixture.md'))).encode()
                start = perf_counter()
                result = subprocess.run([*commands[name], '-I', '-B', '-X', 'utf8', 'bridge.py'], cwd=root,
                                        input=data, capture_output=True, check=True, timeout=45)
                samples[name].append((perf_counter() - start) * 1000)
                receipt = json.loads(result.stdout)
                if (receipt.get('observation_id') != f'O{i+1}' or len(receipt.get('field_hints', [])) != 1
                        or receipt.get('duplicate_of') != ('O1' if i else None)):
                    raise RuntimeError('Unexpected text source receipt')
        for name, times in samples.items():
            print('paper', name, dict(n=len(times), median_ms=round(median(times), 2), max_ms=round(max(times), 2)))


def duplicates():
    """Compare the actual duplicate lookup with and without the locator index in a disposable database."""
    with TemporaryDirectory(prefix='research-lookup-') as tmp:
        db = sqlite3.connect(Path(tmp) / 'fixture.sqlite')
        try:
            bridge.process(db, 'resume', {})
            with db:
                for i in range(5000):
                    bridge.record(db, 'paper', f'{i}.pdf p.1 chars 1-6000', '', 'x'*6000)
            for mode in ('indexed', 'scan'):
                if mode == 'scan':
                    db.execute('DROP INDEX paper_locator')
                times = []
                for i in range(4999, 4979, -1):
                    args = (f'{i}.pdf p.1 chars 1-6000', 'x'*6000)
                    start = perf_counter()
                    found = db.execute("SELECT id FROM sources WHERE kind='paper' AND locator=? AND content=? ORDER BY id LIMIT 1", args).fetchone()
                    times.append((perf_counter() - start) * 1000)
                    if found != (i+1,):
                        raise RuntimeError('Unexpected duplicate lookup')
                print('duplicate', mode, dict(median_ms=round(median(times), 4), max_ms=round(max(times), 4)))
        finally:
            db.close()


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
    if sys.argv[1:] == ['--startup']:
        startup()
    elif sys.argv[1:] == ['--duplicates']:
        duplicates()
    else:
        main()
