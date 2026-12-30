"""Offline checks. Use a temporary database and synthetic source material."""

import tempfile
import os
import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

import bridge
import know_layer
import validate_local


class ResearchTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name).resolve()
        self.enterContext(patch.object(bridge, 'ROOT', root))
        self.enterContext(patch.object(bridge, 'PAPERS', root / 'papers'))
        self.enterContext(patch.object(know_layer, 'ROOT', root))
        self.enterContext(patch.object(know_layer, 'PAPERS', root / 'papers'))
        bridge.PAPERS.mkdir()

    def call(self, op, args, session='ses_test'):
        return bridge.handle(dict(op=op, args=args, session=session))

    def test_local_acceptance_requires_current_request_and_assistant_records(self):
        lab = bridge.ROOT
        log = lab / 'route.jsonl'
        idle = lab / 'audit.jsonl'
        primary = dict(providerID='magpie', id='group/local-origin-qwen4-35b-a3b', variant='xhigh', kind='primary')
        ok = dict(assistants=1, matching=1)
        event = b'{"type":"step_finish","sessionID":"ses_fixture"}\n'

        def simulate(*args, **kwargs):
            with log.open('a', encoding='utf8') as f:
                for row in requests:
                    f.write(json.dumps(row) + '\n')
            if reports:
                idle.write_text(''.join(json.dumps(r) + '\n' for r in reports), encoding='utf8')
            return subprocess.CompletedProcess([], 0, event, b'')

        with patch.object(validate_local.subprocess, 'run', side_effect=simulate), patch('builtins.print'):
            for requests, reports in [([], [ok]), ([primary], []), ([primary], [dict(assistants=0, matching=0)]),
                                      ([primary], [dict(assistants=1, matching=0), ok]),
                                      ([primary, primary | dict(kind='generate', variant='other')], [ok])]:
                log.write_text(json.dumps(primary) + '\n')
                idle.write_text(json.dumps(ok) + '\n')
                with self.subTest(requests=requests, reports=reports), self.assertRaises(RuntimeError):
                    validate_local.run(lab, 'offline', 'ses_fixture')
            log.unlink()
            requests, reports = [primary, primary | dict(kind='generate')], [ok]
            self.assertEqual(validate_local.run(lab, 'offline'), 'ses_fixture')
            review = dict(status='reviewed', checked_version=1, calls=1, selected_id='C0', verification_passed=False)
            for change in (dict(status='issues'), dict(calls=2), dict(verification_passed=True), {}):
                output = json.dumps(dict(last_answer_review=review | change))
                part = dict(tool='research_recall', state=dict(status='completed', output=output))
                event = json.dumps(dict(type='tool_use', sessionID='ses_fixture', part=part)).encode()
                if change:
                    with self.assertRaisesRegex(validate_local.AcceptanceError, 'review did not complete'):
                        validate_local.run(lab, 'offline', require_review=True)
                else:
                    self.assertEqual(validate_local.run(lab, 'offline', require_review=True), 'ses_fixture')
            requests = [primary]
            with self.assertRaisesRegex(validate_local.AcceptanceError, 'review did not complete'):
                validate_local.run(lab, 'offline', require_review=True)
            reports = [ok | dict(status='issues', version=1, quotes=1, issues=1, unbound=0)]
            with self.assertRaisesRegex(validate_local.AcceptanceError, 'citation checks'):
                validate_local.run(lab, 'offline', require_stats=True)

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
                     '[E9]', '“共 30 人。” 见段尾 [E1]', '“ ”[E1]', '“共 30 人。[E1]',
                     '合并编号 [E1,E2] 和 [E1]', '"31 人。"[E1]', '"30 人。[E1]',
                     '[E1]：“组内共 30 人。”', '“组内共 30 人。”\n[E1]：以下另起一条'):
            with self.subTest(text=text):
                result = check(text)
                self.assertEqual(result['status'], 'issues')
                self.assertTrue(result['issues'])
        self.assertEqual(check('纯文字，无编号。')['status'], 'no_citations')
        self.assertEqual(check('[E1]')['matched_quotes'], 0)
        self.assertEqual(self.call('recall', {})['base_version'], 1)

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

    def sample(self, text, measurement, kind='observed'):
        (bridge.PAPERS / 'data.txt').write_text(text, encoding='utf8')
        src = self.call('paper', dict(file='data.txt'))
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
        self.call('commit', dict(base_version=5, patch=dict(evidence=dict(add=[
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

    def test_duplicate_paper_read_hint_and_wal_mode(self):
        (bridge.PAPERS / 'dup.md').write_text('dSERS duplicate check.', encoding='utf8')
        first = self.call('paper', dict(file='dup.md'))
        self.assertNotIn('duplicate_of', first)
        second = self.call('paper', dict(file='dup.md'))
        self.assertEqual(second['duplicate_of'], first['observation_id'])
        self.assertIn('duplicate_hint', second)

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
            ('E2', 'Sensor B achieved LOD of 10−15 M in water', '10−15', 'M'),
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
