"""Offline bridge timings on synthetic data only. Run with the project's test dependencies."""

import json
import hashlib
import math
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


def comparison():
    """Sixty synthetic reports. Exercise the actual reader, revalidation, pagination and full recovery."""
    with TemporaryDirectory(prefix='research-comparison-') as tmp, patch.object(bridge, 'ROOT', Path(tmp).resolve()), \
            patch.object(bridge, 'PAPERS', Path(tmp).resolve() / 'papers'):
        bridge.PAPERS.mkdir()
        records = []
        for i in range(1, 61):
            name = f'study{i}.md'
            matrix = 'serum' if i % 2 else 'plasma'
            text = f'The dSERS assay for RNA-X in {matrix} at 5 nM achieved an LOD of {i}.0 fM (S/N = 3).'
            (bridge.PAPERS / name).write_text(text, encoding='utf8')
            src = request('paper', dict(file=name))
            records.append(dict(id=f'E{i}', kind='observed', url='', study_role='primary_study', locator=src['locator'],
                                observation_id=src['observation_id'], claim='虚构检测限记录', **src['field_hints'][0]))
        req = dict(id='R1', condition='是否均为血清样本', status='contradicted', evidence=[e['id'] for e in records[1::2]])
        request('commit', dict(base_version=0, patch=dict(requirements=dict(add=[req]), evidence=dict(add=records))))
        head = request('recall', {})
        offset = 0
        rows, sizes, compact_sizes = [], [], []
        def byte_size(data):
            return len(json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode('utf8'))

        while offset is not None:
            page = request('recall', dict(version=1, comparison_offset=offset))
            packed = request('recall', dict(version=1, comparison_offset=offset, comparison_compact=True))
            compact_sizes.append(byte_size(packed))
            shared = packed.pop('comparison_common')
            packed['comparison_rows'] = [shared | r for r in packed['comparison_rows']]
            if packed != page or 'matrix' in shared:
                raise RuntimeError('compact comparison changed a field or mixed strata')
            rows.extend(page['comparison_rows'])
            sizes.append(byte_size(page))
            offset = page['next_comparison_offset']
        if ([r['evidence_id'] for r in rows] != [e['id'] for e in records] or page['matrix_total'] != 60
                or [r['evidence_id'] for r in rows if r['opposing']] != req['evidence'] or page['needs_recheck_total']
                or page['reported_field_counts']['limit_definition'] != 60):
            raise RuntimeError('incomplete comparison fixture')
        print('comparison', dict(records=len(rows), pages=len(sizes), page_max_bytes=max(sizes), chars=head['state_chars']))
        print('comparison payload', dict(total_bytes=sum(sizes), compact_bytes=sum(compact_sizes),
                                         saving_pct=round(100*(1-sum(compact_sizes)/sum(sizes)), 2)))
        measure('matrix_page', 'recall', lambda i: dict(version=1, comparison_offset=i%6*10))
        for width in (6000, 10000, 16000):
            n = math.ceil(head['state_chars']/width)
            times = []
            for _ in range(5):
                start = perf_counter()
                raw = ''.join(request('recall', dict(version=1, part=i, part_size=width))['state_json'] for i in range(1, n+1))
                if hashlib.sha256(raw.encode('utf8')).hexdigest() != head['state_sha256']:
                    raise RuntimeError('snapshot reassembly failed')
                times.append((perf_counter()-start)*1000)
            print('reassemble', dict(width=width, parts=n, calls_with_commit_and_confirmation=2*n+3,
                                     median_ms=round(median(times),2)))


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
        measure('changes', 'recall', lambda i: dict(version=i+2, change_offset=0))
        # Compare equivalent read-only tasks: recover the sole new pending item.
        full_size = parts = 0
        snapshots = []
        start = perf_counter()
        for v in (20, 21):
            head = request('recall', dict(version=v))
            parts += head['parts']
            raw = ''.join(request('recall', dict(version=v, part=part))['state_json']
                          for part in range(1, head['parts'] + 1))
            if len(raw) != head['state_chars'] or hashlib.sha256(raw.encode()).hexdigest() != head['state_sha256']:
                raise RuntimeError('unexpected snapshot reassembly')
            snapshots.append(json.loads(raw))
            full_size += len(raw)
        first, last = snapshots
        if last != first | dict(next_checks=first['next_checks'] + ['19']):
            raise RuntimeError('unexpected snapshot changes')
        full_ms = (perf_counter() - start) * 1000
        start = perf_counter()
        delta = request('recall', dict(version=21, change_offset=0))
        change_ms = (perf_counter() - start) * 1000
        if delta['changes'] != [dict(field='next_checks', after='19')] or delta['next_change_offset'] is not None:
            raise RuntimeError('unexpected revision index')
        change_size = len(json.dumps(delta, ensure_ascii=False, separators=(',', ':')))
        print('read_only_changes', dict(full_state_chars=full_size, full_parts=parts, full_calls=parts+2,
                                        full_ms=round(full_ms, 2), change_receipt_chars=change_size,
                                        change_pages=1, change_ms=round(change_ms, 2)))
        measure('unlinked', 'recall', lambda _: dict(unlinked_after=0))
        end = request('resume', {})
        if (end['version'], end['sources'], end['unlinked_count'], end['progress']['counts']['evidence']) != (21, 1000, 750, 250):
            raise RuntimeError('Unexpected fixture counts')


if __name__ == '__main__':
    if sys.argv[1:] == ['--startup']:
        startup()
    elif sys.argv[1:] == ['--duplicates']:
        duplicates()
    elif sys.argv[1:] == ['--comparison']:
        comparison()
    else:
        main()
