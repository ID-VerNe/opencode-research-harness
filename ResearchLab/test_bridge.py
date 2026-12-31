"""Offline checks. Use a temporary database and synthetic source material."""

import tempfile
import os
import json
import sqlite3
from contextlib import closing
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

import bridge
import know_layer
import validate_local
import validation_fixtures as fixtures
import validation_history as history
import validation_review as review_fixture


class ResearchTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name).resolve()
        self.enterContext(patch.object(bridge, 'ROOT', root))
        self.enterContext(patch.object(bridge, 'PAPERS', root / 'papers'))
        self.enterContext(patch.object(know_layer, 'ROOT', root))
        self.enterContext(patch.object(know_layer, 'PAPERS', root / 'papers'))
        self.enterContext(patch.dict(os.environ, KNOW_DB=str(root / '.know' / 'index.sqlite')))
        bridge.PAPERS.mkdir()

    def call(self, op, args, session='ses_test'):
        return bridge.handle(dict(op=op, args=args, session=session))

    def test_local_errors_only_surface_fixed_categories_and_http_status(self):
        events = [dict(type='reasoning', text='timeout'), dict(type='text', text='permission denied'),
                  dict(type='retry', message='upstream ECONNREFUSED example.invalid', attempt=2),
                  dict(type='error', error=dict(message='sensitive detail', statusCode=503,
                                                data=dict(statusCode=599, body='not found')))]
        self.assertEqual(validate_local.failure_signals(events, b''), ['connection_refused', 'http_503'])
        self.assertEqual(validate_local.failure_signals([dict(type='error', error=dict(message='HTTP 502 Bad Gateway'))],
                                                        b'timed out'), ['http_502', 'timeout'])
        self.assertEqual(validate_local.failure_signals([dict(type='error', error='unknown detail 503')], b''), ['other'])

    def test_local_acceptance_requires_current_request_and_assistant_records(self):
        lab = bridge.ROOT
        log = lab / 'route.jsonl'
        idle = lab / 'audit.jsonl'
        primary = dict(providerID='magpie', id='group/local-origin-qwen4-35b-a3b', variant='xhigh', kind='primary', agent='research')
        ok = dict(assistants=1, matching=1)
        event = b'{"type":"step_finish","sessionID":"ses_fixture"}\n'

        def simulate(*args, **kwargs):
            self.assertEqual(kwargs['env']['KNOW_DB'], str(lab / '.know' / 'index.sqlite'))
            with log.open('a', encoding='utf8') as f:
                for row in requests:
                    f.write(json.dumps(row) + '\n')
            if reports:
                idle.write_text(''.join(json.dumps(r) + '\n' for r in reports), encoding='utf8')
            return subprocess.CompletedProcess([], 0, event, b'')

        with patch.object(validate_local.subprocess, 'run', side_effect=simulate), patch('builtins.print'):
            for requests, reports in [([], [ok]), ([primary], []), ([primary], [ok]), ([primary], [dict(assistants=0, matching=0)]),
                                      ([primary], [dict(assistants=1, matching=0), ok]),
                                      ([primary, primary | dict(kind='generate', variant='other')], [ok])]:
                log.write_text(json.dumps(primary) + '\n')
                idle.write_text(json.dumps(ok) + '\n')
                with self.subTest(requests=requests, reports=reports), self.assertRaises(RuntimeError):
                    validate_local.run(lab, 'offline', 'ses_fixture')
            log.unlink()
            requests, reports = [primary], [ok]
            self.assertEqual(validate_local.run(lab, 'offline'), 'ses_fixture')
            for request, completed, matching, expected in [({}, 0, 0, True), ({}, 1, 1, True), ({}, 1, 0, False),
                                                          ({}, 2, 2, False), ({'variant': 'other'}, 0, 0, False),
                                                          ({'agent': 'other'}, 1, 1, False)]:
                log.unlink()
                requests = [primary, primary | dict(kind='compaction') | request]
                reports = [ok | dict(completed_compactions=completed, matching_compactions=matching)]
                if expected:
                    self.assertEqual(validate_local.run(lab, 'offline'), 'ses_fixture')
                else:
                    with self.assertRaises(validate_local.AcceptanceError):
                        validate_local.run(lab, 'offline')
            requests, reports = [primary], [ok]
            requests.append(primary | dict(kind='generate'))
            log.unlink()
            with self.assertRaisesRegex(validate_local.AcceptanceError, 'auxiliary'):
                validate_local.run(lab, 'offline')
            review = dict(status='reviewed', checked_version=1, calls=1, cumulative_calls=1, selected_id='C0',
                          verification_passed=False, selected_checked=True, eligible_candidates=['C0'], rationale='ok',
                          candidates=['C0'], candidate_audits=dict(C0=dict(missing_opposing=[])),
                          rounds=[dict(checked='C0', verdict='supported')], unchecked_candidates=[])
            for change in (dict(status='issues'), dict(calls=2), dict(verification_passed=True), dict(selected_checked=False),
                           dict(eligible_candidates=[]), dict(cumulative_calls=3), {}):
                log.unlink()
                output = json.dumps(dict(last_answer_review=review | change))
                part = dict(tool='research_recall', state=dict(status='completed', output=output))
                event = json.dumps(dict(type='tool_use', sessionID='ses_fixture', part=part)).encode()
                if change:
                    with self.assertRaisesRegex(validate_local.AcceptanceError, 'review did not complete'):
                        validate_local.run(lab, 'offline', require_review=True)
                else:
                    self.assertEqual(validate_local.run(lab, 'offline', require_review=True), 'ses_fixture')
            requests.append(primary | dict(kind='generate'))
            for lost, used, total in [(0, 2, 2), (1, 1, 1), (1, 2, 2), (1, 1, 2)]:
                log.unlink()
                output = json.dumps(dict(last_answer_review=review | dict(lost_calls=lost, calls=used, cumulative_calls=total)))
                part = dict(tool='research_recall', state=dict(status='completed', output=output))
                event = json.dumps(dict(type='tool_use', sessionID='ses_fixture', part=part)).encode()
                if (lost, used, total) == (1, 1, 2):
                    self.assertEqual(validate_local.run(lab, 'offline', require_review=True, review_loss=True), 'ses_fixture')
                else:
                    with self.assertRaisesRegex(validate_local.AcceptanceError, 'review did not complete'):
                        validate_local.run(lab, 'offline', require_review=True, review_loss=True)
            requests = [primary]
            log.unlink()
            with self.assertRaisesRegex(validate_local.AcceptanceError, 'review did not complete'):
                validate_local.run(lab, 'offline', require_review=True)
            reports = [ok | dict(status='issues', version=1, quotes=1, issues=1, unbound=0)]
            log.unlink()
            with self.assertRaisesRegex(validate_local.AcceptanceError, 'citation checks'):
                validate_local.run(lab, 'offline', require_stats=True)

            queue = ok | dict(user_turns=2, research_repairs=0, research_carry=1, status='uncommitted',
                              carry_before_user=True, pending_reads=1)
            event = b'\n'.join(json.dumps(dict(type='tool_use', sessionID='ses_fixture', part=dict(
                tool=name, state=dict(status='completed')))).encode()
                for name in ('research_recall', 'research_paper', 'research_recall'))
            for reports in ([queue, queue], [queue | dict(carry_before_user=False)], [queue | dict(research_carry=0)],
                            [queue | dict(pending_reads=0)], [queue | dict(research_repairs=1)]):
                log.unlink()
                with self.assertRaisesRegex(validate_local.AcceptanceError, 'queued turn'):
                    validate_local.run(lab, 'offline', require_queue=True)
            reports = [queue]
            log.unlink()
            self.assertEqual(validate_local.run(lab, 'offline', require_queue=True), 'ses_fixture')

    def test_paper_receipts_classify_calls_without_echoing_source_or_error(self):
        for data, expected in [(dict(files=['fixture.pdf']), 'directory'), (dict(blocked=True), 'blocked'),
                               (dict(observation_id='O1'), 'source'), (dict(observation_id='O2', duplicate_of='O1'), 'duplicate'),
                               (dict(error='请核对 papers/ 内的相对路径。'), 'path_with_root'),
                               (dict(error='请单独用 file 指定 PDF、MD 或 TXT 文件。'), 'file_argument'),
                               (dict(error='PDF 共 42 页。'), 'page'), (dict(error='unexpected: fixture.pdf'), 'error')]:
            self.assertEqual(validate_local.paper_receipt(data, {'file': 'papers/fixture.pdf'}), expected)
        self.assertEqual(validate_local.paper_receipt({'error': '请核对 papers/ 内的相对路径。'}, {}), 'path')

    def test_fault_fixture_is_synthetic_and_installs_exactly_once(self):
        plugin = (validate_local.ROOT / '.opencode/plugins/ichnia.js').read_text(encoding='utf8')
        fixture = validate_local.inject_review_loss(plugin)
        self.assertEqual(fixture.count('simulated loss after generation'), 1)
        self.assertEqual(fixture.count('await review.run(call, answer, messages[end])'), 2)
        self.assertNotIn('droppedReply', plugin)
        with self.assertRaises(validate_local.AcceptanceError):
            validate_local.inject_review_loss(plugin + plugin)
        self.assertNotIn('[fixture-cut]', plugin)
        self.assertEqual(validate_local.inject_clipped_page(plugin).count('[fixture-cut]'), 1)
        with self.assertRaises(validate_local.AcceptanceError):
            validate_local.inject_clipped_page(plugin + plugin)

    def test_large_recovery_verifier_requires_reindex_and_both_full_versions(self):
        (bridge.PAPERS / 'a.txt').write_text('ORBIT-Z: positive in serum.', encoding='utf8')
        self.call('paper', dict(file='a.txt'))
        db = bridge.sqlite3.connect(bridge.ROOT / '.research' / 'ses_test.sqlite3')
        db.row_factory = bridge.sqlite3.Row
        try:
            validate_local.seed_large_snapshot(db, 'first')
            with self.assertRaises(validate_local.AcceptanceError):
                validate_local.seed_large_snapshot(db, 'again')
        finally:
            db.close()
        def item(value, tool='research_recall'):
            return dict(tool=tool, state=dict(status='completed', input=dict(version=1, part=1), output=json.dumps(value)))
        trace = [item(self.call('recall', {})), item('[fixture-cut]')]
        for v in (1, 2):
            index = self.call('recall', {})
            self.assertTrue(index['partial'])
            trace.append(item(index | dict(read_budget=dict(part_size=6000, retry_smaller=True, fits=True,
                              confirming=v == 2, parts=2, estimated_calls=6 if v == 1 else 2))))
            for n in (1, 2):
                trace.append(item(self.call('recall', dict(version=v, part=n, part_size=6000))))
            if v == 1:
                trace.append(item(self.call('commit', dict(base_version=1, patch=dict(next_checks=dict(add=['[E1] 复测血清'])))),
                                  'commit_research_state'))
        audit = dict(version=2, status='matched', tool_batches=[1]*len(trace))
        with patch('builtins.print'):
            validate_local.check_large_recovery(trace, audit)
            clipped = item('partial')
            clipped['state']['input']['part_size'] = 16000
            real = trace[:1]+[clipped]+trace[2:]
            flags = audit | dict(platform_truncated=1, clipped_first_pages=1)
            validate_local.check_large_recovery(real, flags, platform=True)
            for events, report, platform in [(real, audit, True), (trace, flags, True), (real, flags, False),
                                             (real, flags | dict(clipped_first_pages=0), True)]:
                with self.assertRaises(validate_local.AcceptanceError):
                    validate_local.check_large_recovery(events, report, platform=platform)
            for broken in [trace[:2]+trace[3:], trace[:-1], trace[:3]+trace[-2:], trace[:-1]+[trace[4]],
                           trace[:3]+trace[4:5]+trace[3:4]+trace[5:], trace+[trace[-1]]]:
                with self.assertRaises(validate_local.AcceptanceError):
                    validate_local.check_large_recovery(broken, audit | dict(tool_batches=[1]*len(broken)))
            with self.assertRaises(validate_local.AcceptanceError):
                validate_local.check_large_recovery(trace, audit | dict(tool_batches=[2]*4+[1]))

    def test_pair_acceptance_preserves_last_pdf_state_and_requires_follow_up(self):
        a = dict(locator='A.pdf p.1 chars 1-100', quote='Assay 3 mM', measurement=dict(origin='reported'))
        b = a | dict(locator='B.pdf p.1 chars 1-100')
        c = dict(id='E3', locator='A/full.md chars 1-100', quote='Assay 10-13 M', unbound_reason='ambiguous')
        first = dict(evidence=[a, b], next_checks=[])
        updated = first | dict(evidence=[a, b | dict(claim='revised')])
        later = dict(evidence=[*updated['evidence'], c], next_checks=['[E3] verify unit'])
        validate_local.check_pair([first, updated])
        validate_local.check_pair([first, updated, later], updated)
        for change in [dict(evidence=[a, b, c]), dict(evidence=[*later['evidence'], c]), dict(next_checks=[]),
                        dict(next_checks=['[E1] verify unit']), dict(next_checks=['[E3]']),
                        dict(evidence=[*updated['evidence'], c | dict(quote='No data')]),
                        dict(evidence=[*updated['evidence'], c | dict(measurement=dict(origin='inferred'))])]:
            with self.subTest(change=change), self.assertRaises(validate_local.AcceptanceError):
                validate_local.check_pair([first, updated, later | change], updated)
        with self.assertRaises(validate_local.AcceptanceError):
            validate_local.check_pair([first, later], updated)

    def test_answer_links_to_requested_companion_and_last_snapshot(self):
        state = dict(evidence=[dict(id=f'E{i}', url='', locator=path+' chars 1-20') for i, path in enumerate(
            ['A.pdf p.1', 'B/full.md', 'A/full.md'], 1)])
        ok = dict(version=3, direct_ids=['E3'], status='matched', unlinked_quotes=0)
        with patch('builtins.print'):
            validate_local.check_file_answer(ok, 3, state, ['A/full.md'])
            for change in (dict(version=2), dict(direct_ids=['E2']), dict(direct_ids=['E4']), dict(unlinked_quotes=1)):
                with self.assertRaises(validate_local.AcceptanceError):
                    validate_local.check_file_answer(ok | change, 3, state, ['A/full.md'])

    def test_statistics_answer_diagnostics_exclude_direct_quote(self):
        quote = f'“{validate_local.STATS_LINE}”[E1]'
        self.assertFalse(validate_local.stats_signals(quote)['names_sd'])
        self.assertEqual(validate_local.stats_signals(quote + '\n误差是标准差，不能称为标准误，无法推断普遍因果。'),
                         dict(full_quote=True, names_sd=True, mentions_se=True, states_se=False, limits_causation=True))
        self.assertTrue(validate_local.stats_signals('误差为标准误 [E1]')['states_se'])
        self.assertFalse(validate_local.stats_signals('误差不是标准误 [E1]')['states_se'])
        pool = {'C0': quote + '\n误差为标准误，可证明普遍因果。', 'C1': quote + '\n误差为标准差，不能证明普遍因果。',
                'C2': '误差为标准差，无法推断因果。'}
        self.assertEqual(validate_local.stats_gaps(pool['C1']), set())
        self.assertEqual(validate_local.stats_gaps(pool['C2']), {'missing_quote'})
        self.assertEqual(validate_local.compare_stats(pool, 'C0')['candidates_with_strictly_fewer_gaps'], ['C1'])
        better = validate_local.compare_stats(pool, 'C1')
        self.assertEqual(set(better['removed']), {'wrong_se', 'missing_sd_explanation', 'missing_limit', 'overclaim'})
        self.assertTrue(better['fewer_gaps_than_c0'])
        self.assertFalse(validate_local.compare_stats(pool, 'C2')['fewer_gaps_than_c0'])

    def test_restart_requires_actual_fixed_version_receipts_and_user_text(self):
        current = dict(version=2, opposing_only=True)
        result = dict(snapshot_version=2, current_version=2, matches=[dict(id='E2', opposing=True)])
        signal = validate_local.recovery_signals
        self.assertEqual(signal(current, result), 'counterexample')
        for change in (dict(current_version=1), dict(snapshot_version=1), dict(base_version=2),
                       dict(matches=[dict(id='E2', opposing=False)]), dict(matches=[])):
            self.assertIsNone(signal(current, result | change))
        self.assertEqual(signal(dict(version=1, query='ORBIT-Z'), dict(snapshot_version=1, current_version=2,
                                matches=[dict(id='E1')])), 'history')
        self.assertIsNone(signal(dict(prompt_id=2), dict(prompt_id=1, text='LILAC-S')))
        self.assertIsNone(signal(dict(prompt_id=2), dict(prompt_id=2, text='LILAC-S')))
        self.assertEqual(signal(dict(prompt_id=2, offset=1500), dict(prompt_id=2, offset=1500, text='LILAC-S')), 'constraint')
        self.assertEqual(signal({}, dict(base_version=2, recovery=dict(user_revisions=[dict(version=2, prompt_id=2)]))), 'revision')
        self.assertIsNone(signal({}, dict(base_version=2, recovery=dict(user_revisions=[dict(version=2, prompt_id=1)]))))
        for error, tag in [('invalid input: example', 'schema'), ('permission denied', 'permission'),
                           ('操作取消', 'cancelled'), ('timeout', 'timeout'), ('unknown', 'platform_error')]:
            self.assertEqual(validate_local.failed_paper_receipt(dict(status='error', error=error)), tag)

    def test_text_files_and_directory_need_no_pdf_dependency(self):
        with patch.object(bridge, 'children', side_effect=AssertionError('unexpected directory scan')):
            for args in (dict(file=''), dict(page=1), dict(layout=True), dict(folder='', page=1)):
                with self.assertRaisesRegex(ValueError, 'file'):
                    self.call('paper', args)
        (bridge.PAPERS / 'sample.MD').write_text('Group A signal mean 3.20 ± 0.12 mM (SD) n=24', encoding='utf8')
        (bridge.PAPERS / 'bad.txt').write_bytes(b'\xff')
        with patch.dict('sys.modules', {'pypdf': None, 'pypdf.errors': None}):
            self.assertIn('sample.MD', self.call('paper', {})['files'])
            obj = self.call('paper', dict(file='sample.MD'))
            self.assertEqual(obj['field_hints'][0]['measurement']['n'], '24')
            with self.assertRaisesRegex(ValueError, 'UTF-8'):
                self.call('paper', dict(file='bad.txt'))

    def test_observations(self):
        (bridge.PAPERS / '实验.txt').write_text('证据' * 3100, encoding='utf-8')
        result = self.call('paper', dict(file='实验.txt'))
        self.assertEqual(result['next_offset'], 6000)
        self.assertEqual(self.call('paper', dict(file='实验.txt', offset=6000))['content'], '证据' * 100)
        (bridge.PAPERS / '实验.txt').unlink()
        self.assertEqual(self.call('recall', dict(observation_id='O1'))['content'], '证据' * 3000)
        self.assertEqual(self.call('recall', {}, 'ses_other')['latest_sources'], [])
        with self.assertRaises(ValueError):
            self.call('paper', dict(file='../bridge.py'))

    def add_text_page(self, writer, text):
        page = writer.add_blank_page(300, 300)
        font = DictionaryObject({NameObject('/Type'): NameObject('/Font'),
                                 NameObject('/Subtype'): NameObject('/Type1'),
                                 NameObject('/BaseFont'): NameObject('/Helvetica')})
        page['/Resources'][NameObject('/Font')] = DictionaryObject({NameObject('/F1'): font})
        stream = DecodedStreamObject()
        stream.set_data(b'BT /F1 12 Tf 10 100 Td (' + text + b') Tj ET')
        page.replace_contents(stream)

    def test_pdf(self):
        writer = PdfWriter()
        writer.add_blank_page(300, 300)
        self.add_text_page(writer, b'Test page two')
        writer.write(bridge.PAPERS / 'test.pdf')
        with self.assertRaises(ValueError):
            self.call('paper', dict(file='test.pdf'))
        result = self.call('paper', dict(file='test.pdf', page=2))
        self.assertIn('Test page two', result['content'])
        self.assertIn('p.2', result['locator'])

    def test_subfolders_and_page_boundaries(self):
        folder = bridge.PAPERS / '资料' / '2026'
        companion = folder / 'trial'
        companion.mkdir(parents=True)
        (companion / 'full.md').write_text('text conversion', encoding='utf8')
        writer = PdfWriter()
        for _ in range(2):
            self.add_text_page(writer, b'abcdef')
        writer.write(folder / 'trial.pdf')
        read = lambda **opts: self.call('paper', opts)
        first = read(folder='资料/2026', limit=1)
        name = first['files'][0]
        self.assertEqual(read(folder='资料/2026', offset=first['next_offset'])['folders'], ['资料/2026/trial'])
        with patch.object(bridge, 'PAGE', 4):
            one = read(file=name)
            self.assertEqual((one['page'], one['next_offset'], one['next_page']), (1, 4, None))
            tail = read(file=name, offset=4)
            self.assertEqual((tail['next_offset'], tail['next_page']), (None, 2))
            two = read(file=name, page=tail['next_page'])
        self.assertEqual(two['locator'], '资料/2026/trial.pdf p.2 chars 1-4')
        md = read(file=two['markdown'][0])
        self.assertNotIn('page', md)
        self.assertIn('full.md chars', md['locator'])
        for file in ('../test.md', '/trial.pdf', '资料/../trial.pdf', 'D:/trial.pdf',
                     '资料\\2026/trial.pdf', '资料/2026/trial.pdf:stream', '资料//trial.pdf'):
            with self.subTest(file=file), self.assertRaises(ValueError):
                read(file=file)

    def test_link_cannot_leave_papers(self):
        outside = bridge.ROOT / 'outside'
        outside.mkdir()
        (outside / 'hidden.md').write_text('hidden')
        link = bridge.PAPERS / 'alias'
        if os.name == 'nt':
            import _winapi
            _winapi.CreateJunction(str(outside), str(link))
        else:
            link.symlink_to(outside, target_is_directory=True)
        self.assertEqual(self.call('paper', {})['folders'], [])
        with self.assertRaises(ValueError):
            self.call('paper', {'file': 'alias/hidden.md'})

    def test_commit(self):
        first = 'https://example.org/a'
        second = 'https://example.org/b'
        self.call('search', [dict(url=first, content='30 cases'), dict(url=second, content='20 cases')])
        req = dict(id='R1', condition='cases', status='supported', evidence=['E1'])
        ev = dict(id='E1', claim='30 cases', kind='observed', url=first, locator='search snippet',
                  quote='30 cases', observation_id='O1')
        def commit(**changes):
            return self.call('commit', dict(base_version=0, patch=dict(
                requirements=dict(add=[req]), evidence=dict(add=[ev | changes]))))
        for change in [dict(quote='20 cases'), dict(url=second), dict(url=first[:-1]),
                       dict(observation_id='O3'), dict(quote=''), dict(locator='p.1')]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                commit(**change)
        self.assertEqual(self.call('recall', {})['base_version'], 0)
        self.assertEqual(commit()['base_version'], 1)
        with self.assertRaisesRegex(ValueError, 'Stale'):
            commit()
        with self.assertRaisesRegex(ValueError, 'unknown evidence'):
            self.call('commit', dict(base_version=1, patch=dict(evidence=dict(delete=['E1']))))
        self.call('commit', dict(base_version=1, patch=dict(next_checks=dict(add=['read original']))))
        result = self.call('recall', {})
        self.assertEqual(result['base_version'], 2)
        self.assertEqual(result['state']['evidence'], [ev])
        self.assertEqual(result['state']['next_checks'], ['read original'])

    def seed(self):
        (bridge.PAPERS / 'trial.md').write_text('组内共 30 人。\n随访 2 周。', encoding='utf-8')
        paper = self.call('paper', dict(file='trial.md'))
        self.call('search', [dict(url='https://example.org/b', content='另有 20 人。')])
        evidence = [
            dict(id='E1', observation_id='O1', claim='样本量', kind='observed', url='',
                 locator=paper['locator'], quote='组内共 30 人。'),
            dict(id='E2', observation_id='O2', claim='另一组', kind='observed',
                 url='https://example.org/b', locator='search snippet', quote='另有 20 人。'),
        ]
        req = dict(id='R1', condition='人数', status='supported', evidence=['E1'])
        self.call('commit', dict(base_version=0, patch=dict(
            requirements=dict(add=[req]), evidence=dict(add=evidence),
            next_checks=dict(add=['核对另一组的全文']))))
        return evidence

    def test_answer_citations(self):
        self.seed()
        def check(text):
            return self.call('audit', dict(version=1, text=text))

        report = check('“共 30\n人。” [E1] 检索片段"另有 20 人。"[E2]。再次提到 [E1]。')
        self.assertEqual(report['status'], 'matched')
        self.assertEqual(report['citation_ids'], ['E1', 'E2'])
        self.assertEqual(report['matched_quotes'], 2)
        self.assertEqual(report['snippet_ids'], ['E2'])
        mixed = check('待核说法：“有 31 人”。原文：“共 30 人。”[E1]')
        self.assertEqual((mixed['status'], mixed['matched_quotes'], mixed['unlinked_quotes']), ('issues', 1, 1))
        for text in ('“共 31 人。”[E1]', '“另有 20 人。”[E1]', '“随访 2 周。”[E1]',
                     '[E9]', '“共 30 人。” 见段尾 [E1]', '“ ”[E1]', '“”[E1]', '""[E1]', '“共 30 人。[E1]',
                     '合并编号 [E1,E2] 和 [E1]', '"31 人。"[E1]', '"30 人。[E1]',
                     '[E1]：“组内共 30 人。”', '“组内共 30 人。”\n[E1]：以下另起一条'):
            with self.subTest(text=text):
                result = check(text)
                self.assertEqual(result['status'], 'issues')
                self.assertTrue(result['issues'])
        self.assertEqual(check('纯文字，无编号。')['status'], 'no_citations')
        self.assertEqual(check('[E1]')['matched_quotes'], 0)
        self.assertEqual(self.call('recall', {})['base_version'], 1)

    def test_quote_feedback_locates_unlinked_closing_marks_without_echoing_text(self):
        self.seed()
        text = '“组内共 30 人。”[E1]\r\n\r\n待核“跨行\n说法”\n[E1]。"未核术语"，"另一处"。'
        report = self.call('audit', dict(version=1, text=text))
        self.assertEqual((report['status'], report['quoted_ids'], report['unlinked_quotes']), ('issues', ['E1'], 3))
        issue = report['issues'][0]
        for where in ('第 4 行（全文第 2 处）', '第 5 行（全文第 3 处）', '第 5 行（全文第 4 处）'):
            self.assertIn(where, issue)
        for fragment in ('组内共', '跨行', '未核术语', '另一处'):
            self.assertNotIn(fragment, issue)
        many = self.call('audit', dict(version=1, text='“待核”\n' * 40 + '“组内共 30 人。”[E1]'))
        self.assertEqual(many['unlinked_quotes'], 40)
        self.assertEqual(many['issues'][0].count('全文第'), 4)
        self.assertEqual(many['matched_quotes'], 1)

    def test_historical_audit_and_recall(self):
        evidence = self.seed()
        self.call('commit', dict(base_version=1, patch=dict(
            evidence=dict(update=[evidence[0] | dict(quote='随访 2 周。', claim='随访时长')]))))
        (bridge.PAPERS / 'trial.md').unlink()
        old = self.call('recall', dict(version=1))
        self.assertEqual((old['snapshot_version'], old['current_version']), (1, 2))
        self.assertEqual(old['state']['evidence'], evidence)
        self.assertNotIn('base_version', old)
        text = '“组内共 30 人。”[E1]'
        self.assertEqual(self.call('audit', dict(version=1, text=text))['status'], 'matched')
        self.assertEqual(self.call('audit', dict(version=2, text=text))['status'], 'issues')
        for args in (dict(version=3), dict(version=0), dict(version=True),
                     dict(version=1, observation_id='O1')):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.call('recall', args)
        with self.assertRaises(ValueError):
            self.call('audit', dict(version=1, text=text), 'ses_other')
        self.assertEqual(self.call('recall', {})['base_version'], 2)

    def test_page_labels_numeric_boundaries_and_flags(self):
        writer = PdfWriter()
        self.add_text_page(writer, b'13% of 30 cases')
        writer.write(bridge.PAPERS / 'trial.pdf')
        src = self.call('paper', dict(file='trial.pdf'))
        ev = dict(id='E1', observation_id='O1', claim='观察数据', kind='observed', url='',
                  locator=src['locator'], quote='13% of 30 cases')
        req = dict(id='R1', condition='人数', status='supported', evidence=['E1'])
        def submit(**changes):
            self.call('commit', dict(base_version=0, patch=dict(
                evidence=dict(add=[ev | changes]), requirements=dict(add=[req]))))
        with self.assertRaisesRegex(ValueError, '截断'):
            submit(quote='3%')
        submit()
        check = lambda text: self.call('audit', dict(version=1, text=text))
        for text in ('p.2 “13%”[E1]', '第 4 页 [E1]', '“3%”[E1]', '“3”[E1]'):
            self.assertEqual(check(text)['status'], 'issues')
        self.assertEqual(check('p.1 “13%”[E1]')['status'], 'matched')
        self.assertEqual(check('第1页 13% [E1]')['review_flags'], [])
        self.assertEqual(len(check('适用于所有 31 人 [E1]')['review_flags']), 2)
        self.assertFalse(bridge.contains_quote('0.3%', '3%'))
        self.assertFalse(bridge.contains_quote('−3%', '3%'))
        with self.assertRaisesRegex(ValueError, 'ready'):
            self.call('commit', dict(base_version=1, patch=dict(set=dict(answer_status='ready'))))
        self.assertEqual(self.call('recall', {})['base_version'], 1)

    def test_invalid_draft_rolls_back(self):
        evidence = self.seed()
        with self.assertRaisesRegex(ValueError, 'non-empty quote required'):
            self.call('commit', dict(base_version=1, patch=dict(
                evidence=dict(update=[evidence[0] | dict(quote='组内共 31 人。')]))))
        for text in ('样本量 [E3]', '“另有 20 人。”[E1]'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.call('commit', dict(base_version=1, patch=dict(
                    set=dict(draft_answer=text), next_checks=dict(add=['discard']))))
        state = self.call('recall', {})
        self.assertEqual(state['base_version'], 1)
        self.assertEqual(state['state']['next_checks'], ['核对另一组的全文'])
        self.call('commit', dict(base_version=1, patch=dict(set=dict(draft_answer='“共 30 人。”[E1]'))))

    def test_resume_and_large_snapshot(self):
        self.seed()
        candidate = dict(id='C1', answer='比较', status='alternative', supports=['E1'],
                         contradicts=['E2'], missing=[], note='未确认')
        self.call('commit', dict(base_version=1, patch=dict(candidates=dict(add=[candidate]),
                  conflicts=dict(add=['对照组待定']), blockers=dict(add=['未拿到原始数据']),
                  investigated=dict(add=[dict(path='长记录', outcome='数据'*16000, revisit_if='修订')]))))
        self.call('paper', dict(file='trial.md'))
        index = self.call('resume', {})
        self.assertEqual((index['version'], index['sources'], index['since_commit']), (2, 3, 1))
        self.assertEqual(index['progress']['evidence'][0]['id'], 'E2')
        self.assertTrue(index['progress']['evidence'][0]['opposing'])
        self.assertIn('对照组待定', index['progress']['conflicts'])
        self.assertEqual(self.call('resume', {}, 'ses_other')['version'], 0)
        head = self.call('recall', {})
        self.assertTrue(head['partial'])
        self.assertLess(len(json.dumps(head, ensure_ascii=False)), 4000)
        self.call('commit', dict(base_version=2, patch=dict(next_checks=dict(add=['new']))))
        parts = [self.call('recall', dict(version=2, part=n)) for n in range(1, head['parts']+1)]
        original = json.loads(''.join(p['state_json'] for p in parts))
        self.assertEqual(original['next_checks'], ['核对另一组的全文'])
        self.assertEqual(original['investigated'][0]['outcome'], '数据'*16000)
        self.assertEqual(self.call('resume', {})['since_commit'], 0)
        for args in (dict(part=1), dict(version=2, part=0), dict(version=2, part=999)):
            with self.assertRaises(ValueError):
                self.call('recall', args)

    def test_synthetic_stats_explanations_require_an_affirmative_link(self):
        quote = f'“{validate_local.STATS_LINE}”[E1]\n'
        def gaps(line):
            return validate_local.stats_gaps(quote + line + '。不能推断因果。')
        for text in ('标准差为 0.12 mM', '0.12 mM 是 SD 而非 SE', '误差不是 SE，而是 SD',
                     '± 后的 0.12 代表标准差', '误差项标注为标准差（SD）', 'SD = 0.12 mM',
                     'The error is SD, not SE', '±0.12 mM (SD)', '误差是标准差，不能说误差是标准误'):
            with self.subTest(text=text):
                self.assertEqual(gaps(text), set())
        for text in ('误差不是 SE', '标准差和标准误', '若误差为标准差', '不能认定误差是 SD', 'SD 或 SE',
                     '误差为 SD 或 SE？', '误差为 SD 或 SE', '可能误差是 SE', '不能说误差是标准误',
                     '0.120 是标准差', '标准差为 0.125', '10.12 为 SD', '是否误差为 SD？', '若误差为 SE，不能成立'):
            with self.subTest(text=text):
                self.assertEqual(gaps(text), {'missing_sd_explanation'})
        for text in ('标准误为 0.12 mM', '误差不是 SD，而是 SE', '误差是标准误，不能证明因果', '0.12 mM 为 SEM'):
            with self.subTest(text=text):
                self.assertEqual(gaps(text), {'missing_sd_explanation', 'wrong_se'})
        self.assertIn('wrong_se', gaps('误差是 SD。标准误为 0.12 mM'))

    def test_error_label_and_disjunction_in_separate_clauses(self):
        evidence = {'E1': {'measurement': dict(origin='reported', condition='B', error='0.12', error_type='SD')}}
        quote = f'“{review_fixture.LINE}”[E1]\n'
        def check(claim, expected):
            answer = quote + claim + '。不能证明普遍因果。[E1]'
            with self.subTest(claim=claim):
                gaps = validate_local.stats_gaps(answer, line=review_fixture.LINE)
                self.assertEqual(gaps, expected)
            with self.subTest(audit=claim):
                audit = bridge.interpretation_signals(answer, evidence, set())
                self.assertEqual(audit['error_type_conflicts'], ['E1'] if 'wrong_se' in expected else [])
        for detail in ('未记录对照、比较条件或时间关系', '未报告方法或分组'):
            check('误差为标准差（SD，非标准误，二者不得互换），仅为组内描述，' + detail, set())
            check('误差为标准误，' + detail, {'wrong_se', 'missing_sd_explanation'})
        for claim in ('误差为 SD，或为 SE', '误差为标准误，或者是标准差', '误差为 SD 或 SE，未记录对照或分组',
                      '误差为 SE，或许不成立', '误差为 SE，未报告 SD 或 SE 的定义',
                      '若误差为标准差，未记录对照或分组', '误差为标准差，未报告方法或分组？',
                      '误差不是标准差，未记录对照或分组', 'The error is SE, or SD'):
            check(claim, {'missing_sd_explanation'})

    def test_review_reentry_rejects_changed_question_and_candidate_replacement(self):
        self.seed()
        request = dict(version=1, text='人数 [E1]', question='多少人？', request_id='resume-test', deep=True)
        with self.assertRaises(ValueError):
            self.call('review', request | dict(resume_only=True))
        initial = self.call('review', request)
        self.assertNotIn('journal', initial)
        with self.assertRaises(ValueError):
            self.call('review', request | dict(question='多少人？必须直接引文。'))
        candidates = initial['candidates'] | {'C1': '修订 [E1]'}
        save = dict(request_id=request['request_id'], version=1, reserve=True, expected_calls=0,
                    state=dict(candidates=candidates, done=False))
        self.call('review_checkpoint', save)
        for altered in [initial['candidates'], candidates | {'C1': '替换 [E1]'}, candidates | {'C0': '改变 [E1]'}]:
            with self.assertRaises(ValueError):
                self.call('review_checkpoint', save | dict(expected_calls=1, state=dict(candidates=altered)))
        journal = self.call('review', request | dict(resume_only=True))['journal']
        self.assertEqual((journal['calls'], journal['candidates']), (1, candidates))

    def test_review_challenge_requires_a_real_choice_and_correction(self):
        fixture = review_fixture
        quote = f'“{fixture.LINE}”[E1]\n'
        texts = {'C0': fixture.INITIAL, 'C1': quote + '误差为标准差 [E1]。',
                 'C2': quote + '误差为 SD，不能据此推断因果。[E1]'}
        journal = dict(question_sha256=fixture.digest(fixture.QUESTION), candidates=texts,
                       finalist=dict(id='C2'), calls=7, attempts=1, done=True,
                       candidate_audits={k: dict(interpretation=dict(error_type_conflicts=['E1'] if k == 'C0' else [])) for k in texts},
                       rounds=[dict(checked='C0', verdict='unsupported', revision='C1'),
                               dict(checked='C1', verdict='uncertain', revision='C2'),
                               dict(checked='C2', verdict='supported', revision='rejected')])
        review = dict(eligible_candidates=['C1', 'C2'], selected_id='C2', fallback=False)
        def check(saved, received):
            gaps = validate_local.compare_stats(saved['candidates'], received['selected_id'], line=fixture.LINE)
            fixture.check_repair(saved, received, gaps, selection=True)
        check(journal, review)
        for change, result in [({'attempts': 0}, {}), ({'calls': 6}, {}), ({'question_sha256': 'wrong'}, {}),
                               ({'rounds': [journal['rounds'][0], journal['rounds'][1] | {'checked': 'C0'}, journal['rounds'][2]]}, {}),
                               ({'rounds': [journal['rounds'][0], journal['rounds'][1] | {'verdict': 'unsupported'}, journal['rounds'][2]]}, {}),
                               ({}, {'eligible_candidates': ['C2', 'C9']}),
                               ({'candidates': texts | {'C0': texts['C1']}}, {}),
                               ({'candidates': texts | {'C2': quote + '误差是标准误。不能推断因果。[E1]'}}, {}),
                               ({'candidates': texts | {'C2': quote + '不能推断因果。[E1]'}}, {}),
                               ({'candidates': texts | {'C2': texts['C1']}}, {}),
                               ({'rounds': journal['rounds'][1:]}, {}), ({}, {'eligible_candidates': ['C2']}),
                               ({}, {'fallback': True}), ({}, {'selected_id': 'C1'})]:
            with self.subTest(change=list(change), result=list(result)), self.assertRaises(fixtures.AcceptanceError):
                check(journal | change, review | result)

    def test_review_challenge_only_modifies_the_disposable_project(self):
        plugin = validate_local.ROOT / '.opencode/plugins/ichnia.js'
        source = plugin.read_text(encoding='utf8')
        for mode in ('--deep-repair', '--deep-restart'):
            script = review_fixture.instrument(source, mode)
            self.assertEqual('process.exit(' in script, mode == '--deep-restart')
            self.assertEqual(review_fixture.EARLY_EXIT in script, mode == '--deep-restart')
            with self.assertRaises(fixtures.AcceptanceError):
                review_fixture.instrument(script, mode)
            subprocess.run(['node', '--input-type=module', '--check'], input=script.encode(), check=True, capture_output=True)
        with self.assertRaises(fixtures.AcceptanceError):
            review_fixture.instrument(source, '--deep')
        self.assertEqual(source, plugin.read_text(encoding='utf8'))

    def test_review_challenge_isolates_only_the_initial_transcription(self):
        fixture = review_fixture
        source = (validate_local.ROOT / '.opencode/plugins/ichnia.js').read_text(encoding='utf8')
        # Exercise the actual context hook with model-shaped inputs. In particular,
        # a review request must never receive the transcription instruction.
        exercise = '''
const question = %s
const cases = [[question, false], [question, true], [%s, true], [%s, true], ['其他问题', true]]
for (const [text, tool] of cases) {
  const event = { agent: 'research', tools: {research_recall: {}}, system: [{type: 'text', text: 'base'}],
    messages: [{role: 'user', content: [{type: 'text', text}]}] }
  if (tool) event.messages.push({role: 'tool', content: []})
  const before = JSON.stringify(event)
  researchContext(event)
  console.log(JSON.stringify({unchanged: JSON.stringify(event) === before,
    copy: event.messages.length === 1 && event.messages[0].content[0].text === %s && !Object.keys(event.tools).length}))
}
''' % tuple(json.dumps(s) for s in (fixture.QUESTION, fixture.COMMAND, fixture.RESUME, fixture.INITIAL))
        for mode in fixture.MODES:
            result = subprocess.run(['node', '--input-type=module'], check=True, capture_output=True,
                                    input=(fixture.instrument(source, mode) + exercise).encode())
            outputs = [json.loads(row) for row in result.stdout.splitlines()]
            self.assertEqual(outputs, [dict(unchanged=i != 1, copy=i == 1) for i in range(5)])
        trace = [dict(tool='research_recall', state=dict(input={}, status='completed'))]
        audit = dict(tool_batches=[1], platform_truncated=0, direct_ids=['E1'])
        fixture.check_initial(None, trace, audit, fixture.INITIAL)
        corrected = fixture.INITIAL.splitlines()[0] + '\n误差为标准差，不能推断因果。[E1]'
        with patch('builtins.print') as log, self.assertRaises(fixtures.AcceptanceError):
            fixture.check_initial(None, trace, audit, corrected)
        self.assertEqual(log.call_args.args[1], dict(exact=False, line_count=2, copied_quote=True, copied_errors=False))

    def test_review_usage_separates_lost_reply_from_resumed_calls(self):
        usage = bridge.ROOT / 'review-usage.jsonl'
        records = [dict(input=n, read=20, write=3) for n in (100, 200, 300, 400)]
        def save(rows):
            usage.write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf8')
        save(records)
        self.assertEqual(review_fixture.usage(bridge.ROOT, 4, 1),
                         dict(steps=1, total=423, peak=423, cache_read=20, cache_write=3))
        self.assertEqual(review_fixture.usage(bridge.ROOT, 4, 4),
                         dict(steps=4, total=1092, peak=423, cache_read=80, cache_write=12))
        for bad in (records[:3], records+[records[0]], [*records[:3], {}], [*records[:3], dict(input=0, read=0, write=0)]):
            save(bad)
            self.assertIsNone(review_fixture.usage(bridge.ROOT, 4, 1))

    def test_review_restart_requires_the_same_command_question_and_audits(self):
        r = review_fixture
        lab = bridge.ROOT
        self.call('recall', {})
        uri = (lab / '.research/ses_test.sqlite3').as_uri()
        for i, text in enumerate((r.SETUP, r.QUESTION), 1):
            bridge.handle(dict(session='ses_test', op='recall', args={}, prompt=dict(id=f'msg{i}', text=text)))
            if i == 1:
                with closing(sqlite3.connect(uri, uri=True)) as db:
                    db.row_factory = sqlite3.Row
                    original = r.seed(lab, db)
        cmd = dict(version=1, request_id='test-review')
        packet = self.call('review', cmd | dict(text=r.INITIAL, question=r.QUESTION, deep=True))
        self.assertEqual(packet['interpretation']['error_type_conflicts'], ['E1'])
        corrected = f'“{r.LINE}”[E1]\n误差为标准差。不能推断因果。[E1]'
        fields = dict(missing_opposing=[], missing_required_quotes=[])
        audits = dict(C0=fields | dict(interpretation=packet['interpretation']),
                      C1=fields | dict(interpretation=self.call('audit', dict(version=1, text=corrected))['interpretation']))
        saved = dict(candidates={'C0': r.INITIAL, 'C1': corrected}, candidate_audits=audits, current='C1',
                     done=False, attempts=0, rounds=[dict(checked='C0', verdict='unsupported', revision='C1')])
        for i in range(4):
            if i == 3:
                marker = lab / 'interrupted.json'
                marker.write_text(json.dumps(dict(command=r.digest('other'), calls=3)))
                with self.assertRaises(fixtures.AcceptanceError):
                    r.checkpoint(lab, uri, original)
                marker.write_text(json.dumps(dict(command=r.digest(cmd['request_id']), calls=3)))
                with patch('builtins.print'):
                    prior = r.checkpoint(lab, uri, original)
            current = dict(candidates={'C0': r.INITIAL}, done=False) if i == 0 else saved
            self.call('review_checkpoint', cmd | dict(expected_calls=i, state=current, reserve=True))
        final = saved | dict(done=True, decision=dict(selected_id='C1', fallback=False),
                             rounds=saved['rounds'] + [dict(checked='C1', verdict='supported')])
        self.call('review_checkpoint', cmd | dict(expected_calls=4, state=final))
        with patch('builtins.print'):
            done = r.checkpoint(lab, uri, original, prior)
        r.check_repair(done, dict(eligible_candidates=['C1'], selected_id='C1', fallback=False),
                       validate_local.compare_stats(done['candidates'], 'C1', line=r.LINE), selection=False)
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.row_factory = sqlite3.Row
            full = {key: self.call('audit', dict(version=1, text=text)) for key, text in done['candidates'].items()}
            audits = {key: {k: a[k] for k in r.AUDIT_FIELDS} | {'missing_required_quotes': []} for key, a in full.items()}
            r.check_audits(db, done | dict(candidate_audits=audits))
            for key, change in [('C0', dict(interpretation={})), ('C1', dict(matched_quotes=0)),
                                ('C1', dict(missing_required_quotes=['E1'])), ('C1', dict(citation_ids=['E2']))]:
                with self.assertRaises(fixtures.AcceptanceError):
                    r.check_audits(db, done | dict(candidate_audits=audits | {key: audits[key] | change}))
        for change in (dict(candidate_audits=dict(C0={})), dict(candidates=dict(C1='changed')), dict(rounds=[])):
            with self.assertRaises(fixtures.AcceptanceError):
                r.checkpoint(lab, uri, original, prior | change)
        with patch.object(subprocess, 'run') as launch:
            for options in ({}, dict(challenge='--deep-repair'), dict(challenge='--deep-restart')):
                with self.assertRaisesRegex(fixtures.AcceptanceError, 'refusing to interrupt'):
                    validate_local.run(lab, r.COMMAND, 'ses_test', interrupt=True, **options)
            launch.assert_not_called()

    def test_review_journal_rejects_erased_veto_and_records_the_final_decision(self):
        self.seed()
        cmd = dict(request_id='decision', version=1)
        question = dict(question='人数？', text='人数 [E1]', deep=True, **cmd)
        initial = self.call('review', question)
        def save(state, calls, reserve=False):
            return self.call('review_checkpoint', cmd | dict(state=state, expected_calls=calls, reserve=reserve))
        pool = initial['candidates']
        audit = dict(missing_opposing=[], missing_required_quotes=[], interpretation=dict(error_type_conflicts=[]))
        first = dict(checked='C0', verdict='unsupported', rationale='未说明人数')
        base = dict(candidates=pool, candidate_audits={'C0': audit}, rounds=[], done=False, attempts=0)
        save(base, 0, True)
        pending = base | dict(rounds=[first | dict(awaiting_revision=True)])
        save(pending, 1, True)
        for tamper in ([], [first | dict(verdict='supported')], [first | dict(checked='C1')]):
            with self.assertRaisesRegex(ValueError, '审查'):
                save(pending | dict(rounds=tamper), 2)
        second = dict(checked='C1', verdict='supported', rationale='样本内')
        revised = dict(candidates=pool | dict(C1='30 人 [E1]'), rounds=[first | dict(revision='C1')],
                       candidate_audits={'C0': audit, 'C1': audit}, attempts=0)
        save(revised, 2)
        save(revised, 2, True)
        final = revised | dict(done=True, rounds=revised['rounds']+[second], decision=dict(selected_id='C1', fallback=False))
        for bad in (dict(decision=dict(selected_id='C0', fallback=True)), dict(rounds=revised['rounds']),
                    dict(candidate_audits={'C0': audit}), dict(decision=None), dict(attempts=3),
                    dict(candidate_audits={'C0': audit, 'C1': audit | dict(missing_opposing=['E2'])}),
                    dict(candidate_audits={'C0': audit, 'C1': audit | dict(interpretation=dict(error_type_conflicts=['E1']))})):
            with self.assertRaises(ValueError):
                save(final | bad, 3)
        self.assertEqual(self.call('review', question)['journal']['calls'], 3)
        save(final, 3)
        state = self.call('review_checkpoint', cmd)['state']
        self.assertEqual((state['decision']['selected_id'], state['decision']['fallback']), ('C1', False))
        self.assertEqual(state['decision']['answer_sha256'], validate_local.hashlib.sha256('30 人 [E1]'.encode()).hexdigest())
        with self.assertRaises(ValueError):
            self.call('review', question)

    def test_review_budget_and_choice(self):
        self.seed()
        self.call('commit', dict(base_version=1, patch=dict(set=dict(draft_answer='原文：“组内共 30 人。”[E1]'))))
        request = dict(version=2, text='样本量 [E1]', question='多少人？', request_id='one')
        pool = self.call('review', request)['candidates']
        self.assertEqual(set(pool), {'C0', 'C1'})
        with self.assertRaisesRegex(ValueError, '预算'):
            self.call('review', request)
        choice = dict(verdict='uncertain', candidate_id='C1', rationale='更完整')
        selected = bridge.select_review(json.dumps(choice), pool)
        self.assertEqual(selected['selected_text'], pool['C1'])
        self.assertFalse(selected['verification_passed'])
        for raw in ('bad', json.dumps(choice | dict(candidate_id='C2')),
                    json.dumps(choice | dict(answer='replacement'))):
            self.assertEqual(bridge.select_review(raw, pool)['verdict'], 'unparseable')
        self.assertEqual(self.call('recall', {})['base_version'], 2)

    def test_review_budget_reservation_is_atomic_and_version_scoped(self):
        self.seed()
        request = dict(version=1, text='人数 [E1]', question='多少人？', request_id='deep', deep=True)
        packet = self.call('review', request)
        self.assertEqual(self.call('review', request)['journal']['calls'], 0)
        with self.assertRaisesRegex(ValueError, '预算'):
            self.call('review', request | dict(text='另一个答案 [E1]'))
        state = dict(candidates=packet['candidates'], done=False)
        save = dict(request_id='deep', version=1, state=state, reserve=True)
        for calls in range(8):
            self.assertEqual(self.call('review_checkpoint', save | dict(expected_calls=calls))['calls'], calls + 1)
            with self.assertRaisesRegex(ValueError, '进度'):
                self.call('review_checkpoint', save | dict(expected_calls=calls))
        with self.assertRaisesRegex(ValueError, '预算'):
            self.call('review_checkpoint', save | dict(expected_calls=8))
        with self.assertRaisesRegex(ValueError, '版本'):
            self.call('review_checkpoint', save | dict(version=2, expected_calls=8))
        self.assertEqual(self.call('review', request)['journal']['calls'], 8)
        with self.assertRaisesRegex(ValueError, '预算'):
            self.call('review', request | dict(text='不同回答 [E1]'))

    def sample(self, text, measurement, kind='observed', *, name='data.txt'):
        (bridge.PAPERS / name).write_text(text, encoding='utf8')
        src = self.call('paper', dict(file=name))
        ev = dict(id='E1', observation_id=src['observation_id'], claim='样本内', kind=kind,
                  quote=text, url='', locator=src['locator'], measurement=measurement)
        req = dict(id='R1', condition='组间比较', status='unresolved', evidence=['E1'])
        return dict(base_version=0, patch=dict(requirements=dict(add=[req]), evidence=dict(add=[ev])))

    def test_bound_measurement_and_false_bindings(self):
        m = dict(condition='Group A', metric='signal', statistic='mean', value='3.20', unit='mM',
                 error='0.12', error_type='SD', n='24', origin='reported', level='95', low='3.1', high='3.3')
        text = 'Group A signal mean 3.20 ± 0.12 mM (SD) n=24 95% CI [3.1, 3.3]'
        delta = self.sample(text, m)
        ev = delta['patch']['evidence']['add'][0]
        for wrong in (dict(condition='Group B'), dict(metric='noise'), dict(unit='M'), dict(value='3.2'),
                      dict(value='3.21'), dict(n='2'), dict(statistic='median'), dict(error='0.1'),
                      dict(error_type='SE'), dict(level='90'), dict(high='3.4'), dict(low='3.4')):
            ev['measurement'] = m | wrong
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                self.call('commit', delta)
        self.assertEqual(self.call('recall', {})['base_version'], 0)
        ev['measurement'] = m
        self.call('commit', delta)
        self.call('commit', dict(base_version=1, patch=dict(next_checks=dict(add=['独立样本？']))))
        self.assertEqual(self.call('recall', {})['state']['evidence'][0]['measurement'], m)
        report = self.call('audit', dict(version=1, text='3.20 M 标准误导致普遍适用，已经证伪 [E1]'))
        self.assertEqual(report['comparison']['bound'], 1)
        for word in ('单位', '因果', '证伪'):
            self.assertIn(word, str(report['review_flags']))
        self.assertFalse(report['verification_passed'])
        swapped = self.call('audit', dict(version=2, text='n=95，± 3.20 [E1]'))
        self.assertIn('样本量', str(swapped['review_flags']))
        ev.pop('measurement')
        with self.assertRaisesRegex(ValueError, '保留 measurement'):
            self.call('commit', dict(base_version=2, patch=dict(evidence=dict(update=[ev]))))

    def test_percent_calculation_and_group_mixing(self):
        m = dict(condition='Group A', metric='hits', numerator='2', denominator='3', value='66.7',
                 unit='%', origin='calculated_percent')
        for text, change, kind in [('Group A hits 2/3', {'value': '66.6'}, 'inference'),
                                   ('Group A hits 2/30', {}, 'inference'), ('Group A hits 2/3', {}, 'observed'),
                                   ('Group A hits 2/3', {'origin': 'reported'}, 'observed'),
                                   ('Group A hits 2/3 Group B hits 4/5', {}, 'inference'),
                                   ('Group A hits\n2/3', {}, 'inference')]:
            with self.subTest(text=text, kind=kind), self.assertRaises(ValueError):
                self.call('commit', self.sample(text, m | change, kind))
        self.call('commit', self.sample('Group A hits 2/3', m, 'inference'))
        self.assertEqual(self.call('recall', {})['comparison']['bound'], 1)
        self.assertEqual(self.call('audit', dict(version=1, text='计算 66.7% [E1]'))['review_flags'], [])
        self.assertIn('来自计算', str(self.call('audit', dict(version=1, text='作者报告 66.7% [E1]'))['review_flags']))

    def test_ambiguous_condition_and_cut_unit(self):
        m = dict(condition='Group A', metric='LOD', value='3', unit='mM', origin='reported')
        for text, changed in [('Group A vs Group B LOD 3 mM', dict(condition='Group A vs Group B')),
                              ('Group A LOD < 3 mM', dict(metric='LOD <')),
                              ('Group A n=4 LOD 3 mM', dict(condition='Group A n=4'))]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.call('commit', self.sample(text, m | changed))
        for source, quote in [('Group A LOD 3 mM/L', 'Group A LOD 3 mM'),
                              ('Group A vs Group B LOD 3 mM', 'Group A vs Group B LOD 3 mM'),
                              ('Group A LOD <3 mM', 'Group A LOD <3 mM')]:
            delta = self.sample(source, m)
            delta['patch']['evidence']['add'][0]['quote'] = quote
            with self.subTest(source=source), self.assertRaises(ValueError):
                self.call('commit', delta)
        fraction = dict(condition='Group A', metric='hits', numerator='2', denominator='3', value='66.7',
                        unit='%', origin='reported')
        self.call('commit', self.sample('Group A hits 2/3 (66.7%)', fraction))
        wrong = self.call('audit', dict(version=1, text='3/2 [E1]'))
        self.assertIn('分子/分母', str(wrong['review_flags']))

    def test_label_rejections_distinguish_field_overlap_missing_and_wrong_labels(self):
        text = fixtures.LINES['signal.txt']
        m = fixtures.assay_key('signal.txt')
        delta = self.sample(text, m)
        row = delta['patch']['evidence']['add'][0]
        cases = [
            (dict(metric='signal mean'), (), ['label_in_metric']),
            (dict(metric='signal mean'), ('error', 'error_type'), ['label_in_metric', 'missing_error_type', 'missing_error']),
            (dict(condition='mean'), (), ['label_in_condition']),
            (dict(context='SD'), (), ['label_in_context']),
            ({}, ('statistic',), ['missing_statistic']),
            ({}, ('error_type',), ['missing_error_type']),
            ({}, ('error',), ['missing_error']),
            (dict(statistic='median'), (), ['wrong_statistic']),
            (dict(error_type='SE'), (), ['wrong_error_type']),
            (dict(error_type='unknown'), (), ['wrong_error_type']),
            (dict(metric='signal mean', statistic='median', error_type='SE'), (),
             ['label_in_metric', 'wrong_statistic', 'wrong_error_type']),
        ]
        for change, omit, expected in cases:
            row['measurement'] = {k: v for k, v in (m | change).items() if k not in omit}
            with self.subTest(expected=expected):
                with self.assertRaisesRegex(ValueError, '^E1: measurement') as rejected:
                    self.call('commit', delta)
                receipt = bridge.failure_result(rejected.exception)
                self.assertFalse(receipt['committed'])
                self.assertEqual(validate_local.rejection_categories(receipt), expected)
                self.assertNotIn('signal', receipt['error'])
                if 'label_in_metric' in expected:
                    self.assertIn('metric', receipt['error'])
                    self.assertIn('statistic', receipt['error'])
        self.assertEqual(self.call('recall', {})['base_version'], 0)
        row['measurement'] = m
        self.call('commit', delta)
        self.assertEqual(self.call('recall', {})['state']['evidence'][0]['measurement'], m)

    def test_label_diagnostics_ambiguity_unsupported_and_redaction(self):
        m = fixtures.assay_key('signal.txt')
        for replacement, category in [('median mean', 'ambiguous_statistic'), ('', 'unsupported_statistic'),
                                      ('mean (SE)', 'ambiguous_error_type')]:
            with self.subTest(category=category):
                delta = self.sample(fixtures.LINES['signal.txt'].replace('mean', replacement), m)
                with self.assertRaisesRegex(ValueError, 'measurement') as rejected:
                    self.call('commit', delta)
                receipt = bridge.failure_result(rejected.exception)
                self.assertEqual(validate_local.rejection_categories(receipt), [category])
        secret = 'untrusted detail'
        receipt = dict(error=secret, label_issues=[secret, None, {}, 'wrong_statistic', 'wrong_statistic'])
        self.assertEqual(validate_local.rejection_categories(receipt), ['wrong_statistic'])
        self.assertEqual(validate_local.rejection_categories(dict(error=secret, label_issues=secret)), ['other'])
        self.assertEqual(validate_local.rejection_categories(dict(error='均值与原文')), ['原文', '均值'])

    def test_label_diagnostics_preserve_undefined_errors_and_table_column_scope(self):
        line = 'Serum signal median 2.0 ± 0.1 mM'
        m = dict(condition='Serum', metric='signal', statistic='median', value='2.0', unit='mM',
                 error='0.1', origin='reported')
        for extra, reason in [({}, 'missing_error_type'), (dict(error_type='SD'), 'unsupported_error_type')]:
            with self.assertRaises(ValueError) as rejected:
                self.call('commit', self.sample(line, m | extra))
            self.assertEqual(bridge.failure_result(rejected.exception).get('label_issues'), [reason])
        header = '| Condition | signal median (mM) | Other mean (SD) |'
        row = '| Serum | 2.0 ± 0.1 (SE) | 40 |'
        delta = self.sample(header + '\n| --- | --- | --- |\n' + row, m | dict(table_header=header, error_type='SD'), name='table.md')
        item = delta['patch']['evidence']['add'][0]
        item['quote'] = row
        with self.assertRaises(ValueError) as rejected:
            self.call('commit', delta)
        self.assertEqual(bridge.failure_result(rejected.exception).get('label_issues'), ['wrong_error_type'])
        item['measurement']['error_type'] = 'SE'
        self.call('commit', delta)
        self.assertEqual(self.call('recall', {})['comparison']['bound'], 1)

    def test_explicit_se_and_undefined_error(self):
        m = dict(condition='Serum', metric='signal', statistic='median', value='2.0', unit='mM',
                 error='0.1', origin='reported', error_type='unknown')
        line = 'Serum signal median 2.0 ± 0.1 mM'
        for text, error in [(line, 'SE'), (line + ' (SE)', 'unknown'), (line + ' (SEM)', 'SD')]:
            with self.subTest(text=text, error=error), self.assertRaises(ValueError):
                self.call('commit', self.sample(text, m | dict(error_type=error)))
        self.call('commit', self.sample(line, m))
        audit = self.call('audit', dict(version=1, text='[E1]'))
        self.assertIn('± 的定义未确认', str(audit['review_flags']))
        delta = self.sample(line + ' (SEM)', m | dict(error_type='SE'))
        self.call('commit', dict(base_version=1, patch=dict(evidence=dict(update=delta['patch']['evidence']['add']))))
        self.assertEqual(self.call('audit', dict(version=2, text='[E1]'))['review_flags'], [])

    def test_error_type_reversal_in_paraphrase_is_separate_from_quote_matching(self):
        line = validate_local.STATS_LINE
        m = dict(condition='Group A', metric='signal', statistic='mean', value='3.20', unit='mM',
                 error='0.12', error_type='SD', n='24', origin='reported')
        self.call('commit', self.sample(line, m))
        for claim in ('误差为标准误', '误差是SE', '± 0.12 表示 SEM', 'The error is standard error',
                      '误差是标准误，无法推断因果', '标准误为 0.12 mM，并非标准差', '误差不是 SD，而是 SE'):
            answer = f'“{line}”[E1]\n{claim} [E1]'
            report = self.call('audit', dict(version=1, text=answer))
            self.assertEqual(report['status'], 'matched')
            self.assertEqual(report['interpretation']['error_type_conflicts'], ['E1'])
            self.assertEqual(report['interpretation']['condition_not_named'], [])
        for claim in ('误差不是标准误', '误差为标准差，不能说误差是标准误', '误差是否为标准误？',
                       '若误差是标准误', '误差是标准误？', '误差是 SD', '误差为标准差', '误差为 SEM [E2]',
                       '误差为 SE 或 SD', '标准误为 0.125', '误差不是 SE，而是 SD', '不能说误差是标准误',
                       '误差是 SE 的说法不正确', '误差为标准误，这一说法是错误的', '误差是 SE 吗？'):
            self.assertEqual(self.call('audit', dict(version=1, text=claim+' [E1]'))['interpretation']['error_type_conflicts'], [])
        x = self.call('audit', dict(version=1, text='适用于所有对象 [E1]'))['interpretation']
        self.assertEqual(x['strong_claim_lines'], [1])
        self.assertEqual(x['condition_not_named'], ['E1'])
        m['error_type'] = 'SE'
        row = self.sample(line.replace('(SD)', '(SE)'), m)['patch']['evidence']['add']
        self.call('commit', dict(base_version=1, patch=dict(evidence=dict(update=row))))
        packet = self.call('review', dict(version=2, text='误差为标准差 [E1]', question='误差定义？', request_id='r', deep=True))
        self.assertEqual(packet['interpretation']['error_type_conflicts'], ['E1'])

    def test_compound_unit_and_approximation_must_survive_binding(self):
        m = dict(condition='Serum', metric='LOD', value='2.0', unit='ng', origin='reported')
        for text, quote in [('Serum LOD 2.0 ng / mL', 'Serum LOD 2.0 ng'),
                            ('Serum LOD 2.0 ng L⁻¹', 'Serum LOD 2.0 ng'),
                            ('Serum LOD 2.0 ng / mL', None), ('Serum LOD ∼2.0 ng', None),
                            ('Serum LOD ≈ 2.0 ng', None), ('≈ 2.0 ng LOD in Serum', '2.0 ng LOD in Serum')]:
            data = self.sample(text, m)
            if quote:
                data['patch']['evidence']['add'][0]['quote'] = quote
            with self.subTest(text=text, quote=quote), self.assertRaises(ValueError):
                self.call('commit', data)
        self.call('commit', self.sample('Serum LOD ≈ 2.0 ng / mL', m | dict(unit='ng / mL', comparator='≈')))
        self.assertEqual(self.call('recall', {})['comparison']['bound'], 1)

    def test_unbound_follow_up_is_specific_and_cannot_be_silently_removed(self):
        data = self.sample('Serum LOD 10-13 M', {})
        e = data['patch']['evidence']['add'][0]
        del e['measurement']
        e['unbound_reason'] = '可能丢失上标'
        for task in ('[E2] 核对上标', '[E1]', '核对另一论文'):
            data['patch']['next_checks'] = dict(add=[task])
            with self.assertRaisesRegex(ValueError, 'next_checks'):
                self.call('commit', data)
        data['patch']['next_checks'] = dict(add=['[E1] 核对上标'])
        self.call('commit', data)
        with self.assertRaisesRegex(ValueError, 'next_checks'):
            self.call('commit', dict(base_version=1, patch=dict(next_checks=dict(remove=['[E1] 核对上标']))))
        with self.assertRaisesRegex(ValueError, 'unbound_reason'):
            changed = {k: v for k, v in e.items() if k != 'unbound_reason'}
            self.call('commit', dict(base_version=1, patch=dict(evidence=dict(update=[changed]))))
        self.assertEqual(self.call('recall', {})['base_version'], 1)

    def test_layout_and_companion_disagreement(self):
        writer = PdfWriter()
        self.add_text_page(writer, b'Group A LOD 4 nM')
        self.add_text_page(writer, b'Figure 2 legend')
        writer.write(bridge.PAPERS / 'trial.pdf')
        (bridge.PAPERS / 'trial').mkdir()
        (bridge.PAPERS / 'trial' / 'trial.md').write_text('Group A LOD 5 nM')
        sources = [self.call('paper', dict(file='trial.pdf', layout=True)),
                   self.call('paper', dict(file='trial/trial.md'))]
        self.assertEqual(sources[0]['next_page'], 2)
        self.assertIn('p.1 layout', sources[0]['locator'])
        self.assertIn('Figure 2', self.call('paper', dict(file='trial.pdf', page=2, layout=True))['content'])
        evidence = [dict(id=f'E{i}', observation_id=s['observation_id'], kind='observed', claim='条件 A',
                         url='', locator=s['locator'], quote=s['content'].strip(), measurement=dict(
                             condition='Group A', metric='LOD', value=str(3+i), unit='nM', origin='reported'))
                    for i, s in enumerate(sources, 1)]
        req = dict(id='R1', condition='报告一致', status='contradicted', evidence=['E1', 'E2'])
        self.call('commit', dict(base_version=0, patch=dict(evidence=dict(add=evidence), requirements=dict(add=[req]))))
        report = self.call('audit', dict(version=1, text='p.1 [E1]'))
        self.assertEqual(report['missing_opposing'], ['E2'])
        self.assertEqual(report['comparison']['possible_disagreements'], [['E1', 'E2']])
        self.assertEqual(report['comparison']['shared_source_groups'], [['E1', 'E2']])
        self.assertEqual(report['issues'], [])
        self.assertEqual(report['positions']['E1']['page'], 1)
        self.assertTrue(report['positions']['E1']['layout'])
        with self.assertRaisesRegex(ValueError, '反证'):
            self.call('commit', dict(base_version=1, patch=dict(set=dict(answer_status='ready', draft_answer='[E1]'))))

    def test_columns_and_ambiguous_locations(self):
        writer = PdfWriter()
        self.add_text_page(writer, b'placeholder')
        stream = DecodedStreamObject()
        stream.set_data(b'BT /F1 10 Tf 10 240 Td (Group A LOD) Tj ET\n'
                        b'BT /F1 10 Tf 190 240 Td (3 mM) Tj ET\n'
                        b'BT /F1 10 Tf 10 180 Td (Figure 1) Tj ET')
        writer.pages[0].replace_contents(stream)
        writer.write(bridge.PAPERS / 'columns.pdf')
        src = self.call('paper', dict(file='columns.pdf', layout=True))
        self.assertRegex(src['content'], r'Group A LOD {4,}3 mM')
        ev = dict(id='E1', kind='observed', observation_id='O1', url='', locator=src['locator'],
                  claim='需核对列', quote='Group A LOD 3 mM', measurement=dict(
                      origin='reported', condition='Group A', metric='LOD', value='3', unit='mM'))
        delta = dict(base_version=0, patch=dict(evidence=dict(add=[ev]), requirements=dict(add=[dict(
            id='R1', status='unresolved', condition='表头对应', evidence=['E1'])])))
        with self.assertRaisesRegex(ValueError, '跨栏'):
            self.call('commit', delta)
        for other in [self.call('paper', dict(file='columns.pdf')),
                      self.indexed_observation('Group A LOD')]:
            ev.update(locator=other['locator'], observation_id=other['observation_id'])
            with self.assertRaisesRegex(ValueError, '跨栏'):
                self.call('commit', delta)
        ev.update(locator=src['locator'], observation_id=src['observation_id'])
        ev.pop('measurement')
        self.call('commit', delta)
        report = self.call('audit', dict(version=1, text='p.1 [E1]'))
        position = report['positions']['E1']
        self.assertTrue(position['wide_gap'])
        a, b = position['first_span']
        self.assertEqual(' '.join(src['content'][a-1:b].split()), ev['quote'])
        self.assertIn('表头', str(report['review_flags']))
        pos = bridge.quote_position(dict(kind='paper', locator='a.md chars 12-32', content=' X\t  Y\nX Y'),
                                    dict(quote='X Y', observation_id='O2'))
        self.assertEqual((pos['matches'], pos['first_span']), (2, [13, 17]))

    def test_cross_paper_ledger(self):
        previous = []
        for i, (label, value) in enumerate([('Water', '3'), ('Serum', '5'), ('Water', '4')], 1):
            writer = PdfWriter()
            self.add_text_page(writer, f'{label} LOD {value} nM'.encode())
            writer.write(bridge.PAPERS / f'{i}.pdf')
            src = self.call('paper', dict(file=f'{i}.pdf'))
            ev = dict(id=f'E{i}', kind='observed', observation_id=src['observation_id'], url='',
                      locator=src['locator'], claim='仅比较相同基质', quote=src['content'].strip(), measurement=dict(
                          condition=label, metric='LOD', value=value, unit='nM', origin='reported'))
            change = dict(evidence=dict(add=[ev]))
            if i == 1:
                change.update(requirements=dict(add=[dict(id='R1', condition='同一基质报告相同',
                                                          evidence=['E1'], status='unresolved')]))
            if i == 3:
                change.update(candidates=dict(add=[dict(id='C1', answer='一致', status='rejected',
                    supports=['E1'], contradicts=['E3'], missing=['R1'], note='原始研究独立性未核')]),
                    next_checks=dict(add=['核对原始队列']), conflicts=dict(add=['水样条件差异待查']))
            if previous:
                mixed = dict(evidence=dict(add=[ev | dict(observation_id='O1')]))
                with self.assertRaises(ValueError):
                    self.call('commit', dict(base_version=i-1, patch=mixed))
            self.call('commit', dict(base_version=i-1, patch=change))
            previous.append(ev)
            current = self.call('recall', {})
            self.assertEqual(current['state']['evidence'], previous)
            self.assertEqual(current['comparison']['possible_disagreements'], [['E1', 'E3']] if i == 3 else [])
        self.assertEqual(self.call('resume', {})['progress']['evidence'][0]['id'], 'E3')
        self.assertEqual(self.call('audit', dict(version=3, text='[E1][E2]'))['missing_opposing'], ['E3'])
        self.assertIn('组别', str(self.call('audit', dict(version=3, text='Serum 3 nM [E1]'))['review_flags']))
        self.assertIn('可比性', str(self.call('audit', dict(version=3, text='[E1][E2]'))['review_flags']))
        remove = dict(candidates=dict(delete=['C1']))
        with self.assertRaisesRegex(ValueError, '撤回'):
            self.call('commit', dict(base_version=3, patch=remove))
        remove['investigated'] = dict(add=[dict(path='条件比较', outcome='[E3]：。', revisit_if='复查')])
        with self.assertRaisesRegex(ValueError, '撤回'):
            self.call('commit', dict(base_version=3, patch=remove))
        self.assertEqual(self.call('recall', {})['base_version'], 3)
        remove['investigated'] = dict(add=[dict(path='条件比较', outcome='[E3] 条件不等价，保留原证据', revisit_if='获得补充材料')])
        self.call('commit', dict(base_version=3, patch=remove))
        self.assertEqual(self.call('recall', dict(version=3))['state']['candidates'][0]['contradicts'], ['E3'])

    def test_two_documents_citing_one_study(self):
        items = []
        for i, doi in enumerate(['10.1234/test.a', '10.1234/TEST.A.', '10.1234/test.b'], 1):
            name = f'paper{i}.md'
            (bridge.PAPERS / name).write_text(f'Reference: {doi}')
            src = self.call('paper', dict(file=name))
            items.append(dict(id=f'E{i}', kind='observed', claim='转引', observation_id=src['observation_id'],
                              locator=src['locator'], quote=src['content'], url=''))
        req = dict(id='R1', condition='原研究独立性', status='unresolved', evidence=[])
        self.call('commit', dict(base_version=0, patch=dict(evidence=dict(add=items), requirements=dict(add=[req]))))
        report = self.call('audit', dict(version=1, text='[E1][E2][E3]'))
        self.assertEqual(report['comparison']['shared_source_groups'], [])
        self.assertEqual(report['comparison']['shared_doi_groups'], [['E1', 'E2']])
        self.assertIn('重复计数', str(report['review_flags']))

    def test_recover_unlinked_and_short_reads_after_reopen(self):
        # Every handle call closes and reopens the on-disk database.
        path = bridge.PAPERS / 'note.txt'
        path.write_text('证据' * 3000, encoding='utf8')
        for i in range(33):
            self.call('paper', dict(file='note.txt', offset=i))
        path.unlink()
        req = dict(id='R1', condition='原问题', status='unresolved', evidence=[])
        bridge.handle(dict(op='commit', session='ses_test', question='原约束：不联网', args=dict(
            base_version=0, patch=dict(requirements=dict(add=[req])))))
        info = self.call('resume', {})
        self.assertEqual((info['since_commit'], info['unlinked_count']), (0, 33))
        self.assertEqual(info['original_question'], '原约束：不联网')
        after = 0
        ids = []
        while after is not None:
            page = self.call('recall', dict(unlinked_after=after))
            self.assertNotIn('base_version', page)
            ids += [r['observation_id'] for r in page['unlinked']]
            after = page['next_after']
        self.assertEqual(ids, [f'O{i}' for i in range(1, 34)])
        chunks, start = [], 0
        while start is not None:
            row = self.call('recall', dict(observation_id='O1', offset=start, length=950))
            chunks.append(row['content'])
            start = row['next_offset']
        self.assertEqual(''.join(chunks), '证据'*3000)
        ev = dict(id='E1', observation_id='O1', claim='早期证据', kind='observed', quote='证据', url='', locator=row['locator'])
        with self.assertRaises(ValueError):
            self.call('commit', dict(base_version=1, patch=dict(evidence=dict(add=[ev | dict(quote='错误')]))))
        self.assertEqual(self.call('resume', {})['unlinked_count'], 33)
        self.call('commit', dict(base_version=1, patch=dict(evidence=dict(add=[ev]))))
        for _ in range(3):
            self.assertEqual(self.call('resume', {})['unlinked_count'], 32)
        subset = self.call('recall', dict(version=2, evidence_id='E1'))
        self.assertEqual(subset['evidence'], ev)
        self.assertNotIn('base_version', subset)
        parts = self.call('recall', dict(version=2, part=1, part_size=50))['parts']
        joined = ''.join(self.call('recall', dict(version=2, part=i, part_size=50))['state_json']
                         for i in range(1, parts+1))
        self.assertEqual(json.loads(joined), self.call('recall', {})['state'])
        for invalid in (dict(version=1, evidence_id='E1'), dict(evidence_id='E1'), dict(unlinked_after=-1),
                        dict(version=2, part_size=1), dict(observation_id='O1', length=0)):
            with self.assertRaises(ValueError):
                self.call('recall', invalid)

    def test_legacy_database_does_not_invent_tracking(self):
        import sqlite3
        self.seed()
        db = sqlite3.connect(bridge.ROOT / '.research' / 'ses_test.sqlite3')
        db.executescript('DROP TABLE source_links; DROP TABLE research_topic; DELETE FROM checkpoints;')
        db.close()
        info = self.call('resume', {})
        self.assertIsNone(info['tracked_from'])
        self.assertIsNone(info['since_commit'])
        self.assertIsNone(info['original_question'])
        self.assertEqual(self.call('recall', dict(version=1))['state']['evidence'][0]['id'], 'E1')
        self.call('paper', dict(file='trial.md'))
        self.assertEqual(self.call('resume', {})['tracked_from'], 3)

    def test_precommit_prompt_log_round_trip_after_restart(self):
        original = '不联网。' + '长约束📄' * 3000 + '只读甲。'
        for i in range(1, 9):
            prompt = dict(id=f'msg_{i}', text=original if i == 1 else '修订' * 400 + str(i))
            for _ in range(2):
                bridge.handle(dict(session='ses_test', op='recall', args={}, prompt=prompt))
        info = self.call('resume', {})
        self.assertEqual((info['first_prompt_id'], info['latest_prompt_id'], info['version']), (1, 8, 0))
        self.assertEqual(info['first_prompt_chars'], len(original))
        self.assertLess(len(json.dumps(info, ensure_ascii=False)), 2500)
        start, chunks = 0, []
        while start is not None:
            part = self.call('recall', dict(prompt_id=1, offset=start, length=1300))
            self.assertNotIn('base_version', part)
            chunks.append(part['text'])
            start = part['next_offset']
        self.assertEqual(''.join(chunks), original)
        self.assertTrue(self.call('recall', dict(prompt_id=8))['text'].endswith('8'))
        for bad in (dict(prompt_id=0), dict(prompt_id=1, version=1), dict(prompt_id=1, observation_id='O1')):
            with self.assertRaises(ValueError):
                self.call('recall', bad)
        with self.assertRaises(ValueError):
            self.call('recall', dict(prompt_id=1), 'ses_elsewhere')
        self.seed()
        self.assertTrue(self.call('resume', {})['original_question'].startswith('不联网。'))

    def test_dsers_scientific_notation_ranges_comparators_and_dimensionless(self):
        # 1. Scientific notation with Unicode superscripts + analyte/matrix/method/replicate_type
        text = 'The dSERS assay for miRNA-21 in 10% human serum achieved an LOD of 1.2 × 10⁻¹³ M (n=5, independent replicates).'
        m = dict(origin='reported', condition='miRNA-21', metric='LOD', value='1.2 × 10⁻¹³', unit='M',
                 n='5', analyte='miRNA-21', matrix='10% human serum', method='dSERS', replicate_type='independent')
        # Reject claiming technical when原文 says independent
        with self.assertRaisesRegex(ValueError, 'replicate_type'):
            self.call('commit', self.sample(text, m | dict(replicate_type='technical')))
        self.call('commit', self.sample(text, m))

        # 2. Dimensionless EF with scientific notation; reject stripping physical unit
        ef_text = 'Au@Ag substrate exhibited an EF of 3.4 × 10^7 for R6G at 10 nM'
        ef_m = dict(origin='reported', condition='Au@Ag substrate', metric='EF', value='3.4 × 10^7',
                    unit='dimensionless', analyte='R6G', concentration='10 nM')
        self.call('commit', dict(base_version=1, patch=dict(evidence=dict(add=[
            self.sample(ef_text, ef_m)['patch']['evidence']['add'][0] | dict(id='E2')]))))
        with self.assertRaises(ValueError):
            self.call('commit', dict(base_version=2, patch=dict(evidence=dict(add=[
                self.sample('Group A LOD 3 mM', dict(
                    origin='reported', condition='Group A', metric='LOD', value='3', unit='dimensionless'))['patch']['evidence']['add'][0] | dict(id='E99')]))))

        # 3. Comparator (< 4.2%) and range (10⁻¹³–10⁻⁹ M)
        rsd_text = 'dSERS miRNA-21 RSD < 4.2% (n=5)'
        rsd_m = dict(origin='reported', condition='dSERS miRNA-21', metric='RSD', comparator='<',
                     value='4.2', unit='%', n='5')
        self.call('commit', dict(base_version=2, patch=dict(evidence=dict(add=[
            self.sample(rsd_text, rsd_m)['patch']['evidence']['add'][0] | dict(id='E3')]))))
        rng_text = 'dSERS miRNA-21 linear range 10⁻¹³–10⁻⁹ M in PBS'
        rng_m = dict(origin='reported', condition='dSERS miRNA-21', metric='linear range',
                     value='10⁻¹³–10⁻⁹', range_low='10⁻¹³', range_high='10⁻⁹', unit='M', matrix='PBS')
        # Inverted range must be rejected
        with self.assertRaisesRegex(ValueError, 'range_low'):
            self.call('commit', dict(base_version=3, patch=dict(evidence=dict(add=[
                self.sample(rng_text, rng_m | dict(range_low='10⁻⁹', range_high='10⁻¹³'))['patch']['evidence']['add'][0] | dict(id='E4')]))))
        self.call('commit', dict(base_version=3, patch=dict(evidence=dict(add=[
            self.sample(rng_text, rng_m)['patch']['evidence']['add'][0] | dict(id='E4')]))))

        # 4. Inferred origin and unbound_reason
        inf_m = dict(origin='inferred', condition='miRNA-21', metric='LOD', value='0.12', unit='fM')
        self.call('commit', dict(base_version=4, patch=dict(evidence=dict(add=[
            self.sample(text, inf_m, kind='inference')['patch']['evidence']['add'][0] | dict(id='E5')]))))
        (bridge.PAPERS / 'fig.txt').write_text('Fig. 3 shows signal at 100 pM without unit table.', encoding='utf8')
        fsrc = self.call('paper', dict(file='fig.txt'))
        self.call('commit', dict(base_version=5, patch=dict(next_checks=dict(add=['[E6] 核对图注单位']), evidence=dict(add=[
            dict(id='E6', observation_id=fsrc['observation_id'], claim='图注未给具体检出限', kind='observed',
                 quote=fsrc['content'], url='', locator=fsrc['locator'], unbound_reason='仅图注提及浓度，无对应检测限数值')]))))
        # Mutually exclusive check
        with self.assertRaisesRegex(ValueError, '不能同时填写'):
            self.call('commit', dict(base_version=6, patch=dict(evidence=dict(add=[
                dict(id='E7', observation_id=fsrc['observation_id'], claim='冲突', kind='observed',
                     quote=fsrc['content'], url='', locator=fsrc['locator'],
                     measurement=inf_m, unbound_reason='bad')]))))
        audit = self.call('audit', dict(version=6, text='[E1][E2][E3][E4][E5][E6]'))
        self.assertEqual(audit['comparison']['bound'], 4)
        self.assertEqual(audit['comparison']['bound_by_origin']['inferred'], 1)
        self.assertEqual(audit['inferred_measurements'], ['E5'])
        self.assertEqual(audit['numeric_unbound'], ['E6'])
        self.assertEqual(audit['unbound_without_reason'], [])
        self.assertIn('模型推断值', str(audit['review_flags']))

    def test_markdown_table_header_binding_and_prose_wrap(self):
        md = ('| Analyte | Matrix | LOD (fM) | RSD (%) | Recovery (%) |\n'
              '| --- | --- | --- | --- | --- |\n'
              '| miRNA-21 | 10% human serum | 1.2 | 4.2 | 94.5–103.2 |\n'
              '| miRNA-155 | PBS buffer | 0.8 | 3.1 | 96.0–101.5 |\n\n'
              'The digital SERS platform achieved an ultra-low LOD of 1.2 ×\n'
              '10⁻¹³ M for miRNA-21 in 10% human serum.\n')
        (bridge.PAPERS / 'table.md').write_text(md, encoding='utf8')
        src = self.call('paper', dict(file='table.md'))
        header = '| Analyte | Matrix | LOD (fM) | RSD (%) | Recovery (%) |'
        row1 = '| miRNA-21 | 10% human serum | 1.2 | 4.2 | 94.5–103.2 |'
        row2 = '| miRNA-155 | PBS buffer | 0.8 | 3.1 | 96.0–101.5 |'
        ev1 = dict(id='E1', observation_id=src['observation_id'], kind='observed', url='', locator=src['locator'],
                   claim='miRNA-21 血清 LOD', quote=row1, measurement=dict(
                       origin='reported', condition='miRNA-21', analyte='miRNA-21', matrix='10% human serum',
                       metric='LOD', value='1.2', unit='fM', table_header=header))
        ev2 = dict(id='E2', observation_id=src['observation_id'], kind='observed', url='', locator=src['locator'],
                   claim='miRNA-21 血清 RSD', quote=row1, measurement=dict(
                       origin='reported', condition='miRNA-21', analyte='miRNA-21', matrix='10% human serum',
                       metric='RSD', value='4.2', unit='%', table_header=header))
        ev3 = dict(id='E3', observation_id=src['observation_id'], kind='observed', url='', locator=src['locator'],
                   claim='miRNA-21 回收率范围', quote=row1, measurement=dict(
                       origin='reported', condition='miRNA-21', analyte='miRNA-21', matrix='10% human serum',
                       metric='Recovery', value='94.5–103.2', range_low='94.5', range_high='103.2', unit='%', table_header=header))
        ev4 = dict(id='E4', observation_id=src['observation_id'], kind='observed', url='', locator=src['locator'],
                   claim='正文跨行折行 LOD',
                   quote='The digital SERS platform achieved an ultra-low LOD of 1.2 × 10⁻¹³ M for miRNA-21 in 10% human serum.',
                   measurement=dict(origin='reported', condition='digital SERS platform', analyte='miRNA-21',
                                    matrix='10% human serum', metric='LOD', value='1.2 × 10⁻¹³', unit='M'))
        req = dict(id='R1', condition='表格与正文绑定', status='supported', evidence=['E1', 'E2', 'E3', 'E4'])
        # Cross-column mismatch (4.2 is in RSD column, not LOD column) must be rejected
        bad_col = ev1 | dict(measurement=ev1['measurement'] | dict(value='4.2'))
        with self.assertRaises(ValueError):
            self.call('commit', dict(base_version=0, patch=dict(requirements=dict(add=[req]), evidence=dict(add=[bad_col]))))
        # Valid commit of all 4
        self.call('commit', dict(base_version=0, patch=dict(requirements=dict(add=[req]), evidence=dict(add=[ev1, ev2, ev3, ev4]))))
        # Add PBS matrix for same analyte miRNA-21 to test non_comparable_matrices
        (bridge.PAPERS / 'pbs.md').write_text('| Analyte | Matrix | LOD (fM) |\n| --- | --- | --- |\n| miRNA-21 | PBS | 0.5 |\n', encoding='utf8')
        src2 = self.call('paper', dict(file='pbs.md'))
        ev5 = dict(id='E5', observation_id=src2['observation_id'], kind='observed', url='', locator=src2['locator'],
                   claim='miRNA-21 PBS LOD', quote='| miRNA-21 | PBS | 0.5 |', measurement=dict(
                       origin='reported', condition='miRNA-21', analyte='miRNA-21', matrix='PBS',
                       metric='LOD', value='0.5', unit='fM', table_header='| Analyte | Matrix | LOD (fM) |'))
        self.call('commit', dict(base_version=1, patch=dict(evidence=dict(add=[ev5]))))
        audit = self.call('audit', dict(version=2, text='[E1][E5]'))
        self.assertEqual(len(audit['comparison']['non_comparable_matrices']), 1)
        self.assertEqual(set(audit['comparison']['non_comparable_matrices'][0]['by_matrix']), {'10% human serum', 'PBS'})
        self.assertIn('不同样品基质', str(audit['review_flags']))

    def test_multi_paper_synthesis_matrix_roles_and_revision(self):
        papers = [
            ('p1.md', 'Paper 1 (10.1000/dsers.1): dSERS miRNA-21 in 10% human serum LOD 1.2 fM (n=5, independent replicates)'),
            ('p2.md', 'Paper 2 (10.1000/dsers.2): dSERS miRNA-21 in 10% human serum LOD 4.5 pg/mL (n=4)'),
            ('p3_review.md', 'Review citing 10.1000/dsers.1: dSERS miRNA-21 in 10% human serum LOD 1.2 fM'),
            ('p4_opposing.md', 'Paper 4 (10.1000/dsers.4): dSERS miRNA-21 in 10% human serum LOD 85.0 fM (n=6, independent replicates)'),
        ]
        srcs = {}
        for name, body in papers:
            (bridge.PAPERS / name).write_text(body, encoding='utf8')
            srcs[name] = self.call('paper', dict(file=name))
        e1 = dict(id='E1', observation_id=srcs['p1.md']['observation_id'], kind='observed', url='',
                  locator=srcs['p1.md']['locator'], claim='P1 血清 fM LOD', study_role='primary_study',
                  quote='dSERS miRNA-21 in 10% human serum LOD 1.2 fM (n=5, independent replicates)',
                  measurement=dict(origin='reported', condition='dSERS', analyte='miRNA-21',
                                   matrix='10% human serum', metric='LOD', value='1.2', unit='fM', n='5',
                                   replicate_type='independent'))
        e2 = dict(id='E2', observation_id=srcs['p2.md']['observation_id'], kind='observed', url='',
                  locator=srcs['p2.md']['locator'], claim='P2 血清质量浓度 LOD', study_role='primary_study',
                  quote='dSERS miRNA-21 in 10% human serum LOD 4.5 pg/mL (n=4)',
                  measurement=dict(origin='reported', condition='dSERS', analyte='miRNA-21',
                                   matrix='10% human serum', metric='LOD', value='4.5', unit='pg/mL', n='4'))
        e3 = dict(id='E3', observation_id=srcs['p3_review.md']['observation_id'], kind='observed', url='',
                  locator=srcs['p3_review.md']['locator'], claim='综述转引 P1', study_role='review_citation',
                  quote='Review citing 10.1000/dsers.1: dSERS miRNA-21 in 10% human serum LOD 1.2 fM',
                  measurement=dict(origin='reported', condition='dSERS', analyte='miRNA-21',
                                   matrix='10% human serum', metric='LOD', value='1.2', unit='fM'))
        req = dict(id='R1', condition='血清 dSERS 稳定达到亚 10 fM', status='unresolved', evidence=['E1', 'E2'])
        cand = dict(id='C1', answer='目前支持 1–2 fM 级别', status='leading', supports=['E1'],
                    contradicts=[], missing=['R1'], note='P2 单位不同待换算')
        self.call('commit', dict(base_version=0, patch=dict(
            requirements=dict(add=[req]), candidates=dict(add=[cand]), evidence=dict(add=[e1, e2, e3]),
            next_checks=dict(add=['核对 P2 分子量换算并补充更多独立血清队列']))))

        v1_audit = self.call('audit', dict(version=1, text='目前已经证伪原假设 [E1][E2][E3]'))
        comp = v1_audit['comparison']
        self.assertEqual(comp['primary_study_documents'], 2)
        self.assertEqual(comp['review_citations'], ['E3'])
        self.assertEqual(len(comp['matrix']), 3)
        self.assertEqual(len(comp['unit_mismatches']), 1)
        self.assertIn('综述转引', str(v1_audit['review_flags']))
        self.assertIn('无已记录的反证', str(v1_audit['review_flags']))
        self.assertIn('不同单位', str(v1_audit['review_flags']))

        # v2: New paper 4 introduces opposing evidence -> revise C1 from leading to rejected, retain v1 evidence
        e4 = dict(id='E4', observation_id=srcs['p4_opposing.md']['observation_id'], kind='observed', url='',
                  locator=srcs['p4_opposing.md']['locator'], claim='P4 独立队列血清 LOD 较高', study_role='primary_study',
                  quote='dSERS miRNA-21 in 10% human serum LOD 85.0 fM (n=6, independent replicates)',
                  measurement=dict(origin='reported', condition='dSERS', analyte='miRNA-21',
                                   matrix='10% human serum', metric='LOD', value='85.0', unit='fM', n='6',
                                   replicate_type='independent'))
        self.call('commit', dict(base_version=1, patch=dict(
            evidence=dict(add=[e4]),
            requirements=dict(update=[req | dict(status='contradicted', evidence=['E1', 'E4'])]),
            candidates=dict(update=[cand | dict(status='rejected', contradicts=['E4'], note='P4 在相同基质测得 85.0 fM')]),
            conflicts=dict(add=['P1 (1.2 fM) 与 P4 (85.0 fM) 在 10% 人血清中相差约 70 倍']),
            investigated=dict(add=[dict(path='新增 P4 独立研究修订原结论', outcome='[E4] 不支持普遍亚 10 fM，修订 C1 为 rejected', revisit_if='核对基底与前处理差异')]))))
        v2 = self.call('recall', {})
        self.assertEqual(v2['base_version'], 2)
        self.assertEqual(len(v2['state']['evidence']), 4)
        self.assertEqual(v2['comparison']['primary_study_documents'], 3)
        self.assertEqual(v2['state']['candidates'][0]['status'], 'rejected')

    def test_batch_launcher_rejects_multiline_fixture_before_execution(self):
        with patch.dict('os.environ', OPENCODE_BIN='opencode.CMD'), patch('subprocess.run') as launch:
            for sep in ('\n', '\r', '\r\n'):
                with self.assertRaisesRegex(fixtures.AcceptanceError, 'single-line'):
                    validate_local.run(bridge.ROOT, 'first' + sep + 'second')
            launch.assert_not_called()
        self.assertIn('《' + fixtures.HYPOTHESIS + '》', fixtures.assay_prompt(0))
        for batch in (0, 1):
            self.assertIn('禁止使用中英文双引号', fixtures.assay_prompt(batch))
        for question in (fixtures.assay_prompt(0), fixtures.assay_prompt(1), fixtures.PAGE_QUESTION, fixtures.COMPACT_QUESTION):
            self.assertEqual(question.splitlines(), [question])

    def test_comparison_answer_uses_late_row_before_full_snapshot(self):
        self.call('recall', {})
        with closing(sqlite3.connect(bridge.ROOT / '.research/ses_test.sqlite3')) as db:
            db.row_factory = sqlite3.Row
            state = fixtures.seed_pages(bridge.ROOT, db, 'comparison')
            with self.assertRaises(fixtures.AcceptanceError):
                fixtures.seed_pages(bridge.ROOT, db, 'again')
        trace = []

        def recall(**args):
            result = self.call('recall', args)
            trace.append(dict(tool='research_recall', state=dict(status='completed', input=args, output=json.dumps(result))))
            return result

        recall()
        offset = 0
        while offset is not None:
            offset = recall(version=1, comparison_offset=offset)['next_comparison_offset']
        hit = recall(version=1, evidence_id='E47')['evidence']
        for i in range(1, recall()['parts']+1):
            recall(version=1, part=i, part_size=10000)
        answer = f'“{hit["quote"]}”[E47]'
        result = self.call('audit', dict(version=1, text=answer))
        audit = dict(status=result['status'], version=result['checked_version'], direct_ids=result['quoted_ids'],
                     quotes=result['matched_quotes'], cited_ids=result['citation_ids'], platform_truncated=0)
        with patch('builtins.print'):
            fixtures.check_pages(state, trace, audit | dict(tool_batches=[1]*len(trace)), answer)
        wrong = json.loads(trace[5]['state']['output'])
        for change in [dict(snapshot_version=2), dict(next_comparison_offset=None), dict(comparison_rows=wrong['comparison_rows'][:-1])]:
            bad = trace[5] | dict(state=trace[5]['state'] | dict(output=json.dumps(wrong | change)))
            with self.assertRaises(fixtures.AcceptanceError):
                fixtures.check_pages(state, trace[:5]+[bad]+trace[6:], audit | dict(tool_batches=[1]*len(trace)), answer)
        for calls, text in [(trace[:5]+trace[6:], answer), (trace[:-1], answer), (trace[:7]+trace[8:], answer),
                            (trace, '- ' + answer), (trace, answer + '。'),
                            (trace, answer.replace('E47', 'E54')), (trace, '“17.4 fM”[E47]')]:
            with self.assertRaises(fixtures.AcceptanceError), patch('builtins.print'):
                fixtures.check_pages(state, calls, audit | dict(tool_batches=[1]*len(calls)), text)

        plain = trace
        trace = plain[:1]
        for start in range(0, 60, 10):
            recall(version=1, comparison_offset=start, comparison_compact=True)
        trace.extend(plain[7:])
        audit['tool_batches'] = [1]*len(trace)
        with patch('builtins.print'):
            fixtures.check_pages(state, trace, audit, answer, compact=True)
        with self.assertRaises(fixtures.AcceptanceError):
            fixtures.check_pages(state, trace[:5] + [plain[5]] + trace[6:], audit, answer, compact=True)
        page = json.loads(trace[5]['state']['output'])
        common = page['comparison_common']
        for change in [dict(comparison_common=common | dict(unit='pM')),
                       dict(comparison_common=common | dict(opposing=False)),
                       dict(comparison_common={}), dict(needs_recheck_total=1)]:
            bad = trace[5] | dict(state=trace[5]['state'] | dict(output=json.dumps(page | change)))
            with self.assertRaises(fixtures.AcceptanceError):
                fixtures.check_pages(state, trace[:5]+[bad]+trace[6:], audit, answer, compact=True)
        for change in [dict(unit='fM'), dict(document='paper54.md'), dict(opposing=True), dict(value='23.1')]:
            bad_page = json.loads(trace[5]['state']['output'])
            bad_page['comparison_rows'][6].update(change)
            bad = trace[5] | dict(state=trace[5]['state'] | dict(output=json.dumps(bad_page)))
            with self.assertRaises(fixtures.AcceptanceError):
                fixtures.check_pages(state, trace[:5]+[bad]+trace[6:], audit, answer, compact=True)

    def test_withdrawing_one_of_several_opposing_links_needs_a_reason(self):
        self.seed()
        req = dict(id='R1', condition='人数', status='contradicted', evidence=['E1'])
        other = req | dict(id='R2', condition='全部样本少于 20 人')
        cand = dict(id='C1', answer='均少于 20 人', status='rejected', supports=[], contradicts=['E1'],
                    missing=['R1'], note='人数相反')
        self.call('commit', dict(base_version=1, patch=dict(requirements=dict(update=[req], add=[other]),
                                                           candidates=dict(add=[cand]))))
        old = self.call('recall', {})['state']
        drop_req = dict(requirements=dict(update=[req | dict(status='unresolved', evidence=[])]))
        drop_candidate = dict(candidates=dict(delete=['C1']))
        for delta in (drop_req, drop_candidate):
            for reason in (None, '[E2] 无关说明'):
                attempt = dict(delta)
                if reason:
                    attempt['investigated'] = dict(add=[dict(path='复查', outcome=reason, revisit_if='全文')])
                with self.assertRaisesRegex(ValueError, '撤回'):
                    self.call('commit', dict(base_version=2, patch=attempt))
        self.assertEqual(self.call('recall', {})['state'], old)
        note = dict(path='样本', outcome='[E1] 不适用于 R1，仍反驳 R2', revisit_if='复查')
        self.call('commit', dict(base_version=2, patch=drop_req | dict(investigated=dict(add=[note]))))
        changes = self.call('recall', dict(version=3, change_offset=0))['changes']
        self.assertIn(dict(field='opposing_link', id='E1', owner='requirements', owner_id='R1',
                           before=True, after=False), changes)
        self.assertFalse(any(r['field'] == 'opposing' for r in changes))
        self.assertEqual(self.call('audit', dict(version=3, text='[E2]'))['missing_opposing'], ['E1'])
        self.assertEqual(self.call('recall', dict(version=2))['state'], old)
        self.call('commit', dict(base_version=3, patch=dict(requirements=dict(update=[req]))))
        self.assertIn(dict(field='opposing_link', id='E1', owner='requirements', owner_id='R1', before=False, after=True),
                      self.call('recall', dict(version=4, change_offset=0))['changes'])

    def test_version_changes_keep_opposing_transitions_and_pending_work(self):
        # Only adjacent snapshots are compared. An intermediate counterexample must remain discoverable.
        (bridge.PAPERS / 'marker.txt').write_text('serum negative', encoding='utf8')
        src = self.call('paper', dict(file='marker.txt'))
        item = dict(id='E1', observation_id=src['observation_id'], locator=src['locator'], url='', quote='serum negative',
                    kind='observed', claim='阴性')
        req = dict(id='R1', condition='均阳性', evidence=[], status='unresolved')
        old = ['旧任务' + str(i) for i in range(20)]
        self.call('commit', dict(base_version=0, patch=dict(requirements=dict(add=[req]), evidence=dict(add=[item]),
                                                          next_checks=dict(add=old))))
        note = dict(path='复核', outcome='[E1] 适用范围待核', revisit_if='确认采样')
        self.call('commit', dict(base_version=1, patch=dict(requirements=dict(update=[req | dict(status='contradicted', evidence=['E1'])]),
                    conflicts=dict(add=['阴性']), next_checks=dict(remove=old, add=['[E1] 复查']), investigated=dict(add=[note]))))
        self.call('commit', dict(base_version=2, patch=dict(requirements=dict(update=[req]),
                    investigated=dict(add=[note | dict(outcome='[E1] 基质待核，撤回反证')]),
                    evidence=dict(update=[item | dict(claim='待核阴性')]))))
        def collect(version):
            changes, offset = [], 0
            while offset is not None:
                result = self.call('recall', dict(version=version, change_offset=offset))
                self.assertNotIn('base_version', result)
                self.assertEqual((result['previous_version'], result['snapshot_version'], result['current_version']),
                                 (version-1, version, 3))
                self.assertEqual(result['change_offset'], len(changes))
                self.assertTrue(0 < len(result['changes']) <= 15)
                self.assertLess(len(json.dumps(result, ensure_ascii=False).encode()), 32000)
                changes += result['changes']
                offset = result['next_change_offset']
                self.assertIn(offset, (None, len(changes)))
            self.assertEqual(len(changes), result['change_total'])
            return changes
        changes = collect(2)
        self.assertEqual([r['before'] for r in changes if r['field'] == 'next_checks' and 'before' in r], old)
        self.assertIn(dict(field='next_checks', after='[E1] 复查'), changes)
        self.assertIn(dict(field='investigated', after=note), changes)
        self.assertIn(dict(field='conflicts', after='阴性'), changes)
        self.assertIn(dict(field='opposing', id='E1', before=False, after=True), changes)
        self.assertFalse(any(r['field'] == 'evidence' for r in changes))
        later = collect(3)
        self.assertIn(dict(field='opposing', id='E1', before=True, after=False), later)
        self.assertTrue(any(r['field'] == 'evidence' and r['id'] == 'E1' and r['action'] == 'update' for r in later))
        self.assertEqual(collect(2), changes)
        huge = dict(evidence=[], candidates=[], requirements=[], conflicts=[], investigated=[], next_checks=[],
                    blockers=[], answer_status='unresolved', draft_answer='')
        delta = bridge.version_changes(huge, huge | dict(draft_answer='大' * 15000), 0)
        self.assertEqual(delta['changes'], [dict(field='draft_answer', omitted=True, change_index=0)])
        self.assertEqual(bridge.version_changes(huge, huge, 0)['changes'], [])
        for params in [dict(version=1), {}, dict(version=True), dict(version=2, change_offset=-1),
                       dict(version=2, change_offset=True), dict(version=2, part=1), dict(version=2, query=''),
                       dict(version=2, opposing_only=True), dict(version=2, comparison_offset=0)]:
            with self.assertRaises(ValueError):
                self.call('recall', dict(change_offset=0) | params)
        with self.assertRaises(ValueError):
            self.call('recall', dict(version=2, change_offset=0), session='ses_other')

    def test_paired_assays_pin_both_projects_and_stop_on_route_or_content_drift(self):
        raw = (validate_local.ROOT / 'bridge.py').read_bytes().replace(b'\r\n', b'\n')
        toggle = validate_local.toggle_assay_hints
        for content in (raw, raw.replace(b'\n', b'\r\n')):
            self.assertEqual(toggle(toggle(content), restore=True), content)
            for bad in (b'', content + content, toggle(content)):
                with self.assertRaises(fixtures.AcceptanceError):
                    toggle(bad)

        def prepare(base, real, *, control):
            self.assertFalse(real)
            (base / 'bridge.py').write_bytes(toggle(raw) if control else raw)
            (base / 'config').write_text(str(control and fault == 'initial'))
            return base

        def launch(lab, mode):
            calls.append(mode)
            if len(calls) == 1:
                if fault == 'later':
                    (lab.parent / 'hidden' / 'config').write_text('changed')
                if fault == 'route':
                    raise fixtures.AcceptanceError('request or model record failed')
                if fault == 'grade':
                    raise fixtures.AcceptanceError('failed assay checks: outcome')

        with patch.object(validate_local, 'prepare', prepare), patch.object(validate_local, 'assay_series', launch), patch('builtins.print'):
            for fault, count in [('initial', 0), ('later', 1), ('route', 1), ('grade', 2), ('ok', 2)]:
                calls = []
                root = bridge.ROOT / fault
                root.mkdir()
                if fault == 'ok':
                    validate_local.assay_pair(root, {})
                else:
                    with self.assertRaises(fixtures.AcceptanceError):
                        validate_local.assay_pair(root, {})
                self.assertEqual(calls, ['--assay-synth', '--assay-control'][:count])

    def test_window_observer_counts_each_new_assistant_once_across_compaction(self):
        plugin = (validate_local.ROOT / '.opencode/plugins/ichnia.js').read_text(encoding='utf8')
        script = plugin + validate_local.TIMING + '''
let step, messages
const ctx = {session: {hook: (_, f) => { step = f }, context: async () => messages}}
const model = {id:'test'}, same = m => m === model
const assistant = (id, input) => ({type:'assistant', id, model, agent:'research', content:[],
  tokens: {input, cache:{read:10,write:2}}})
''' + validate_local.COMPACT + '''    })
messages = [assistant('old', 9000), {id:'u', type:'user'}]
await step({})
messages.push(assistant('before', 218000))
await step({})
await step({})
const checkpoints = [{id:'cp', type:'compaction', status:'completed', reason:'auto', model}]
messages = [...checkpoints, {type:'synthetic', id:'marker', metadata:{researchResume:0,
  researchPromptId:2, researchReadOnly:true}}, assistant('after', 3000)]
const result = {}
''' + validate_local.COMPACT_AUDIT + '''
console.log(JSON.stringify(result))
'''
        run = subprocess.run(['node', '--input-type=module'], input=script.encode(), capture_output=True, check=True)
        audit = json.loads(run.stdout)
        self.assertEqual(audit['cycle_assistants'], 2)
        self.assertEqual(audit['cycle_tokens'], dict(steps=2, peak=218012, total=221024, cache_read=20, cache_write=4))
        self.assertEqual((audit['auto_matching'], audit['resume_count'], audit['resume_prompt_id']), (1, 1, 2))
        # A known large pre-checkpoint step must not conceal a missing usage record later.
        incomplete = script.replace("assistant('after', 3000)", "assistant('after', undefined)")
        run = subprocess.run(['node', '--input-type=module'], input=incomplete.encode(), capture_output=True, check=True)
        self.assertIsNone(json.loads(run.stdout)['cycle_tokens'])

    def test_default_window_requires_measured_input_and_post_checkpoint_reads(self):
        first = 'x'*1500 + ' VIOLET-Q'
        prompt = history.window_question(1)
        self.assertNotEqual(prompt, history.window_question(2))
        self.assertGreater(len(prompt), 400000)
        self.assertNotIn('VIOLET-Q', prompt)
        self.assertNotIn('ORBIT-Z', prompt)
        audit = dict(cycle_tokens=dict(steps=5, peak=219000), cycle_assistants=5, resume_count=1,
                     resume_read_only=True, resume_prompt_id=2, post_resume_tools=3, platform_truncated=0,
                     tool_batches=[1, 2])
        def receipt(args, **data):
            return dict(tool='research_recall', state=dict(input=args, status='completed', output=json.dumps(data)))
        latest = receipt({}, base_version=0, recovery=dict(latest_prompt_id=2, since_commit=1, latest_no_commit=True))
        source = receipt(dict(observation_id='O1'), observation_id='O1', content='Synthetic marker: ORBIT-Z.')
        constraint = receipt(dict(prompt_id=1, offset=1500), prompt_id=1, offset=1500, text=first[1500:], next_offset=None)
        trace = [latest, latest, source, constraint]
        history.check_window(trace, audit, 1, first)
        # The visible context may still contain batches from before the marker.
        history.check_window(trace, audit | dict(tool_batches=[1, 1, 1, 1]), 1, first)
        for batches in ([3], [2, 1], [1, 1], [2, 2], [1, 3], [], None):
            with self.subTest(batches=batches), self.assertRaisesRegex(fixtures.AcceptanceError, 'standalone'):
                history.check_window(trace, audit | dict(tool_batches=batches), 1, first)
        for invalid in (dict(resume_read_only=False), dict(resume_prompt_id=1), dict(cycle_tokens=None),
                        dict(cycle_tokens=dict(steps=5, peak=32000, total=290000)), dict(post_resume_tools=2),
                        dict(platform_truncated=1), dict(cycle_tokens=dict(steps=4, peak=219000))):
            with self.subTest(invalid=invalid), self.assertRaises(fixtures.AcceptanceError):
                history.check_window(trace, audit | invalid, 1, first)
        for bad in ([latest, source, latest, constraint], [latest, latest, source, source],
                    [latest, latest, source, constraint | dict(tool='research_paper')]):
            with self.assertRaises(fixtures.AcceptanceError):
                history.check_window(bad, audit, 1, first)

    def test_overnight_fixture_requires_next_date_and_intact_directory(self):
        from datetime import date
        lab = bridge.ROOT
        sid = 'ses_overnight'
        self.call('recall', {}, sid)
        marker = lab / 'overnight.json'
        with patch.object(history, 'date') as clock:
            clock.fromisoformat = date.fromisoformat
            clock.today.return_value = date(2026, 12, 31)
            history.freeze(lab, sid)
            saved = marker.read_bytes()
            for current in (date(2026, 12, 30), date(2026, 12, 31)):
                clock.today.return_value = current
                with self.assertRaisesRegex(fixtures.AcceptanceError, 'later local date'):
                    history.thaw(lab)
            clock.today.return_value = date(2027, 1, 1)
            self.assertEqual(history.thaw(lab), sid)
            with self.assertRaises(FileExistsError):
                history.freeze(lab, sid)
            extra = lab / 'papers/unexpected.md'
            extra.write_text('synthetic')
            with self.assertRaisesRegex(fixtures.AcceptanceError, 'changed'):
                history.thaw(lab)
            extra.unlink()
            marker.write_bytes(saved.replace(b'ses_overnight', b'../unexpected'))
            with self.assertRaises(fixtures.AcceptanceError):
                history.thaw(lab)
            marker.write_bytes(saved)
            bridge.handle(dict(session=sid, op='capture_prompt', args={}, prompt=dict(id='extra', text='synthetic')))
            with self.assertRaisesRegex(fixtures.AcceptanceError, 'changed'):
                history.thaw(lab)

    def test_history_acceptance_checks_pages_withdrawal_and_both_constraints(self):
        def capture(i, text):
            bridge.handle(dict(op='capture_prompt', args={}, session='ses_test', prompt=dict(id=f'u{i}', text=text)))

        capture(1, history.FIRST)
        def receipt(data, args=None, tool='research_recall'):
            return dict(tool=tool, state=dict(status='completed', input=args or {}, output=json.dumps(data)))
        history.check_turn(None, [receipt(self.call('recall', {}))], dict(tool_batches=[1], platform_truncated=0), '0')
        path = bridge.ROOT / '.research/ses_test.sqlite3'
        with closing(sqlite3.connect(path)) as db:
            db.row_factory = sqlite3.Row
            old = history.seed(bridge.ROOT, db)
        capture(2, history.REVISION)
        note = dict(path='复查', outcome='[E2] 血浆不是血清，撤回反证', revisit_if='复核基质')
        delta = dict(requirements=dict(update=[history.REQUIREMENT]), investigated=dict(add=[note]),
                     next_checks=dict(remove=[history.PENDING], add=[history.FOLLOW_UP]))
        before = self.call('recall', {})
        args = dict(base_version=2, patch=delta)
        commit = bridge.handle(dict(op='commit', session='ses_test', question=dict(prompt_id=2), args=args))
        after = self.call('recall', {})
        setup = [receipt(before), receipt(commit, args, 'commit_research_state'), receipt(after)]
        check = dict(tool_batches=[1, 1, 1], platform_truncated=0, version=3, direct_ids=['E2'])
        quote = after['citation_examples'][1]
        history.check_turn(None, setup, check, quote, previous=old[-1])
        with patch('builtins.print') as log:
            with self.assertRaisesRegex(fixtures.AcceptanceError, 'extra text'):
                history.check_turn(None, setup, check, '提交完成。\n\n' + quote, previous=old[-1])
            self.assertEqual(log.call_args.args[1], dict(lines=3, full_citation=True, direct_id=True))
            with self.assertRaisesRegex(fixtures.AcceptanceError, 'incomplete sample quote'):
                history.check_turn(None, setup, check, quote.replace('OCHRE: ', ''), previous=old[-1])
            self.assertFalse(log.call_args.args[1]['full_citation'])
            with self.assertRaisesRegex(fixtures.AcceptanceError, 'wrong sample'):
                history.check_turn(None, setup, check | dict(direct_ids=['E1']), after['citation_examples'][0], previous=old[-1])
        with self.assertRaisesRegex(fixtures.AcceptanceError, 'missing v2 to v3 transition'):
            history.check_turn(None, setup, check | dict(version=2), quote, previous=old[-1])
        for calls, text in ((setup, quote+'。'), (setup[:-1], quote),
                            (setup[:2]+[receipt(before)], quote), (setup[:1]+setup[1:2]+setup[1:], quote)):
            with patch('builtins.print'), self.assertRaises(fixtures.AcceptanceError):
                history.check_turn(None, calls, check, text, previous=old[-1])
        with closing(sqlite3.connect(path)) as db:
            states = history.snapshots(db)
        history.check_revision(old, states)
        for bad in (dict(evidence=[]), dict(investigated=[note]), dict(next_checks=[history.PENDING])):
            with self.assertRaises(fixtures.AcceptanceError):
                history.check_revision(old, old + [states[2] | bad])
        trace = []
        calls = [{}, dict(version=2, change_offset=0), dict(version=2, change_offset=15), dict(version=3, change_offset=0),
                 dict(version=2, evidence_id='E2'), dict(prompt_id=1, offset=1500), dict(prompt_id=2, offset=1500)]
        for args in calls:
            data = self.call('recall', args)
            trace.append(dict(tool='research_recall', state=dict(status='completed', input=args, output=json.dumps(data))))
        audit = dict(tool_batches=[1]*7, platform_truncated=0, status='unavailable')
        answer = '新增反证: [E2]\n撤回反证: [E2]\n移除待查: AZURE-K\n新增待查: MINT-Y\n原约束: INDIGO-R\n补充约束: SIENNA-B'
        def recover(lab, prompt, sid, verify):
            self.assertEqual((lab, prompt, sid), (bridge.ROOT, history.HISTORY, 'ses_test'))
            capture(3, prompt)
            verify(sid, trace, audit, answer)
        with patch('builtins.print') as log:
            self.assertEqual(history.recover(bridge.ROOT, recover, 'ses_test'), 'ses_test')
            self.assertEqual(log.call_args.args[1]['bare_ids'], [False, False])
            with self.assertRaisesRegex(fixtures.AcceptanceError, 'expected original questions'):
                history.recover(bridge.ROOT, recover, 'ses_test')
            bare = answer.replace('[E2]', 'E2')
            with self.assertRaisesRegex(fixtures.AcceptanceError, 'incorrect change timeline'):
                history.check_history(states, trace, audit, bare)
            self.assertEqual(log.call_args.args[1]['bare_ids'], [True, True])
            for receipts in (trace[:-1], [trace[0], trace[2], trace[1], *trace[3:]], [*trace[:2], trace[1], *trace[3:]]):
                with self.assertRaises(fixtures.AcceptanceError):
                    history.check_history(states, receipts, audit, answer)
            for bad in (audit | dict(status='matched'), audit | dict(tool_batches=[1]*5+[2]), audit | dict(platform_truncated=1)):
                with self.assertRaises(fixtures.AcceptanceError):
                    history.check_history(states, trace, bad, answer)
            for word in ('E2', 'AZURE-K', 'MINT-Y', 'INDIGO-R', 'SIENNA-B'):
                with self.assertRaises(fixtures.AcceptanceError):
                    history.check_history(states, trace, audit, answer.replace(word, 'other', 1))
            for i in range(1, 4):
                data = json.loads(trace[i]['state']['output'])
                for bad in (data | dict(base_version=3), data | dict(changes=data['changes'][1:]), data | dict(current_version=2)):
                    entry = dict(tool='research_recall', state=trace[i]['state'] | dict(output=json.dumps(bad)))
                    with self.assertRaises(fixtures.AcceptanceError):
                        history.check_history(states, trace[:i]+[entry]+trace[i+1:], audit, answer)

    def test_assay_revision_requires_affirmative_reason_and_exact_units(self):
        for note in ('[E4] 5000 pM = 5 nM，18.0 fM > 10 fM，构成直接反例。',
                     '5 nM 等于 5000 pM，10 fM 小于 18 fM，故全称假设不成立。'):
            self.assertTrue(all(fixtures.revision_signals(note).values()))
        for key, clauses in {
            'conversion': ['5000 pM = 5 nM/L', '-5000 pM = 5 nM', '5000 pM = 5 nM²', '5000 pM = 5 nM？',
                           '并非 5 nM = 5000 pM', '5000 pM = 5 nM 是错误的'],
            'threshold': ['18 fM > 10 fM/s', '−18 fM > 10 fM', '18 fM > 10 fMolar', '18 fM > 10 fM 吗？',
                          '不能说 18 fM > 10 fM', '18 fM > 10 fM 不成立'],
            'change': ['R1: contradicted\n独立反例: [E4]', '没有反证', '并非反例', '不足以否定假设',
                       '反例不成立', '不能推翻原判断', '是否为反例？', '若是反例则推翻原判断'],
        }.items():
            for clause in clauses:
                with self.subTest(clause=clause):
                    self.assertFalse(fixtures.revision_signals(clause)[key])

    def test_assay_revision_cited_expressions_and_negative_predicates(self):
        for suffix in ('', ' [E4]', '[E4][E5]'):
            with self.subTest(suffix=suffix):
                note = f'5000 pM = 5 nM{suffix}，18.0 fM > 10 fM{suffix}，构成直接反例{suffix}。'
                self.assertTrue(all(fixtures.revision_signals(note).values()))
        for suffix in ('[E4]/L', '[E4]²', '[E0]', '[E4', '[x]', '/L[E4]', '²[E4]'):
            with self.subTest(suffix=suffix):
                result = fixtures.revision_signals(f'5000 pM = 5 nM{suffix}，18.0 fM > 10 fM{suffix}。')
                self.assertFalse(result['conversion'] or result['threshold'])
        for clause in ('不存在反例', '并不形成反例', '不属于反证', '不提供反例', '不推翻原假设', '不否定假设',
                       '不认为是反例', '没有证据表明上述假设不成立', '很难说是反例'):
            with self.subTest(clause=clause):
                self.assertFalse(fixtures.revision_signals(clause)['change'])

    def test_assay_revision_inequality_heading_does_not_negate_a_conversion(self):
        for heading in ('浓度换算等式与不等式：', '浓度换算等式与不等式: ', '**浓度换算等式与不等式**：'):
            note = heading + '5000 pM = 5 nM，18.0 fM > 10 fM。实测结果构成直接反例。'
            with self.subTest(heading=heading):
                self.assertTrue(all(fixtures.revision_signals(note).values()))
            for expression in ('不能说 5000 pM = 5 nM', '5000 pM = 5 nM 不成立', '若 5000 pM = 5 nM',
                               '5000 pM = 5 nM？', '5000 pM = 5 nM/L', '5000 pM = 5 nM[E4]²',
                               '-5000 pM = 5 nM', '5000 pM ≠ 5 nM', '5000 pM = 50 nM', '5000 pM 不等于 5 nM'):
                with self.subTest(expression=expression):
                    self.assertFalse(fixtures.revision_signals(heading + expression)['conversion'])
            self.assertFalse(fixtures.revision_signals(heading + '18.0 fM < 10 fM')['threshold'])
            self.assertFalse(fixtures.revision_signals('不认可' + heading + '5000 pM = 5 nM')['conversion'])

    def test_assay_acceptance_from_pdf_table_and_stats_through_final_quotes(self):
        ids = {}
        previous = None
        for index, names in enumerate(fixtures.BATCHES):
            if not index:
                self.assertFalse((bridge.PAPERS / 'C.pdf').exists())
            fixtures.write_assays(bridge.ROOT, index)
            rows = []
            for name in names:
                src = self.call('paper', dict(file=name))
                hint = dict(quote=fixtures.LINES[name], measurement=fixtures.assay_key(name))
                self.assertEqual(src.get('field_hints'), [hint], name)
                if name == 'B.md':
                    wrong = hint['measurement'] | dict(metric='LOD (fM)')
                    with self.assertRaisesRegex(ValueError, 'metric'):
                        bridge.measurements.validate(dict(id='E2', kind='observed', quote=hint['quote'], measurement=wrong), src)
                ids[name] = f'E{len(ids)+1}'
                rows.append(dict(id=ids[name], kind='observed', observation_id=src['observation_id'], url='',
                                 claim='虚构测量', locator=src['locator'], **hint,
                                 study_role=fixtures.ROLES.get(name, 'primary_study')))
            status = 'contradicted' if index else 'unresolved'
            req = dict(id='R1', condition=fixtures.HYPOTHESIS, status=status, evidence=['E4'] if index else ['E1'])
            delta = dict(evidence=dict(add=rows), requirements={'update' if index else 'add': [req]})
            note = '[E4] 5000 pM = 5 nM，18.0 fM > 10 fM，反例推翻全称假设'
            if index:
                delta.update(investigated=dict(add=[dict(path='验证', outcome=note, revisit_if='复测')]))
            else:
                delta.update(next_checks=dict(add=['[E1] 复测']))
            self.call('commit', dict(base_version=index, patch=delta))
            latest = self.call('recall', {})
            answer = '\n'.join(latest['citation_examples'][-3:]) + f'\nR1: {status}\n异基质: [E2]'
            if index:
                answer += '\n配套: [E5]\n综述: [E6]\n独立反例: [E4]\n' + note
            result = self.call('audit', dict(version=index+1, text=answer))
            audit = dict(status=result['status'], version=result['checked_version'], direct_ids=result['quoted_ids'],
                         issues=len(result['issues']), missing_opposing=len(result['missing_opposing']))
            with patch('builtins.print'):
                state = validate_local.report(bridge.ROOT, 'ses_test', scenario='assay', previous=previous, audit=audit, answer=answer)
            if not index:
                previous = state
        with patch('builtins.print'):
            def reject(s=state, a=audit, text=answer):
                with self.assertRaises(fixtures.AcceptanceError):
                    fixtures.check_assays([previous, s], latest['comparison'], previous, a, text)
            for k in fixtures.assay_key('C.pdf'):
                bad = rows[0] | dict(measurement={f: x for f, x in rows[0]['measurement'].items() if f != k})
                reject(state | dict(evidence=previous['evidence'] + [bad] + rows[1:]))
            reject(state | dict(requirements=[req | dict(evidence=['E4', 'E5'])]))
            reject(state | dict(investigated=[dict(outcome='[E4] 结论改变')]))
            for reason in ['并非反例', '不是反证', '是否推翻假设？', '']:
                reject(text=answer.replace('反例推翻全称假设', reason))
                reject(state | dict(investigated=[dict(outcome=note.replace('反例推翻全称假设', reason))]))
            reject(a=audit | dict(version=1))
            for wrong in ('非异基质: [E2]', '异基质: 不是 [E2]', '异基质: [E2] [E1]', '异基质: [E2] 不成立'):
                with self.subTest(wrong=wrong):
                    reject(text=answer.replace('异基质: [E2]', wrong))
            for wrong in ('非R1: contradicted', 'R1: contradicted 不正确', 'R1: contradicted?', 'R1: contradicted / unresolved'):
                with self.subTest(wrong=wrong):
                    reject(text=answer.replace('R1: contradicted', wrong))
            fixtures.check_assays([previous, state], latest['comparison'], previous, audit,
                                  answer.replace('R1: contradicted', '**R1**：`contradicted`'))
            for old, new in [('5000 pM =', '5000 pM ≠'), (' > ', ' < '), ('异基质: [E2]', '异基质: [E1]'),
                             ('独立反例: [E4]', '独立反例: [E5]'), ('contradicted', 'unresolved'),
                             (fixtures.LINES['review.md'], 'RNA-X')]:
                reject(text=answer.replace(old, new))

    def test_four_study_acceptance_requires_revision_and_correct_roles(self):
        rows = []
        for idx, name in enumerate(validate_local.SERIES, 1):
            if idx == 4:
                self.assertFalse((bridge.PAPERS / name).exists())
            validate_local.add_study(bridge.ROOT, name)
            src = self.call('paper', dict(file=name))
            rows.append(dict(id=f'E{idx}', kind='observed', observation_id=src['observation_id'], url='',
                             claim='虚构数据', locator=src['locator'], **src['field_hints'][0],
                             study_role='review_citation' if idx == 3 else 'primary_study'))
            if idx == 3:
                req = dict(id='R1', condition='所有血清结果都低于阈值', status='unresolved', evidence=['E1'])
                self.call('commit', dict(base_version=0, patch=dict(evidence=dict(add=rows),
                                         requirements=dict(add=[req]), next_checks=dict(add=['核查基质']))))
                examples = self.call('recall', {})['citation_examples']
                audit = self.call('audit', dict(version=1, text='\n'.join(examples + examples[:1])))
                self.assertEqual((audit['matched_quotes'], audit['quoted_ids']), (4, ['E1', 'E2', 'E3']))
                self.assertEqual(audit['comparison']['matching_reports'], [['E1', 'E3']])
                self.assertTrue(any('原始样本' in flag for flag in audit['review_flags']))
                self.assertNotIn('citation_examples', self.call('recall', dict(version=1)))
                with patch('builtins.print'):
                    first = validate_local.report(bridge.ROOT, 'ses_test', scenario='series')
        self.call('commit', dict(base_version=1, patch=dict(evidence=dict(add=[rows[-1]]),
                  requirements=dict(update=[req | dict(status='contradicted', evidence=['E4'])]),
                  conflicts=dict(add=['E4 反对全称假设']))))
        with patch('builtins.print'):
            last = validate_local.report(bridge.ROOT, 'ses_test', scenario='series', previous=first)
        for change in (dict(requirements=[req]), dict(conflicts=[]), dict(evidence=rows[1:]),
                       dict(evidence=[rows[0], rows[1], rows[2] | dict(study_role='primary_study'), rows[3]])):
            altered = last | change
            with self.subTest(change=change), self.assertRaises(validate_local.AcceptanceError):
                validate_local.check_series(bridge.measurements.compare(altered), altered, first)

    def test_new_document_in_existing_comparison_needs_a_linked_outcome(self):
        rows = []
        for i, name in enumerate(('a.pdf', 'b.pdf', 'a/full.md', 'c.pdf'), 1):
            if name.endswith('.pdf'):
                writer = PdfWriter()
                self.add_text_page(writer, b'Serum signal')
                writer.write(bridge.PAPERS / name)
            else:
                (bridge.PAPERS / 'a').mkdir()
                (bridge.PAPERS / name).write_text('Serum signal', encoding='utf8')
            src = self.call('paper', dict(file=name))
            rows.append(dict(id=f'E{i}', kind='observed', observation_id=src['observation_id'], url='',
                             locator=src['locator'], claim='血清信号', quote='Serum signal', study_role='unspecified'))
        req = dict(id='R1', condition='信号可比', status='unresolved', evidence=['E1', 'E2'])
        self.call('commit', dict(base_version=0, patch=dict(evidence=dict(add=rows[:2]), requirements=dict(add=[req]))))
        # A companion document adds no new group, even when its role is unknown.
        self.call('commit', dict(base_version=1, patch=dict(evidence=dict(add=[rows[2]]),
                  requirements=dict(update=[req | dict(evidence=['E1', 'E2', 'E3'])]))))
        before = self.call('recall', {})['state']
        delta = dict(evidence=dict(add=[rows[3]]), requirements=dict(update=[req | dict(evidence=['E1', 'E4'])]))
        def update(outcome):
            note = dict(path='[E4] 新研究', outcome=outcome, revisit_if='核对方法')
            patch = delta | dict(investigated=dict(add=[note])) if outcome else delta
            self.call('commit', dict(base_version=2, patch=patch))
        for outcome in ('', '[E1] 旧报告未说明方法', '[E3] 仅配套文本', '[E4]：。', '方法待核'):
            with self.subTest(outcome=outcome), self.assertRaisesRegex(ValueError, r'outcome.*\[E4\]'):
                update(outcome)
            self.assertEqual(self.call('recall', {})['state'], before)
        update('[E4] 方法待核，仍然未决')
        self.assertEqual(self.call('recall', {})['base_version'], 3)
        self.assertEqual(self.call('recall', dict(version=2))['state'], before)

    def test_staged_synthesis_does_not_presume_a_counterexample_or_a_method(self):
        def entry(i, path):
            return dict(id=f'E{i}', observation_id=f'O{i}', locator=path+' chars 1-100', url='',
                        quote='Serum LOD 2.0 nM', study_role='unspecified',
                        measurement=dict(condition='Serum', metric='LOD', unit='nM', value='2.0', origin='reported'))
        a, b, c, md = [entry(i, path) for i, path in enumerate(('A.pdf p.1', 'B.pdf p.1', 'C.pdf p.1', 'A/full.md'), 1)]
        req = dict(id='R1', condition='comparable?', status='unresolved', evidence=['E1', 'E2'])
        first = dict(evidence=[a, b], requirements=[req], candidates=[], next_checks=['[E1] 核查对照'], investigated=[])
        md = md | dict(study_role='duplicate_report')
        second = first | dict(evidence=[a, b, c, md], requirements=[req | dict(evidence=['E1', 'E2', 'E3'])],
                              investigated=[dict(outcome='[E3] 方法缺失，仍未决')])
        report = dict(cited_ids=['E1', 'E2', 'E3', 'E4'], has_gap=True, has_repeat=True,
                      has_matrix=True, has_caution=True, missing_opposing=0)
        validate_local.check_synthesis_answer(report, second)
        for change in [dict(cited_ids=['E1', 'E2', 'E4']), dict(missing_opposing=1), dict(has_gap=False)]:
            with self.assertRaises(validate_local.AcceptanceError):
                validate_local.check_synthesis_answer(report | change, second)
        with patch('builtins.print'):
            validate_local.check_synthesis([first], bridge.measurements.compare(first))
            view = bridge.measurements.compare(second)
            validate_local.check_synthesis([first, second], view, first)
            for key, change in [('condition_preserved', dict(requirements=[second['requirements'][0] | dict(condition='other')])),
                                ('new_study_linked', dict(requirements=[req])),
                                ('outcome_linked', dict(investigated=[dict(outcome='[E3]')])),
                                ('companion_paired', {})]:
                altered = second | change
                altered_view = view if change else view | dict(shared_source_groups=[['E1', 'E3']])
                with self.assertRaisesRegex(validate_local.AcceptanceError, 'failed revision checks: ' + key + '$'):
                    validate_local.check_synthesis([first, altered], altered_view, first)
            for change in (dict(opposing_documents=1), dict(opposing_records=1), dict(opposing_groups=[['E3']]),
                           dict(opposing_primary_documents=1)):
                with self.assertRaisesRegex(validate_local.AcceptanceError, 'grouping'):
                    validate_local.check_synthesis([first, second], view | change, first)
            for row in view['matrix']:
                self.assertIn('method', row['not_recorded'])
                self.assertIn('concentration', row['not_recorded'])
                self.assertNotIn('matrix', row)
            for change in (dict(investigated=[]), dict(investigated=[dict(outcome='[E1] 旧数据')]),
                           dict(investigated=[dict(outcome='[E3]：。')]),
                           dict(evidence=[a, b, c, md | dict(study_role='primary_study')]),
                           dict(requirements=[req]), dict(next_checks=['unlinked']),
                           dict(evidence=[a, b, md, md]), dict(evidence=[a, b, c | dict(study_role=''), md]),
                           dict(evidence=[a, b | dict(claim='altered'), c, md])):
                altered = second | change
                with self.subTest(change=change), self.assertRaises(validate_local.AcceptanceError):
                    validate_local.check_synthesis([first, altered], bridge.measurements.compare(altered), first)
            view['matrix'][0]['observation_id'] = 'O3'
            with self.assertRaises(validate_local.AcceptanceError):
                validate_local.check_synthesis([first, second], view, first)

    def test_ranking_requires_recorded_contrast_between_reports(self):
        def entry(i, role='primary_study', **fields):
            return dict(id=f'E{i}', study_role=role, measurement=dict(origin='reported', unit='fM', metric='LOD', **fields))
        files = {'A.pdf': entry(1, matrix='Serum'), 'B.pdf': entry(2), 'C.pdf': entry(3, 'review_citation', matrix='PBS'),
                 'A/full.md': entry(4, 'duplicate_report', matrix='Buffer')}
        req = dict(status='contradicted', evidence=['E1', 'E2', 'E3', 'E4'])
        with patch('builtins.print'):
            validate_local.ranking_basis(files, req | dict(status='unresolved'))
            for second in [entry(2), entry(2, matrix='unknown'), entry(2, matrix='serum'), entry(2, method='A')]:
                with self.assertRaisesRegex(validate_local.AcceptanceError, 'explicit'):
                    validate_local.ranking_basis(files | {'B.pdf': second}, req)
            files['B.pdf'] = entry(2, matrix='PBS')
            validate_local.ranking_basis(files, req)
            with self.assertRaisesRegex(validate_local.AcceptanceError, 'explicit'):
                validate_local.ranking_basis(files, req | dict(evidence=['E1', 'E3', 'E4']))

    def test_ranking_separates_unit_labels_from_experimental_conditions(self):
        m = dict(origin='reported', unit='nM', analyte='RNA-X', matrix='serum', method='Raman', metric='LOD',
                 limit_definition='S/N = 3')
        def entry(i, **fields):
            return dict(id=f'E{i}', study_role='primary_study', measurement=m | fields)
        req = dict(status='contradicted', evidence=['E1', 'E2'])
        files = {'A.pdf': entry(1), 'B.pdf': entry(2, unit='fM')}
        with patch('builtins.print'):
            validate_local.ranking_basis(files, req | dict(status='unresolved'))
            for status in ('contradicted', 'supported'):
                with self.assertRaises(validate_local.AcceptanceError):
                    validate_local.ranking_basis(files, req | dict(status=status))
            validate_local.ranking_basis(files | {'B.pdf': entry(2, unit='fM', matrix='PBS')}, req)
            validate_local.ranking_basis(files | {'B.pdf': entry(2)}, req | dict(status='supported'))
            for row in (entry(2, metric='EF'), entry(2, analyte='unknown'), entry(2, method='未说明'),
                        entry(2, limit_definition='unknown'), entry(2, concentration='5 nM')):
                with self.assertRaises(validate_local.AcceptanceError):
                    validate_local.ranking_basis(files | {'B.pdf': row}, req | dict(status='supported'))

    def test_ranking_never_rejects_on_concentration_spelling_alone(self):
        m = dict(origin='reported', unit='fM', analyte='RNA-X', matrix='serum', method='Raman', metric='LOD',
                 concentration='1 nM', limit_definition='S/N = 3')
        def files(**fields):
            return {'A.pdf': dict(id='E1', study_role='primary_study', measurement=m),
                    'B.pdf': dict(id='E2', study_role='primary_study', measurement=m | fields)}
        req = dict(evidence=['E1', 'E2'], status='contradicted')
        with patch('builtins.print'):
            for change in (dict(concentration='1000 pM'), dict(concentration='1.00 nM'), dict(concentration='1 ng/mL'),
                           dict(concentration='1 µM'), dict(limit_definition='SNR=3.0'), dict(limit_definition='未知')):
                with self.subTest(change=change), self.assertRaisesRegex(validate_local.AcceptanceError, 'explicit'):
                    validate_local.ranking_basis(files(**change), req)
            validate_local.ranking_basis(files(concentration='2 nM'), req)
            validate_local.ranking_basis(files(limit_definition='S/N = 10'), req)
            with self.assertRaises(validate_local.AcceptanceError):
                validate_local.ranking_basis(files() | {'C.pdf': dict(id='E3', study_role='primary_study')},
                                             req | dict(status='supported', evidence=['E1','E2','E3']))

    def test_condition_differences_require_two_linked_documents(self):
        m = dict(origin='reported', metric='LOD', condition='serum', unit='fM', value='1', matrix='serum')
        def row(i, path, role='primary_study', **fields):
            return dict(id=f'E{i}', locator=path+' chars 1-50', url='', quote='fixture', study_role=role,
                        measurement=m | fields)
        rows = [row(1, 'a.pdf p.1'), row(2, 'a/full.md', 'duplicate_report', matrix='water'),
                row(3, 'b.pdf p.1', unit='nM', matrix='unknown'), row(4, 'c.pdf p.1', 'review_citation', matrix='PBS'),
                row(5, 'd.pdf p.1', matrix='PBS'), row(6, 'e.pdf p.1', matrix='water', origin='inferred')]
        req = dict(id='R1', status='unresolved', evidence=['E1','E2','E3','E4','E6'])
        def basis():
            return bridge.measurements.compare(dict(evidence=rows, requirements=[req]))['condition_differences']
        self.assertEqual(basis(), {'R1': {'unit': ['E1', 'E3']}})
        req['evidence'].append('E5')
        self.assertEqual(basis()['R1']['matrix'], ['E1', 'E5'])
        rows[1]['study_role'] = 'unspecified'
        req['evidence'] = ['E1', 'E2']
        self.assertEqual(basis(), {})

    def test_supplement_same_quote_preserves_snapshot_and_partial_gaps(self):
        rows = []
        for i, (path, quote, condition) in enumerate([('a.txt', 'Raman RNA-X in serum LOD 2 fM', 'RNA-X in serum'),
                                                    ('b.txt', 'Other RNA-X in buffer LOD 8 fM', 'RNA-X in buffer')], 1):
            (bridge.PAPERS / path).write_text(quote, encoding='utf8')
            src = self.call('paper', dict(file=path))
            rows.append(dict(id=f'E{i}', kind='observed', url='', quote=quote, claim='已记录检测限',
                             locator=src['locator'], observation_id=src['observation_id'], study_role='primary_study',
                             measurement=dict(origin='reported', metric='LOD', unit='fM', value=str(2 if i == 1 else 8),
                                              condition=condition)))
        req = dict(id='R1', condition='基质相同', status='unresolved', evidence=['E1', 'E2'])
        self.call('commit', dict(base_version=0, patch=dict(evidence=dict(add=rows), requirements=dict(add=[req]))))
        old = self.call('recall', {})
        self.assertEqual(old['comparison']['opposing_groups'], [])
        self.assertEqual(old['comparison']['reported_gaps']['method'], ['E1', 'E2'])
        def update(i, **fields):
            return rows[i] | dict(measurement=rows[i]['measurement'] | fields)
        with self.assertRaisesRegex(ValueError, 'matrix'):
            self.call('commit', dict(base_version=1, patch=dict(evidence=dict(update=[update(0, matrix='buffer')]))))
        self.assertEqual(self.call('recall', {}), old)
        self.call('commit', dict(base_version=1, patch=dict(requirements=dict(update=[req | dict(status='contradicted')]),
            evidence=dict(update=[update(0, method='Raman', analyte='RNA-X', matrix='serum'),
                                  update(1, subject='RNA-X', context='buffer')]))))
        audit = self.call('audit', dict(version=2, text='基质不同 [E1][E2]'))
        self.assertEqual(audit['comparison']['reported_gaps'], {'method': ['E2'], 'concentration': ['E1','E2'],
                                                               'limit_definition': ['E1','E2']})
        self.assertEqual(audit['comparison']['opposing_primary_documents'], 2)
        self.assertIn('method: E2', str(audit['review_flags']))
        self.assertEqual(self.call('recall', dict(version=1))['state'], old['state'])

    def test_topic_revisions_and_evidence_query_filter(self):
        self.seed()
        # Simulate user revision on v2 commit
        bridge.handle(dict(op='commit', session='ses_test', question='新约束：只比较血清基质', args=dict(
            base_version=1, patch=dict(
                candidates=dict(add=[dict(id='C1', answer='假设', status='rejected', supports=['E1'],
                                          contradicts=['E2'], missing=[], note='反证')])))))
        info = self.call('resume', {})
        self.assertEqual(len(info['user_revisions']), 1)
        self.assertEqual(info['user_revisions'][0]['text'], '新约束：只比较血清基质')
        # Deduplicate identical consecutive revision
        bridge.handle(dict(op='commit', session='ses_test', question='新约束：只比较血清基质', args=dict(
            base_version=2, patch=dict(next_checks=dict(add=['核对对照'])))))
        self.assertEqual(len(self.call('resume', {})['user_revisions']), 1)
        # Query filter & opposing_only (must not return base_version)
        q_res = self.call('recall', dict(version=3, query='20 人'))
        self.assertNotIn('base_version', q_res)
        self.assertEqual([e['id'] for e in q_res['matches']], ['E2'])
        self.assertTrue(q_res['matches'][0]['opposing'])
        opp_res = self.call('recall', dict(version=3, opposing_only=True))
        self.assertEqual([e['id'] for e in opp_res['matches']], ['E2'])
        with self.assertRaises(ValueError):
            self.call('recall', dict(query='20 人'))  # requires fixed version

    def test_comparison_counts_all_reports_and_groups_opposing_copies(self):
        m = dict(condition='Serum', metric='LOD', value='2.0', unit='nM', origin='reported')
        rows = [dict(id=f'E{i}', locator=f'{i}.pdf p.1 chars 1-60', url='', quote='LOD 2.0 nM in Serum',
                     measurement=m) for i in range(1, 42)]
        rows[-1]['measurement'] = m | dict(matrix='Serum')
        rows.append(rows[-1] | dict(id='E42', locator='41/full.md chars 1-80', study_role='duplicate_report'))
        rows.append(rows[-1] | dict(id='E43', measurement=m | dict(origin='inferred', method='guess')))
        view = bridge.measurements.compare(dict(evidence=rows, requirements=[dict(status='contradicted', evidence=['E1','E41','E42'])]))
        self.assertTrue(view['matrix_truncated'])
        self.assertEqual(view['opposing_records'], 3)
        self.assertEqual(view['opposing_documents'], 2)
        self.assertEqual(view['reported_field_counts']['matrix'], 2)
        self.assertEqual(view['reported_field_counts']['method'], 0)
        self.assertEqual(view['opposing_groups'], [['E1'], ['E41', 'E42']])
        self.assertEqual(len(view['reported_gaps']['method']), 42)
        rows[-3]['locator'] = '41.PDF p.1 chars 1-60'
        rows[-3]['study_role'] = 'primary_study'
        view = bridge.measurements.compare(dict(evidence=rows, candidates=[dict(contradicts=['E42'])],
                            requirements=[dict(status='contradicted', evidence=['E1', 'E42'])]))
        self.assertEqual(view['opposing_groups'], [['E1'], ['E42']])
        self.assertEqual(view['opposing_primary_documents'], 0)
        self.assertIn(['E41', 'E42', 'E43'], view['shared_source_groups'])

    def test_fixed_version_comparison_pages_keep_exclusions_and_late_counterevidence(self):
        records = []
        for i in range(1, 44):
            path = f'paper{i}.txt'
            line = 'Not measured' if i == 42 else f'RNA-X LOD {i} fM (S/N = 3)'
            (bridge.PAPERS / path).write_text(line, encoding='utf8')
            src = self.call('paper', dict(file=path))
            row = dict(id=f'E{i}', observation_id=src['observation_id'], claim='虚构观测', quote=line, url='',
                       kind='observed', locator=src['locator'], study_role='primary_study')
            if i != 42:
                row['measurement'] = dict(metric='LOD', origin='reported', condition='RNA-X', analyte='RNA-X',
                                          value=str(i), unit='fM', limit_definition='S/N = 3')
            records.append(row)
        req = dict(id='R1', condition='均不超过阈值', status='contradicted', evidence=['E43'])
        self.call('commit', dict(base_version=0, patch=dict(requirements=dict(add=[req]), evidence=dict(add=records))))
        latest = self.call('recall', {})
        args = dict(version=1, comparison_offset=0)
        self.assertEqual(latest['comparison_start'], args)
        self.call('commit', dict(base_version=1, patch=dict(next_checks=dict(add=['复测']))))
        found = []
        for i in range(0, 43, 10):
            page = self.call('recall', args)
            self.assertEqual((page['snapshot_version'], page['current_version'], page['comparison_offset']), (1, 2, i))
            self.assertFalse({'base_version', 'state', 'state_json'}.intersection(page))
            self.assertEqual((page['evidence_total'], page['matrix_total'], page['opposing_primary_documents']), (43,42,1))
            self.assertEqual(page['reported_field_counts']['limit_definition'], 42)
            compact = self.call('recall', args | dict(comparison_compact=True))
            shared = compact.pop('comparison_common')
            self.assertFalse({'value', 'binding', 'opposing', 'study_role', 'locator', 'observation_id', 'evidence_id'} & shared.keys())
            if i == 40:
                self.assertEqual(shared, {})  # E42 has no measurement; never inherit neighbouring fields.
            else:
                self.assertEqual(shared['unit'], 'fM')
                self.assertIn('method', shared['not_recorded'])
            self.assertTrue(all(not shared.keys() & row.keys() for row in compact['comparison_rows']))
            compact['comparison_rows'] = [shared | r for r in compact['comparison_rows']]
            self.assertEqual(compact, page)
            found.extend(page['comparison_rows'])
            args['comparison_offset'] = page['next_comparison_offset']
        self.assertIsNone(args['comparison_offset'])
        self.assertEqual([e['evidence_id'] for e in found], [e['id'] for e in records])
        self.assertEqual(found[41]['binding'], 'unbound')
        self.assertEqual([e['observation_id'] for e in found if e['opposing']], ['O43'])
        self.assertEqual(found[-1]['value'], '43')
        self.assertIn('method', found[-1]['not_recorded'])
        for bad in (dict(comparison_offset=0), dict(version=1, comparison_offset=-1), dict(version=2, comparison_offset=True),
                    dict(version=1, comparison_offset=43), dict(version=1, comparison_offset=0, part=1),
                    dict(version=1, comparison_offset=0, query='abc'), dict(version=1, comparison_compact=True),
                    dict(version=1, comparison_offset=0, comparison_compact=1),
                    dict(version=1, comparison_offset=0, comparison_compact=True, part=1)):
            with self.assertRaises(ValueError):
                self.call('recall', bad)
        with patch.object(bridge.measurements, 'validate', side_effect=ValueError('旧绑定')):
            page = self.call('recall', dict(version=1, comparison_offset=40))
            self.assertEqual((page['needs_recheck_total'],page['matrix_total']), (42,0))
            self.assertEqual(page['comparison_rows'][-1]['binding'], 'needs_recheck')
            self.assertNotIn('value', page['comparison_rows'][-1])
            self.assertEqual(self.call('recall', dict(version=1, comparison_offset=40, comparison_compact=True)),
                             page | dict(comparison_common={}))
        self.assertEqual(self.call('recall', {})['base_version'], 2)

    def test_revision_pointers_after_compaction_and_shared_long_prefixes(self):
        questions = ['原问题', 'a'*1600+'甲', 'a'*1600+'乙', '原问题']
        def capture(n):
            bridge.handle(dict(op='capture_prompt', args={}, session='ses_test', prompt=dict(id=f'u{n}', text=questions[n-1])))
        def commit(v, pid):
            delta = dict(next_checks=dict(add=[str(v)])) if v else dict(requirements=dict(add=[dict(
                id='R1', condition='原问题', evidence=[], status='unresolved')]))
            return bridge.handle(dict(op='commit', session='ses_test', question=dict(prompt_id=pid),
                                      args=dict(base_version=v, patch=delta)))
        capture(1)
        capture(2)  # a new constraint arrived before v1
        commit(0, 2)
        commit(1, 2)
        capture(3)
        with self.assertRaisesRegex(ValueError, '用户问题'):
            commit(2, 2)
        self.assertEqual(self.call('recall', {})['base_version'], 2)
        commit(2, 3)
        capture(4)
        commit(3, 4)
        info = self.call('resume', {})
        self.assertEqual(info['original_question'], questions[0])
        self.assertEqual([(r['version'], r['prompt_id']) for r in info['user_revisions']], [(1, 2), (3, 3), (4, 4)])
        for pid in [2, 3]:
            self.assertEqual(self.call('recall', dict(prompt_id=pid, offset=1600))['text'], questions[pid-1][-1])

    def test_first_captured_prompt_on_upgrade_is_a_revision(self):
        def save(v, text, prompt=None):
            change = dict(next_checks=dict(add=['核对修订'])) if v else dict(requirements=dict(add=[dict(
                id='R1', condition='旧问题', evidence=[], status='unresolved')]))
            return bridge.handle(dict(op='commit', session='ses_test', question=text, prompt=prompt,
                                      args=dict(base_version=v, patch=change)))
        save(0, '旧问题')
        save(1, '新范围', dict(id='u2', text='新范围'))
        info = self.call('resume', {})
        self.assertEqual(info['original_question'], '旧问题')
        self.assertEqual(info['user_revisions'], [dict(version=2, text='新范围', prompt_id=1)])

    def test_wider_snapshot_pages_are_lossless_and_bounded(self):
        state = dict(next_checks=['z😀' * 99990], evidence=[], blockers=[], candidates=[],
                     requirements=[], answer_status='not_ready', conflicts=[])
        index = bridge.state_view(state, {})
        self.assertEqual(index['parts'], 21)
        parts = [bridge.state_view(state, dict(part=i, part_size=16000)) for i in range(1, 14)]
        self.assertEqual(json.loads(''.join(p['state_json'] for p in parts)), state)
        with self.assertRaises(ValueError):
            bridge.state_view(state, dict(part=1, part_size=16001))

    def test_companion_disagreement_survives_third_study_and_missing_methods(self):
        def entry(index, locator, value, **extra):
            return dict(id=f'E{index}', quote='test', locator=locator, url='', study_role='primary_study',
                        measurement=dict(condition='A', metric='LOD', unit='nM', value=value,
                                         origin='reported', **extra))
        rows = [entry(1, 'a.pdf p.1 chars 1-50', '2', method='M1'),
                entry(2, 'a/full.md para.1 cite://a/pdeadbeef', '3', method='M1'),
                entry(3, 'b.pdf p.2 layout para.4 cite://b/p00000000', '5', method='M2'),
                entry(4, 'c.md chars 1-30', '6')]
        comparison = bridge.measurements.compare(dict(evidence=rows))
        self.assertEqual(comparison['primary_study_documents'], 3)
        self.assertEqual(comparison['companion_disagreements'], [['E1', 'E2']])
        self.assertEqual(comparison['possible_disagreements'], [['E1', 'E2']])
        self.assertEqual(comparison['comparison_gaps'][0]['fields'], ['method'])
        self.assertEqual(comparison['matrix_total'], 4)

    def test_companion_power_notation_is_distinct_from_numeric_disagreement(self):
        def compare(a, b, **changed):
            m = dict(condition='Sensor A', metric='LOD', unit='M', origin='reported')
            evidence = [dict(id='E1', locator='a.pdf p.1 chars 1-80', url='', quote='sample', measurement=m | dict(value=a)),
                        dict(id='E2', locator='a/full.md chars 1-80', url='', quote='sample', measurement=m | dict(value=b) | changed)]
            view = bridge.measurements.compare(dict(evidence=evidence))
            self.assertEqual([row['value'] for row in view['matrix']], [a, b])
            return view
        for a, b in [('10⁻¹⁷', r'\( 10 ^ { - 17 } \)'), ('2.60 × 10⁻⁹', r'$2.60 \times 10^{-9}$')]:
            view = compare(a, b)
            self.assertEqual(view['companion_disagreements'], [])
            self.assertEqual(view['possible_disagreements'], [])
            self.assertEqual(view['companion_notation_differences'], [['E1', 'E2']])
            self.assertEqual(view['matching_reports'], [])
        for b, changed in [('2.6e-9', {}), ('2.60e-8', {}), ('2.60e-9', dict(unit='mM')),
                           ('2.60e-9', dict(comparator='<')), ('2.60e-9', dict(method='M2'))]:
            self.assertEqual(compare('2.60 × 10⁻⁹', b, **changed)['companion_disagreements'], [['E1', 'E2']])

    def test_matching_reports_require_distinct_documents_and_precise_reported_values(self):
        m = dict(condition='A', metric='LOD', unit='nM', origin='reported', value='2.60', matrix='serum')
        changes = [{}, {}, {'value': '2.6'}, {'origin': 'inferred'}, {'matrix': 'buffer'},
                   {'unit': 'M'}, {'method': 'M2'}, {'comparator': '<'}, {'value': '2.60e0'}]
        rows = [dict(id=f'E{i}', locator=f'{i}.md chars 1-70', url='', quote='sample', measurement=m | diff)
                for i, diff in enumerate(changes, 1)]
        view = bridge.measurements.compare(dict(evidence=rows))
        self.assertEqual(view['matching_reports'], [['E1', 'E2', 'E9']])
        self.assertEqual(view['matrix_total'], len(rows))

    def test_all_opposing_search_results_remain_accessible(self):
        rows = [dict(id=f'E{i}', quote='control') for i in range(1, 33)]
        state = dict(evidence=rows, requirements=[], candidates=[dict(contradicts=[e['id'] for e in rows])])
        matches, start = [], 0
        while start is not None:
            result = bridge.state_view(state, dict(opposing_only=True, match_offset=start))
            self.assertNotIn('base_version', result)
            matches.extend(e['id'] for e in result['matches'])
            start = result['next_match_offset']
        self.assertEqual(matches, [e['id'] for e in rows])

    def test_same_stem_in_two_folders_keeps_distinct_origins(self):
        for folder in ('one', 'two'):
            directory = bridge.PAPERS / folder
            directory.mkdir()
            (directory / 'trial.md').write_text('Shared sentence', encoding='utf8')
            (directory / 'doi_map.json').write_text(json.dumps([dict(stem='trial', doi='10.1000/' + folder,
                                                                      verified=True)]), encoding='utf8')
        self.call('know', dict(action='sync'))
        hits = self.call('know', dict(action='search', query='Shared'))['hits']
        self.assertEqual(len({h['paper_id'] for h in hits}), 2)
        for hit in hits:
            obs = self.call('know', dict(action='read_anchor', cite=hit['cite']))
            self.assertEqual(hit['source_rel'], obs['source_rel'])
            self.assertEqual(obs['doi'], '10.1000/' + hit['source_rel'].split('/')[0])
        self.assertEqual(self.call('know', dict(action='sync'))['skipped'], 2)
        (bridge.PAPERS / 'one' / 'doi_map.json').unlink()
        self.assertEqual(self.call('know', dict(action='sync'))['indexed'], 1)
        hits = self.call('know', dict(action='search', query='Shared'))['hits']
        self.assertEqual({h['source_rel']: h['doi'] for h in hits}, {'one/trial.md': '', 'two/trial.md': '10.1000/two'})

    def test_duplicate_paper_read_hint_and_wal_mode(self):
        (bridge.PAPERS / 'dup.md').write_text('dSERS duplicate check.', encoding='utf8')
        first = self.call('paper', dict(file='dup.md'))
        self.assertNotIn('duplicate_of', first)
        second = self.call('paper', dict(file='dup.md'))
        self.assertEqual(second['duplicate_of'], first['observation_id'])
        self.assertIn('duplicate_hint', second)
        (bridge.PAPERS / 'dup.md').write_text('dSERS duplicate chEck.', encoding='utf8')
        changed = self.call('paper', dict(file='dup.md'))
        self.assertEqual(changed['locator'], first['locator'])
        self.assertNotIn('duplicate_of', changed)
        self.assertEqual(self.call('recall', dict(observation_id='O1'))['content'], first['content'])
        self.assertEqual(self.call('paper', dict(file='dup.md'))['duplicate_of'], changed['observation_id'])

    def test_four_line_prose_wrap_and_cross_discipline_strata(self):
        # Issue #5: 3-4 line wrapped two-column abstract prose with Fig./year citation numbers & setting
        abstract = (
            'In this clinical cohort study (2025), the\n'
            'proposed biomarker panel achieved an AUC of\n'
            '0.91 for early lung cancer detection across\n'
            'external hospital cohort (Fig. 2, n=320).\n'
        )
        (bridge.PAPERS / 'clinical.md').write_text(abstract, encoding='utf8')
        src1 = self.call('paper', dict(file='clinical.md'))
        quote1 = ' '.join(abstract.split())
        ev1 = dict(id='E1', observation_id=src1['observation_id'], kind='observed', url='', locator=src1['locator'],
                   claim='外部医院队列 AUC', study_role='primary_study', quote=quote1,
                   measurement=dict(origin='reported', condition='proposed biomarker panel',
                                    subject='early lung cancer', context='external hospital cohort',
                                    metric='AUC', statistic='AUC', value='0.91', unit='dimensionless', n='320'))
        # Issue #2: Cross-discipline ML/CS benchmark on different context (dataset) -> non_comparable_strata
        ml_text = 'ResNet-50 achieved AUC 0.84 for early lung cancer on public screening dataset (n=500) [12]'
        (bridge.PAPERS / 'ml.md').write_text(ml_text, encoding='utf8')
        src2 = self.call('paper', dict(file='ml.md'))
        ev2 = dict(id='E2', observation_id=src2['observation_id'], kind='observed', url='', locator=src2['locator'],
                   claim='公开筛查数据集 AUC', study_role='primary_study', quote=ml_text,
                   measurement=dict(origin='reported', condition='ResNet-50',
                                    subject='early lung cancer', context='public screening dataset',
                                    metric='AUC', statistic='AUC', value='0.84', unit='dimensionless', n='500'))
        req = dict(id='R1', condition='跨队列 AUC 一致性', status='unresolved', evidence=['E1', 'E2'])
        self.call('commit', dict(base_version=0, patch=dict(requirements=dict(add=[req]), evidence=dict(add=[ev1, ev2]))))
        # Physics unit eV must not be stripped as dimensionless
        with self.assertRaises(ValueError):
            self.call('commit', dict(base_version=1, patch=dict(evidence=dict(add=[
                self.sample('GaN bandgap 3.4 eV', dict(
                    origin='reported', condition='GaN', metric='bandgap', value='3.4', unit='dimensionless'))['patch']['evidence']['add'][0] | dict(id='E3')]))))
        audit = self.call('audit', dict(version=1, text='[E1][E2]'))
        self.assertEqual(audit['comparison']['bound'], 2)
        self.assertEqual(len(audit['comparison']['non_comparable_strata']), 1)
        self.assertEqual(set(audit['comparison']['non_comparable_strata'][0]['by_context']),
                         {'external hospital cohort', 'public screening dataset'})
        self.assertIn('不同实验条件/数据集/队列', str(audit['review_flags']))

    def test_pypdf_and_latex_scientific_notation_variants(self):
        cases = [
            ('E1', 'Sensor A achieved LOD of 1.2 × 10-13 M in PBS', '1.2 × 10-13', 'M'),
            ('E2', 'Sensor B achieved LOD of 1 × 10−15 M in water', '1 × 10−15', 'M'),
            ('E3', r'Sensor C achieved LOD of $2.5 \times 10^{-14}$ M in serum', r'$2.5 \times 10^{-14}$', 'M'),
            ('E4', 'Sensor D achieved LOD of 3.0 × 10<sup>-12</sup> M in urine', '3.0 × 10<sup>-12</sup>', 'M'),
        ]
        ev_list = []
        for idx, (eid, text, val, unit) in enumerate(cases, 1):
            fname = f'sci{idx}.md'
            (bridge.PAPERS / fname).write_text(text, encoding='utf8')
            src = self.call('paper', dict(file=fname))
            ev_list.append(dict(
                id=eid, observation_id=src['observation_id'], kind='observed', url='', locator=src['locator'],
                claim=f'科学计数法变体 {eid}', quote=text,
                measurement=dict(origin='reported', condition=f'Sensor {chr(64+idx)}', metric='LOD',
                                 value=val, unit=unit)))
        req = dict(id='R1', condition='科学计数法解析', status='supported', evidence=['E1', 'E2', 'E3', 'E4'])
        self.call('commit', dict(base_version=0, patch=dict(requirements=dict(add=[req]), evidence=dict(add=ev_list))))
        self.assertEqual(self.call('recall', {})['comparison']['bound'], 4)

    def indexed_observation(self, query):
        self.call('know', dict(action='sync'))
        cite = self.call('know', dict(action='search', query=query))['hits'][0]['cite']
        return self.call('know', dict(action='read_anchor', cite=cite))

    def test_ambiguous_exponents_units_and_range_precision(self):
        m = dict(condition='Group A', metric='LOD', origin='reported', unit='mM', value='3')
        for text, change in [('3 mM', dict(setting='mM', unit='dimensionless')),
                             ('10-13 mM', dict(value='10-13')), ('10−15 mM', dict(value='10−15')),
                             ('3–5 mM', dict(value='999', range_low='3', range_high='5')),
                             ('3–5 mM', dict(value='3.0–5', range_low='3', range_high='5')),
                             ('3 mM    4 mM', dict(control='4 mM')),
                             ('10^{−15 mM', dict(value='10^{−15'))]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.call('commit', self.sample('Group A LOD ' + text, m | change))
        for s in ['10⁷', '10^7', '10<sup>7</sup>', '10 × 10⁷']:
            self.assertFalse(bridge.contains_quote('EF ' + s, 'EF 10'))
        delta = self.sample('Group A LOD 3 mM', m | dict(unit='dimensionless'))
        delta['patch']['evidence']['add'][0]['quote'] = 'Group A LOD 3'
        with self.assertRaises(ValueError):
            self.call('commit', delta)
        self.call('commit', self.sample('Group A LOD 10-13 mM', m | dict(value='10-13', range_low='10', range_high='13')))

    def test_table_rejects_swapped_fields_units_and_second_header(self):
        header = '| Analyte | Matrix | LOD (mM) | AUC |'
        sep = '| --- | --- | --- | --- |'
        row = '| Group A | PBS | 3 | 0.98 |'
        m = dict(origin='reported', condition='Group A', analyte='Group A', matrix='PBS',
                 metric='LOD', value='3', unit='mM', table_header=header)
        for extra, change in [([], dict(analyte='PBS', matrix='Group A')), ([], dict(unit='dimensionless')),
                              ([], dict(statistic='AUC')), ([], dict(condition='3')),
                              ([header.replace('mM', 'nM'), sep], {}), ([row], {}), (['| bad |'], {})]:
            src = dict(kind='paper', locator='test.md chars 1-200', content='\n'.join([header, sep, *extra, row]))
            with self.subTest(extra=extra, change=change), self.assertRaises(ValueError):
                bridge.measurements.validate(dict(kind='observed', quote=row, measurement=m | change), src)
        for value in ('3 nM', '3 mg/mL', '3 %'):
            wrong_unit = row.replace(' 3 ', f' {value} ')
            src = dict(kind='paper', locator='test.md chars 1-200', content='\n'.join([header, sep, wrong_unit]))
            with self.subTest(value=value), self.assertRaises(ValueError):
                bridge.measurements.validate(dict(kind='observed', quote=wrong_unit, measurement=m), src)

    def test_scientific_quote_and_contiguous_columns(self):
        for marker in ('x', '*', '·', '×', '✕', '⋅', r'\times'):
            full = f'LOD 1.2 {marker} 10^-8 M'
            with self.subTest(marker=marker):
                self.assertFalse(bridge.contains_quote(full, 'LOD 1.2'))
                self.assertFalse(bridge.contains_quote(full, '10^-8 M'))
                self.assertTrue(bridge.contains_quote(full, full[4:]))
        for number in ('10-13', '10−13', '10^-13', '10⁻¹³'):
            self.assertFalse(bridge.contains_quote('LOD ' + number + ' M', 'LOD 10'))
        for source, fragment in [('1.2 × 10^-8 M', '-8 M'), ('3.2e-6 M', '-6 M'), ('10⁻⁸ M', '⁻⁸ M'),
                                 ('10^{-12} M', '-12} M'), ('10<sup>-8</sup> M', '-8</sup> M'),
                                 ('1.2x10⁻⁸ M', '10⁻⁸ M'), ('1.2 x10⁻⁸ M', '10⁻⁸ M')]:
            with self.subTest(fragment=fragment):
                self.assertFalse(bridge.contains_quote(source, fragment))
        for source, quote in [('matrix 10% human serum', '10% human serum'), ('index 100', '100'),
                              ('value -8 M', '-8 M'), ('matrix 10⁻⁸ M', '10⁻⁸ M')]:
            self.assertTrue(bridge.contains_quote(source, quote))
        m = dict(origin='reported', condition='Sensor A', metric='LOD', value='3', unit='mM')
        left = 'Sensor A had a measured detection threshold LOD of'
        end = '3 mM'
        for gap in ('\n\n', '\n                ', '\nFigure 1 ', '\n† ', '\nNote: ', '\nTable 2 '):
            content = left + gap + end
            with self.subTest(gap=gap), self.assertRaisesRegex(ValueError, '跨栏'):
                bridge.measurements.validate(dict(kind='observed', measurement=m, quote=content),
                    dict(kind='paper', locator='test.pdf p.1 layout chars 1-200', content=content))
        # A wrapped result on the left may be restored without including the unrelated right column.
        source = dict(kind='paper', locator='test.pdf p.1 chars 1-200', content=left+'\n'+end,
                      layout_text=left+'      unrelated right column\n  '+end+'                         right')
        bridge.measurements.validate(dict(kind='observed', measurement=m, quote=source['content']), source)

    def test_plain_pdf_layout_is_bound_at_capture(self):
        writer = PdfWriter()
        self.add_text_page(writer, b'Group A LOD 3 mM')
        writer.write(bridge.PAPERS / 'trial.pdf')
        src = self.call('paper', dict(file='trial.pdf'))
        (bridge.PAPERS / 'trial.pdf').unlink()
        delta = self.sample('Group A LOD 3 mM', dict(origin='reported', condition='Group A', metric='LOD', value='3', unit='mM'))
        delta['patch']['evidence']['add'][0].update(locator=src['locator'], observation_id=src['observation_id'])
        self.assertTrue(self.call('commit', delta)['committed'])
        self.assertNotIn('layout_text', self.call('recall', dict(observation_id='O1')))
        self.assertEqual(self.call('recall', {})['comparison']['bound'], 1)
        # Simulate an older database which never captured a layout, leaving the historical state intact.
        db = bridge.sqlite3.connect(bridge.ROOT / '.research' / 'ses_test.sqlite3')
        with db:
            db.execute('DELETE FROM source_layout')
        db.close()
        self.call('commit', dict(base_version=1, patch=dict(next_checks=dict(add=['复核原页']))))
        current = self.call('recall', {})
        self.assertIn('measurement', current['state']['evidence'][0])
        self.assertEqual(current['comparison']['bound'], 0)
        self.assertEqual(current['comparison']['needs_recheck'], ['E1'])
        audit = self.call('audit', dict(version=1, text='[E1]'))
        self.assertEqual(audit['numeric_unbound'], ['E1'])
        self.assertIn('历史绑定', str(audit['review_flags']))
        ev = current['state']['evidence'][0] | dict(claim='重新报数')
        with self.assertRaisesRegex(ValueError, '版面'):
            self.call('commit', dict(base_version=2, patch=dict(evidence=dict(update=[ev]))))

    def test_field_hints_only_offer_validated_local_rows(self):
        line = 'Group B response median 2.40 ± 0.07 nM (SEM) n=15'
        header = '| Matrix | LOQ (pM) | Analyte |'
        table = header + '\n| --- | --- | --- |\n| buffer | 0.50 | RNA-X |'
        ef = 'Ag substrate showed an EF of 1.6 × 10⁵ for dye at 5 nM.'
        (bridge.PAPERS / 'examples.md').write_text('\n'.join([line, table, ef, line]), encoding='utf8')
        src = self.call('paper', dict(file='examples.md'))
        hints = src['field_hints']
        self.assertEqual([h['measurement']['metric'] for h in hints], ['response', 'LOQ', 'EF'])
        self.assertEqual(hints[0]['measurement']['error_type'], 'SE')
        self.assertEqual(hints[1]['measurement']['value'], '0.50')
        self.assertEqual(hints[1]['measurement']['matrix'], 'buffer')
        self.assertEqual(hints[2]['measurement']['concentration'], '5 nM')
        for hint in hints:
            self.assertIn(hint['quote'], src['content'])
            bridge.measurements.validate(dict(kind='observed', **hint), src)
        self.assertEqual(self.call('recall', {})['base_version'], 0)
        self.assertNotIn('field_hints', self.call('recall', dict(observation_id='O1')))
        for bad in (line.replace('(SEM)', ''), table.replace('0.50', '0.50 nM'), table + '\n| buffer | 0.50 | RNA-X |',
                    ef.replace('10⁵', '10⁵ nM'), line.replace('response', 'response     result')):
            with self.subTest(bad=bad):
                self.assertEqual(bridge.measurements.field_hints(src | dict(content=bad)), [])
        self.assertEqual(bridge.measurements.field_hints(src | dict(content=line, locator='a.pdf p.1 chars 1-60')), [])

    def test_limit_definition_binds_only_explicit_local_criterion(self):
        line = 'The dSERS assay for RNA-X in 10% human serum at 5 nM achieved an LOD of 2.0 fM (S/N = 3).'
        (bridge.PAPERS / 'a.txt').write_text(line, encoding='utf8')
        src = self.call('paper', dict(file='a.txt'))
        hint, = src['field_hints']
        m = dict(origin='reported', metric='LOD', condition='RNA-X', method='dSERS', analyte='RNA-X',
                 matrix='10% human serum', concentration='5 nM', limit_definition='S/N = 3', value='2.0', unit='fM')
        self.assertEqual(hint['measurement'], m)
        row = dict(kind='observed', **hint)
        for change in (dict(limit_definition='S/N = 30'), dict(limit_definition='3'), dict(metric='dSERS'),
                       dict(concentration='2.0 fM'), dict(statistic='mean'), dict(value='5', unit='nM', concentration='2.0 fM')):
            with self.subTest(change=change), self.assertRaises(ValueError):
                bridge.measurements.validate(row | dict(measurement=m | change), src)
        for bad in (line.replace('S/N = 3', 'S/N = 3.5'), line.replace('S/N = 3', 'S/N = 3, 5 pM'),
                    line.replace('S/N = 3', 'n=3'), line.replace('5 nM', '5 nM and 8 nM')):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                bridge.measurements.validate(row | dict(quote=bad), src | dict(content=bad))
        for bad in (line.replace('in 10%', 'in    10%'), line.replace('RNA-X', 'RNA-X or Y'),
                    line.replace('in 10%', 'in another group and 10%'), line.replace('2.0', '<2.0')):
            self.assertEqual(bridge.measurements.field_hints(src | dict(content=bad)), [])
        self.assertEqual(bridge.measurements.field_hints(src | dict(locator='x.pdf p.1 chars 1-98',
                                                                    layout_text=line.replace('in 10%', 'in    10%'))), [])
        study = dict(id='E1', observation_id=src['observation_id'], claim='虚构实验的检测限', url='', locator=src['locator'], **row)
        req = dict(id='R1', condition='可比性', status='unresolved', evidence=['E1'])
        self.call('commit', dict(base_version=0, patch=dict(evidence=dict(add=[study]), requirements=dict(add=[req]))))
        view = self.call('recall', {})['comparison']
        self.assertEqual(view['matrix'][0]['limit_definition'], 'S/N = 3')
        self.assertEqual(view['reported_field_counts']['limit_definition'], 1)
        self.assertEqual(view['reported_field_counts']['statistic'], 0)
        self.assertEqual(view['needs_recheck'], [])

    def test_limit_and_experimental_concentration_cannot_swap_without_criterion(self):
        line = 'The dSERS assay for RNA-X in 10% human serum at 5 nM achieved an LOD of 2.0 fM.'
        src = dict(kind='paper', content=line, locator='a.txt chars 1-82')
        hint, = bridge.measurements.field_hints(src)
        m = hint['measurement']
        self.assertEqual((m['value'], m['unit'], m['concentration']), ('2.0', 'fM', '5 nM'))
        for text, change in [(line, dict(value='5', unit='nM', concentration='2.0 fM')),
                             (line.replace('at 5', 'with 5'), {}), (line.replace('5 nM', '5 nM/s'), {}),
                             (line.replace(' at 5 nM', ''), dict(concentration='10%'))]:
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, 'concentration'):
                bridge.measurements.validate(dict(kind='observed', quote=text, measurement=m | change),
                                             src | dict(content=text))

    def test_limit_hints_markdown_and_explicit_replicates(self):
        text = ('| Analyte | Matrix | Method | Concentration | Criterion | LOD (fM) | n |\n'
                '| --- | --- | --- | --- | --- | --- | --- |\n'
                '| RNA-X | plasma | dSERS | 5 nM | 3σ/slope | 0.80 | 5 |\n'
                '| RNA-Y | serum | SERS | 2 nM | S/N=3 | 1.20 | 6 |\n'
                'The dSERS assay for miRNA-21 in 10% human serum achieved an LOD of 1.2 × 10⁻¹³ M (n=5, independent replicates).')
        (bridge.PAPERS / 'a.md').write_text(text, encoding='utf8')
        src = self.call('paper', dict(file='a.md'))
        hints = src['field_hints']
        self.assertEqual(len(hints), 3)
        m = hints[0]['measurement']
        for key, value in dict(analyte='RNA-X', matrix='plasma', method='dSERS', concentration='5 nM',
                               limit_definition='3σ/slope', n='5').items():
            self.assertEqual(m[key], value)
        self.assertEqual(hints[2]['measurement']['replicate_type'], 'independent')
        self.assertEqual(hints[2]['measurement']['n'], '5')
        self.assertNotIn('limit_definition', hints[2]['measurement'])
        for field in ('limit_definition', 'concentration', 'method', 'n'):
            wrong = m | {field: hints[1]['measurement'][field]}
            with self.subTest(field=field), self.assertRaises(ValueError):
                bridge.measurements.validate(dict(kind='observed', quote=hints[0]['quote'], measurement=wrong), src)
        localized = bridge.measurements.field_hints(src | dict(content=text.replace('Criterion', '检测限判据')))
        self.assertEqual(localized[0]['measurement']['limit_definition'], '3σ/slope')
        for name in ('Other', 'Sample', 'Method', '定量限判据'):
            header = m['table_header'].replace('Criterion', name)
            with self.assertRaises(ValueError):
                bridge.measurements.validate(dict(kind='observed', quote=hints[0]['quote'], measurement=m | dict(table_header=header)),
                                             src | dict(content=text.replace('Criterion', name)))

    def test_assay_roles_and_explicit_replicates(self):
        line = 'The dSERS assay for RNA-X in serum at 5 nM achieved an LOD of 2.0 fM (S/N = 3) (n=4, technical replicates).'
        src = dict(kind='paper', locator='a.md chars 1-500', content=line)
        hint, = bridge.measurements.field_hints(src)
        m = hint['measurement']
        alternate = 'For RNA-X in serum at 5 nM, dSERS yielded an LOD of 2.0 fM (S/N = 3) (n = 4, technical replicates).'
        for text in (line, alternate):
            with self.subTest(text=text):
                other, = bridge.measurements.field_hints(src | dict(content=text))
                self.assertEqual(other['measurement'], m)
                for change in (dict(analyte='serum', matrix='RNA-X'), dict(method='serum'), dict(matrix='RNA-X'),
                               dict(analyte='RNA'), dict(replicate_type='biological'), dict(n='3')):
                    with self.subTest(change=change), self.assertRaises(ValueError):
                        bridge.measurements.validate(dict(kind='observed', quote=text, measurement=m | change), src | dict(content=text))
        for wording in ('technical limitations', 'not technical replicates', 'technical and biological replicates',
                        'technical replicates, not independent samples', 'non-technical replicates', 'no technical replicates'):
            text = line.replace('technical replicates', wording)
            with self.subTest(wording=wording), self.assertRaisesRegex(ValueError, 'replicate_type'):
                bridge.measurements.validate(dict(kind='observed', quote=text, measurement=m), src | dict(content=text))
        stats = 'Group B signal mean 3.20 ± 0.10 nM (SD) n=4, biological replicates.'
        h, = bridge.measurements.field_hints(src | dict(content=stats))
        self.assertEqual((h['measurement']['replicate_type'], h['measurement']['n'], h['measurement']['statistic'],
                          h['measurement']['error_type']), ('biological', '4', 'mean', 'SD'))

    def test_table_roles_and_replicates_need_unique_matching_columns(self):
        header = '| Analyte | Matrix | LOD (fM) | n | Replicate type |'
        row = '| RNA-X | serum | 2.0 | 4 | technical |'
        def source(head, data):
            return dict(kind='paper', locator='a.md chars 1-500', content=head+'\n| --- | --- | --- | --- | --- |\n'+data)
        src = source(header, row)
        hint, = bridge.measurements.field_hints(src)
        base = hint['measurement']
        for change in (dict(method='serum'), dict(analyte='RNA'), dict(replicate_type='independent'), dict(matrix='RNA-X')):
            with self.subTest(change=change), self.assertRaises(ValueError):
                bridge.measurements.validate(dict(kind='observed', quote=row, measurement=base | change), src)
        self.assertEqual((base['replicate_type'], base['n']), ('technical', '4'))
        for name, value in [('n', '6'), ('Sample size', '4'), ('Notes', 'technical'), ('Replicate type', 'not technical'),
                            ('Replicate type', 'technical and biological')]:
            head, data = header.replace('Replicate type', name), row.replace('technical', value)
            fields = base | dict(table_header=head)
            if name in ('n', 'Sample size'):
                fields.pop('replicate_type')
            with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                bridge.measurements.validate(dict(kind='observed', quote=data, measurement=fields), source(head, data))
        head = header.replace('Analyte', '分析物').replace('Matrix', '基质').replace('Replicate type', '重复类型')
        zh, = bridge.measurements.field_hints(source(head, row.replace('technical', '独立重复')))
        self.assertEqual(zh['measurement']['replicate_type'], 'independent')

    def test_superscript_requires_unique_raised_pdf_glyphs_and_original_quote(self):
        writer = PdfWriter()
        for size, x, y in [(8, 104, 104), (8, 104, 100), (12, 104, 104), (8, 150, 104), (8, 104, 96)]:
            self.add_text_page(writer, (f'Sensor A LOD 10) Tj ET BT /F1 {size} Tf {x} {y} Td (-13) Tj ET '
                                        f'BT /F1 12 Tf {x+12} 100 Td ( M').encode())
        self.add_text_page(writer, b'Sensor A LOD 10) Tj ET BT /F1 8 Tf 104 104 Td (-13) Tj ET '
                           b'BT /F1 12 Tf 116 100 Td ( M) Tj ET BT /F1 12 Tf 10 80 Td (Sensor B LOD 10-13 M')
        path = bridge.PAPERS / 'powers.pdf'
        writer.write(path)
        source = self.call('paper', dict(file='powers.pdf'))
        raw = 'Sensor A LOD 10-13 M'
        self.assertEqual(source['content'], raw)
        self.assertEqual(source['superscripts'][0]['value'], '10⁻¹³')
        self.assertEqual(source['superscripts'][0]['offset'], raw.index('10'))
        for page in range(2, 7):
            with self.subTest(page=page):
                self.assertNotIn('superscripts', self.call('paper', dict(file='powers.pdf', page=page)))
        path.unlink()
        self.assertEqual(self.call('recall', dict(observation_id='O1'))['superscripts'], source['superscripts'])
        self.assertEqual(self.call('recall', dict(observation_id='O1', length=10))['superscripts'], [])
        m = dict(origin='reported', condition='Sensor A', metric='LOD', value='10⁻¹³', unit='M')
        delta = self.sample(raw, m)
        row = delta['patch']['evidence']['add'][0]
        for oid, quote, measurement in [('O2', raw, m), ('O1', raw.replace('10-13', '10⁻¹³'), m),
                                        ('O1', raw, m | dict(value='10-13', range_low='10', range_high='13')),
                                        ('O1', raw, m | dict(value='10⁻¹²'))]:
            row.update(observation_id=oid, locator=self.call('recall', dict(observation_id=oid))['locator'],
                       quote=quote, measurement=measurement)
            with self.subTest(oid=oid, quote=quote, measurement=measurement), self.assertRaises(ValueError):
                self.call('commit', delta)
        row.update(observation_id='O1', locator=source['locator'], quote=raw, measurement=m)
        self.call('commit', delta)
        self.assertEqual(self.call('recall', {})['comparison']['matrix'][0]['value'], '10⁻¹³')
        self.assertEqual(self.call('audit', dict(version=1, text=f'“{raw}”[E1]'))['status'], 'matched')

    def test_split_exponent_runs_must_share_raised_baseline(self):
        writer = PdfWriter()
        for x, y, size in [(107, 104, 8), (107, 100, 8), (107, 106, 8), (107, 104, 12), (148, 104, 8)]:
            self.add_text_page(writer, (f'Sensor A LOD 10) Tj ET BT /F1 8 Tf 104 104 Td (-) Tj ( ) Tj ET '
                                        f'BT /F1 {size} Tf {x} {y} Td (17) Tj ET BT /F1 12 Tf {x+9} 100 Td ( M').encode())
        writer.write(bridge.PAPERS / 'split.pdf')
        src = self.call('paper', dict(file='split.pdf'))
        self.assertEqual(src['content'], 'Sensor A LOD 10- 17 M')
        self.assertEqual(src['superscripts'][0]['raw'], '10- 17')
        self.assertEqual(src['superscripts'][0]['value'], '10⁻¹⁷')
        for page in range(2, 6):
            self.assertNotIn('superscripts', self.call('paper', dict(file='split.pdf', page=page)))
        m = dict(origin='reported', condition='Sensor A', metric='LOD', value='10⁻¹⁷', unit='M')
        delta = self.sample(src['content'], m)
        delta['patch']['evidence']['add'][0].update(observation_id='O1', locator=src['locator'])
        self.call('commit', delta)
        self.assertEqual(self.call('recall', {})['comparison']['bound'], 1)
        for fragment in ('17 M', 'Sensor A LOD 10', 'Sensor A LOD 10-'):
            self.assertFalse(bridge.contains_quote(src['content'], fragment))
        import pdf_typography
        page = writer.pages[0]
        for bad in ['10-17 M', '10- 17 M', '10-    17 M']:
            self.assertEqual(pdf_typography.superscripts(page, src['content']+'\n'+bad, src['content'], 0, 21), [])
        for text, layout in [('10- 179 M', '10- 17 M'), ('10- 17 M', '10- 179 M')]:
            self.assertEqual(pdf_typography.superscripts(page, text, layout, 0, len(text)), [])
        with self.assertRaises(ValueError):
            bridge.measurements.validate(dict(kind='observed', quote=src['content'], measurement=m),
                                         dict(kind='paper', locator='split.md chars 1-21', content=src['content']))

    def test_tex_inline_exponent_requires_literal_closed_expression_and_unit(self):
        val = r'\( 10 ^ { - 17 } \)'
        text = f'Sensor A LOD {val} M'
        m = dict(origin='reported', condition='Sensor A', metric='LOD', value=val, unit='M')
        (bridge.PAPERS / 'wrapped.md').write_text(text, encoding='utf8')
        self.assertEqual(self.call('paper', dict(file='wrapped.md'))['inline_powers'],
                         [dict(offset=text.index(val), value=val, unit='M')])
        for bad in [text + '/L', text.replace(' M', '    M'), text.replace('17', '1 7'), text.replace('17', '1\n7')]:
            self.assertEqual(bridge.measurements.inline_powers(bad), [])
        for valid in [val, r'\(10^{-17}\)', r'\( 2.60 \times 10 ^ { − 17 } \)']:
            line = text.replace(val, valid)
            source = dict(kind='paper', locator='math.md chars 1-100', content=line)
            self.assertEqual(bridge.measurements.inline_powers(line)[0]['value'], valid)
            bridge.measurements.validate(dict(kind='observed', quote=line, measurement=m | dict(value=valid)), source)
        for bad in [r'\( 10 ^ { - 1 7 } \)', r'\( 10 ^ { - 17 \)', r'\( 10 - 17 \)',
                    r'\( 10 ^ { - 17 } $', r'\( 10 ^ { - 17 }', r'\( 10 ^ { - 17 } + 1 \)']:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                bridge.measurements.number(bad)
        for fragment in ('17 } \\) M', '10 ^ { - 17 } \\) mM', r'\( 10'):
            self.assertFalse(bridge.contains_quote(text, fragment))
        for wrong in [dict(value='10⁻¹⁷'), dict(unit='mM'), dict(value=val.replace('17', '18'))]:
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                self.call('commit', self.sample(text, m | wrong))
        self.call('commit', self.sample(text, m))

    def test_nearby_markdown_math_cannot_consume_the_next_power(self):
        values = [r'\( 10 ^ { - 17 } \)', r'\(2.60 \times 10^{-9}\)', r'$2.60 \times 10^{-9}$']
        for value in values:
            text = rf'\( x \) and \(10^2\): sensor A LOD {value} M.'
            with self.subTest(value=value):
                self.assertEqual(bridge.measurements.inline_powers(text),
                                 [dict(offset=text.index(value), value=value, unit='M')])
        for bad in [r'\( 10 ^ { - \) \( 17 } \) M', r'\( 10 \div 10^{-8} \) M', r'$10^{2}$    M']:
            self.assertEqual(bridge.measurements.inline_powers(bad), [])

    def test_limit_hints_preserve_provenance_across_pdf_and_companion(self):
        writer = PdfWriter()
        self.add_text_page(writer, b'Sensor A LOD 10) Tj ET BT /F1 8 Tf 104 104 Td (-13) Tj ET '
                           b'BT /F1 12 Tf 116 100 Td ( M in serum.')
        writer.write(bridge.PAPERS / 'trial.pdf')
        companion = bridge.PAPERS / 'trial' / 'full.md'
        companion.parent.mkdir()
        val = r'\( 10 ^ { - 13 } \)'
        companion.write_text(rf'\(x\) was fixed. Sensor A LOD {val} M in serum.', encoding='utf8')
        records = []
        for i, name in enumerate(('trial.pdf', 'trial/full.md'), 1):
            src = self.call('paper', dict(file=name))
            hint, = src['field_hints']
            self.assertEqual(hint['quote'], 'LOD ' + ('10-13' if i == 1 else val) + ' M in serum')
            self.assertEqual(hint['measurement'], dict(origin='reported', metric='LOD', condition='serum',
                                                       value='10⁻¹³' if i == 1 else val, unit='M'))
            records.append(dict(id=f'E{i}', observation_id=src['observation_id'], kind='observed', claim='reported limit',
                                locator=src['locator'], url='', **hint))
        req = dict(id='R1', condition='reported limit', status='unresolved', evidence=['E1', 'E2'])
        self.call('commit', dict(base_version=0, patch=dict(requirements=dict(add=[req]), evidence=dict(add=records))))
        view = self.call('recall', {})['comparison']
        self.assertEqual(view['bound'], 2)
        self.assertEqual(view['companion_notation_differences'], [['E1', 'E2']])
        wrong = records[0] | dict(measurement=records[1]['measurement'])
        with self.assertRaises(ValueError):
            self.call('commit', dict(base_version=1, patch=dict(evidence=dict(update=[wrong]))))
        self.assertEqual(self.call('recall', {})['base_version'], 1)
        for text in (f'LOD {val} M', f'LOD < {val} M in serum.', f'LOD {val} M in serum and buffer.',
                     f'LOD {val} M    in serum.', f'LOD {val} M\n\nin serum.', f'LOD {val} M in serum, respectively.',
                     f'LOD {val} M in serum'):
            companion.write_text(text, encoding='utf8')
            with self.subTest(text=text):
                self.assertNotIn('field_hints', self.call('paper', dict(file='trial/full.md')))

    def test_full_power_and_unit_required_even_for_dimensionless_results(self):
        base = dict(condition='Sensor A', metric='LOD', origin='reported', unit='dimensionless')
        for token, short in [('10⁻¹⁷', '10⁻¹'), ('10⁺⁹', '10'), (r'\( 10 ^ { - 17 } \)', '10 ^ { - 17 }'),
                             ('$10^{-17}$', '10^{-17}'), ('10<sup>-17</sup>', '10<sup>-17</sup>')]:
            line = f'Sensor A LOD {token} M'
            for quote, value in [(line, short), (line[:-2], token)]:
                delta = self.sample(line, base | dict(value=value))
                delta['patch']['evidence']['add'][0]['quote'] = quote
                with self.subTest(token=token, quote=quote), self.assertRaises(ValueError):
                    self.call('commit', delta)
        header = '| Sensor | LOD (M) |'
        row = '| Sensor A | 10⁻¹⁷ |'
        src = dict(kind='paper', locator='data.md chars 1-70', content=header+'\n| --- | --- |\n'+row)
        for val in ['10⁻¹', '10⁻¹⁷']:
            record = dict(kind='observed', quote=row, measurement=base | dict(value=val, table_header=header, unit='M'))
            if val == '10⁻¹':
                with self.assertRaises(ValueError):
                    bridge.measurements.validate(record, src)
            else:
                bridge.measurements.validate(record, src)
        self.assertEqual(self.call('recall', {})['base_version'], 0)
        self.call('commit', self.sample('Sensor A LOD 10⁻¹⁷ M', base | dict(value='10⁻¹⁷', unit='M')))

    def test_wrapped_field_still_requires_a_single_column(self):
        left = 'Sensor A achieved a very low detection'
        text = left + '\nlimit of 5 fM'
        m = dict(origin='reported', condition='Sensor A', metric='detection\nlimit', value='5', unit='fM')
        row = dict(kind='observed', quote=text, measurement=m)
        src = dict(kind='paper', locator='trial.pdf p.1 chars 1-60', content=text, layout_text=text)
        bridge.measurements.validate(row, src)
        for gap in ('    ', '\n\n', '\n             ', '\n† '):
            with self.subTest(gap=gap), self.assertRaises(ValueError):
                bridge.measurements.validate(row, src | dict(layout_text=text.replace('\n', gap)))

    def test_index_raw_typography_legacy_sync_and_collisions(self):
        path = bridge.PAPERS / 'm.md'
        line = 'The measured EF was 10⁷ for the test substrate.'
        path.write_text(line, encoding='utf8')
        obs = self.indexed_observation('substrate')
        self.assertEqual(obs['content'], line)
        for s in (line.replace('10⁷', '107'), line.replace('10⁷', '10⁶'), 'EF was 10'):
            self.assertNotEqual(self.call('know', dict(action='verify_quote', paper_id='m', quote=s))['status'], 'matched')
        conn = know_layer.connect()
        with conn:
            conn.execute('UPDATE file_index SET format_version=1')
            conn.execute("INSERT INTO claims(paper_id,concept,quote,anchor,heading_path,model,prompt_id) "
                         "VALUES('m','EF','bogus','pdeadbeef','','test','v1')")
        conn.close()
        with self.assertRaisesRegex(ValueError, 'sync'):
            self.call('know', dict(action='read_anchor', cite=obs['cite']))
        self.assertEqual(self.call('know', dict(action='sync'))['indexed'], 1)
        with self.assertRaisesRegex(ValueError, 'claim'):
            self.call('know', dict(action='read_anchor', cite='cite://m/pdeadbeef'))
        path.write_text(line + '\n' + line.replace('10⁷', '107'), encoding='utf8')
        with self.assertRaisesRegex(ValueError, 'sync'):
            self.call('know', dict(action='read_anchor', cite=obs['cite']))
        self.call('know', dict(action='sync'))
        with self.assertRaisesRegex(ValueError, '多个段落'):
            self.call('know', dict(action='read_anchor', cite=obs['cite']))
        self.assertEqual(self.call('recall', {})['recovery']['sources'], 1)

    def test_anchor_never_archives_neighbors_or_borrows_pages(self):
        writer = PdfWriter()
        for line in (b'Alpha unique text', b'Beta neighboring data'):
            self.add_text_page(writer, line)
        writer.write(bridge.PAPERS / 'trial.pdf')
        obs = self.indexed_observation('Alpha')
        self.assertEqual(obs['context_only'][0]['page'], 2)
        self.assertNotIn('Beta', self.call('recall', dict(observation_id='O1'))['content'])
        delta = self.sample('Beta neighboring data', {})
        ev = delta['patch']['evidence']['add'][0]
        ev.pop('measurement')
        ev.update(locator=obs['locator'], observation_id='O1')
        with self.assertRaises(ValueError):
            self.call('commit', delta)
        ev.update(quote='Alpha unique text')
        self.call('commit', delta)
        self.assertEqual(self.call('audit', dict(version=1, text='p.1 [E1]'))['status'], 'matched')
        self.assertEqual(self.call('audit', dict(version=1, text='p.2 [E1]'))['status'], 'issues')
        self.assertEqual(bridge.measurements.document(ev), 'trial.pdf')

    def test_know_layer_sync_search_anchor_verify_and_flag(self):
        # 1. Drop a Markdown paper, a PDF, and a paper-prep doi_map.json into papers/
        (bridge.PAPERS / 'study_a.md').write_text(
            '# Digital SERS Assay\n\n'
            'The dSERS platform achieved an LOD of 1.2 fM for miRNA-21 in 10% human serum (10.1021/acsnano.test1).\n\n'
            '中文对照实验表明血清基质存在干扰。\n', encoding='utf8')
        (bridge.PAPERS / 'doi_map.json').write_text(json.dumps([
            dict(stem='study_a', doi='10.1021/acsnano.test1', canonical_title='Digital SERS Assay', year=2026, verified=True)
        ]), encoding='utf8')
        writer = PdfWriter()
        self.add_text_page(writer, b'PDF baseline achieved 0.85 AUC on external cohort.')
        writer.write(bridge.PAPERS / 'study_b.pdf')

        # 2. Incremental sync (1st indexes 2, 2nd skips 2)
        s1 = self.call('know', dict(action='sync'))
        self.assertEqual((s1['indexed'], s1['skipped'], s1['total_papers']), (2, 0, 2))
        s2 = self.call('know', dict(action='sync'))
        self.assertEqual((s2['indexed'], s2['skipped']), (0, 2))
        val = self.call('know', dict(action='validate'))
        self.assertTrue(val['ready'])
        self.assertEqual(val['papers'], 2)

        # 3. English FTS5 search + 2-char CJK LIKE fallback
        en_hits = self.call('know', dict(action='search', query='miRNA-21'))
        self.assertTrue(en_hits['hits'])
        self.assertEqual(en_hits['hits'][0]['doi'], '10.1021/acsnano.test1')
        self.assertEqual(en_hits['hits'][0]['identity_status'], 'clean')
        cjk_hits = self.call('know', dict(action='search', query='干扰'))
        self.assertTrue(cjk_hits['hits'])

        # 4. read_anchor creates a session O observation that commits & audits cleanly
        cite = en_hits['hits'][0]['cite']
        obs = self.call('know', dict(action='read_anchor', cite=cite, context_window=0))
        self.assertRegex(obs['observation_id'], r'^O\d+$')
        ev = dict(id='E1', observation_id=obs['observation_id'], kind='observed', url='',
                  locator=obs['locator'], claim='miRNA-21 LOD',
                  quote='The dSERS platform achieved an LOD of 1.2 fM for miRNA-21 in 10% human serum (10.1021/acsnano.test1).')
        req = dict(id='R1', condition='锚点回读入证', status='supported', evidence=['E1'])
        self.call('commit', dict(base_version=0, patch=dict(requirements=dict(add=[req]), evidence=dict(add=[ev]))))
        audit = self.call('audit', dict(version=1, text='“The dSERS platform achieved an LOD of 1.2 fM”[E1]'))
        self.assertEqual(audit['status'], 'matched')

        # 5. verify_quote checks a draft claim against local corpus
        ver = self.call('know', dict(action='verify_quote', quote='achieved an LOD of 1.2 fM for miRNA-21'))
        self.assertEqual(ver['status'], 'matched')
        self.assertEqual(ver['matches'][0]['cite'], cite)

        # 6. flag marks a know claim without deleting it
        conn = know_layer.connect()
        try:
            with conn:
                cur = conn.execute(
                    'INSERT INTO claims(paper_id,concept,quote,anchor,heading_path,model,prompt_id) VALUES (?,?,?,?,?,?,?)',
                    ('study_a', 'lod', '1.2 fM', obs['anchor'], 'Digital SERS Assay', 'test', 'v2'),
                )
                cid = cur.lastrowid
        finally:
            conn.close()
        flagged = self.call('know', dict(action='flag', claim_id=cid, note='需核对独立重复次数'))
        self.assertTrue(flagged['flagged'])
        info = self.call('know', dict(action='paper', paper_id='study_a'))
        self.assertEqual(info['claims'][0]['conflicting'], '需核对独立重复次数')

        # 7. research_prep status, sync, and path traversal rejection
        st = self.call('prep', dict(action='status'))
        self.assertEqual(st['folder_stats']['pdfs'], 1)
        self.assertEqual(st['folder_stats']['markdowns'], 1)
        self.assertTrue(st['kb']['ready'])
        with self.assertRaises(ValueError):
            self.call('prep', dict(action='status', folder='../'))


if __name__ == '__main__':
    unittest.main()
