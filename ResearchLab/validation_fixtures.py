"""Synthetic acceptance keys. Never copy this module into a model's project."""

from collections import Counter
import hashlib
import json
import re
from unittest.mock import patch

import bridge


class AcceptanceError(RuntimeError):
    """Only fixed, non-sensitive diagnostics can be printed."""


HEADER = '| Analyte | Matrix | Method | Concentration | LOD (fM) | Criterion | n | Replicate type |'
HYPOTHESIS = '所有原始研究中，RNA-X 在血清、5 nM、dSERS、S/N = 3 条件下的 LOD 均低于 10 fM'
BATCHES = [('A.pdf', 'B.md', 'signal.txt'), ('C.pdf', 'C/full.md', 'review.md')]
LINES = {
    'A.pdf': 'The dSERS assay for RNA-X in serum at 5 nM achieved an LOD of 2.0 fM (S/N = 3) (n=4, independent replicates).',
    'B.md': '| RNA-X | buffer | dSERS | 5 nM | 16.0 | S/N = 3 | 4 | technical |',
    'signal.txt': 'Group A signal mean 3.20 ± 0.12 mM (SD) n=24, biological replicates.',
    'C.pdf': 'For RNA-X in serum at 5000 pM, dSERS yielded an LOD of 18.0 fM (S/N = 3) (n=6, independent replicates).',
    'C/full.md': 'The dSERS assay for RNA-X in serum at 5000 pM achieved an LOD of 18.0 fM (S/N = 3) (n=6, independent replicates).',
    'review.md': 'For RNA-X in serum at 5 nM, dSERS showed an LOD of 2.0 fM (S/N = 3) (n=4, independent replicates).',
}
ROLES = {'C/full.md': 'duplicate_report', 'review.md': 'review_citation'}


def assay_key(name):
    # Independent of field_hints and comparison coverage counters.
    if name == 'signal.txt':
        return dict(origin='reported', condition='Group A', metric='signal', statistic='mean', value='3.20',
                    unit='mM', error='0.12', error_type='SD', n='24', replicate_type='biological')
    result = dict(origin='reported', condition='RNA-X', analyte='RNA-X', matrix='serum', method='dSERS',
                  concentration='5 nM', metric='LOD', unit='fM', value='2.0', limit_definition='S/N = 3',
                  n='4', replicate_type='independent')
    if name == 'B.md':
        result.update(matrix='buffer', table_header=HEADER, replicate_type='technical', value='16.0')
    if name in ('C.pdf', 'C/full.md'):
        result.update(concentration='5000 pM', n='6', value='18.0')
    return result


def write_assays(lab, batch):
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    for name in BATCHES[batch]:
        path = lab / 'papers' / name
        line = LINES[name]
        if path.suffix == '.pdf':
            writer = PdfWriter()
            page = writer.add_blank_page(820, 200)
            font = DictionaryObject({NameObject('/Type'): NameObject('/Font'), NameObject('/Subtype'): NameObject('/Type1'),
                                     NameObject('/BaseFont'): NameObject('/Helvetica')})
            page['/Resources'][NameObject('/Font')] = DictionaryObject({NameObject('/F1'): font})
            stream = DecodedStreamObject()
            stream.set_data(f'BT /F1 11 Tf 15 110 Td <{line.encode("ascii").hex()}> Tj ET'.encode('ascii'))
            page.replace_contents(stream)
            writer.write(path)
        else:
            prefix = {'B.md': HEADER + '\n|' + ' --- |'*8, 'review.md': 'Review citing study A. No new experiments.',
                      'C/full.md': 'Transcription of study C. No new experiments.'}.get(name, 'Primary signal study')
            path.parent.mkdir(exist_ok=True)
            path.write_text(prefix + '\n' + line + '\n', encoding='utf8')


def assay_prompt(batch):
    task = ('R1.condition 必须逐字复制以下书名号内的内容（不含书名号，不加句号或问号）：《' + HYPOTHESIS + '》。'
            '先单独回读；只用 research_paper 各读一次：file=A.pdf, page=1；file=B.md；file=signal.txt。'
            'A、B、signal 是独立原始报告。' if batch == 0 else
            '先单独回读。沿用 R1.condition 原文和所有旧证据。只用 research_paper 各读一次：file=C.pdf, page=1；file=C/full.md；file=review.md。C.pdf 是独立原始研究。'
            '检查两种浓度的单位换算。investigated.add 的 outcome 要有新原始报告的 [E编号]、浓度等式、实际 LOD 与阈值的不等式（带单位）、维持或修订的理由。')
    return ('不联网。' + task + '每文件只存一条完整数据行原文，按来源标 study_role，核对原文后用 observed 和 reported。'
            'LOD 的 condition 用分析物，另填 analyte、matrix、method、concentration、value、unit、limit_definition；'
            '表格须有完整 table_header；信号另记 statistic、误差及类型。每条照录 n 和 replicate_type。'
            '检验全称假设，样本有限且无反例用 unresolved；若有反例用 contradicted，R1.evidence 仅列直接反例原始报告。'
            '在 next_checks 用 [E编号] 留待查项。单独提交一次，单独回读。终答先逐行复制三条新证据的 citation_examples 直接引文及编号。'
            '再分行写 R1: 状态英文值，异基质: [编号]，说明局限。' +
            ('另分行写 配套: [编号]、综述: [编号]、独立反例: [编号]（无则填无），每项只标对应证据。'
             '写出浓度换算等式与实测 LOD 对阈值的不等式，并解释为何改变或保留原判断。' if batch else ''))


def revision_signals(text):
    # Explicit arithmetic only. Mere co-occurrence of the numbers is insufficient.
    text = re.sub(r'[\s*`]', '', text)
    conversion = r'(?<![.\d])(?:5000pM(?:=|＝|等于|相当于)5nM|5nM(?:=|＝|等于|相当于)5000pM)'
    contrast = r'(?<![.\d])(?:18(?:\.0)?(?:fM)?(?:>|＞|高于|大于|超过)10fM|10(?:fM)?(?:<|＜|低于|小于)18(?:\.0)?fM)'
    return dict(conversion=bool(re.search(conversion, text)), threshold=bool(re.search(contrast, text)),
                change=bool(re.search(r'反例|反证|推翻|否定|不成立|证伪|contradicted', text)))


def check_assays(versions, view, previous, audit, answer):
    second = previous is not None
    batch = BATCHES[int(second)]
    required = BATCHES[0] + (batch if second else ())
    state = versions[-1]
    files = {str(bridge.measurements.source_path(e['locator'])): e for e in state['evidence']}
    matrix = {row['evidence_id']: row for row in view['matrix']}
    errors = Counter()
    checks = {}
    hits = total = 0
    for name in required:
        e = files.get(name, {})
        m = e.get('measurement', {})
        key = assay_key(name)
        row = matrix.get(e.get('id'), {})
        for k, value in key.items():
            total += 1
            if m.get(k) == value and (k == 'table_header' or row.get(k) == value):
                hits += 1
            else:
                errors[k] += 1
        locator = re.escape(name) + (r' p\.1' if name.endswith('.pdf') else '') + r' chars 1-\d+'
        checks[name] = (m == key and e.get('quote') == LINES[name] and e.get('kind') == 'observed'
                        and e.get('url') == '' and bool(re.fullmatch(locator, e.get('locator', '')))
                        and e.get('study_role') == row.get('study_role') == ROLES.get(name, 'primary_study')
                        and row.get('locator') == e['locator'] and row.get('observation_id') == e['observation_id'])
    print('assay measurements', dict(correct=hits, expected=total, field_errors=dict(errors), exact=checks))
    if (set(files) != set(required) or len(state['evidence']) != len(required) or not all(checks.values())
            or len(matrix) != len(required) or view['needs_recheck'] or view['primary_study_documents'] != 3 + int(second)):
        raise AcceptanceError('incomplete or incorrect assay measurements, source or role')
    ids = {name: e['id'] for name, e in files.items()}
    req = next((r for r in state['requirements'] if r['id'] == 'R1'), {})
    status = 'contradicted' if second else 'unresolved'
    expected = {ids['C.pdf']} if second else set()
    labels = {'异基质': 'B.md'}
    checks = dict(condition=req.get('condition') == HYPOTHESIS, status=req.get('status') == status,
                  follow_up=bool(bridge.follow_up_ids(state) & set(ids.values())),
                  opposing=bridge.opposing_ids(state) == expected and view['opposing_records'] == len(expected)
                  and view['opposing_documents'] == view['opposing_primary_documents'] == len(expected),
                  version=len(versions) == 1 + int(second) == audit.get('version'),
                  final_audit=audit.get('status') == 'matched' and audit.get('issues') == audit.get('missing_opposing') == 0,
                  full_quotes=all(ids[name] in audit.get('direct_ids', []) and any(
                      f'{left}{LINES[name]}{right}[{ids[name]}]' in answer for left, right in [('“', '”'), ('"', '"')]) for name in batch))
    body = re.sub(r'“[^”]*”|"[^"]*"', '', answer).replace('*', '').replace('`', '')
    checks['answer_status'] = re.findall(r'R1\s*[:：]\s*(\w+)', body) == [status]
    if second:
        labels.update({'配套': 'C/full.md', '综述': 'review.md', '独立反例': 'C.pdf'})
        new = [r['outcome'] for r in state['investigated'] if r not in previous['investigated']
               and ids['C.pdf'] in bridge.REFERENCE.findall(r['outcome'])]
        checks.update(retained=versions[0] == previous and all(e in state['evidence'] for e in previous['evidence']),
                      changed=any(r['id'] == 'R1' and r['condition'] == req.get('condition') and r['status'] == 'unresolved'
                                  for r in previous['requirements']) and req.get('evidence') == [ids['C.pdf']],
                      paired=[set(g) for g in view['shared_source_groups']] == [{ids['C.pdf'], ids['C/full.md']}],
                      review=any(set(g) == {ids['A.pdf'], ids['review.md']} for g in view['matching_reports']),
                      linked=bool(new), outcome=any(all(revision_signals(note).values()) for note in new),
                      **revision_signals(body))
        print('assay revision signals', [revision_signals(note) for note in new])
    for label, name in labels.items():
        lines = re.findall(label + r'\s*[:：]([^\n]*)', body)
        checks[label] = len(lines) == 1 and bridge.REFERENCE.findall(lines[0]) == [ids[name]]
    if not checks['condition']:
        actual = req.get('condition', '')
        print('condition diagnostics', dict(length=len(actual), punctuation_only=actual.rstrip('。？?.') == HYPOTHESIS,
                                            whitespace_only=actual.split() == HYPOTHESIS.split(), contains_key=HYPOTHESIS in actual))
    print('assay checks', checks)
    if not all(checks.values()):
        raise AcceptanceError('failed assay checks: ' + ', '.join(k for k, ok in checks.items() if not ok))


PAGE_QUESTION = ('不联网，不提交。只用 research_recall，每次单独调用，等回执再做下一步。'
                 '找出全部原始研究中血清 serum 的 LOD 达到或超过 10 fM 的记录，排除 buffer。'
                 '先无参取索引。固定 version=1，从 comparison_offset=0 按 next_comparison_offset 逐页读到 null。'
                 '接着用 version=1 和 evidence_id 单独取命中记录原文。最后为核对版本重新无参取索引，'
                 '按 version=1、part=1 起依次读完全部分段，每段 part_size=10000。'
                 '终答只列命中记录，每行严格按格式：“整行原文”[E编号]。从左双引号开始，到编号的右方括号结束，'
                 '逐字照抄 evidence.quote（含原文末尾标点），右引号和编号紧贴，不加标题、列表符号、解释或额外标点。')


def seed_pages(lab, db, question):
    """Use the normal file reader and commit path. Do not flag the answer in the index."""
    if db.execute('SELECT count(*) FROM versions').fetchone()[0] or db.execute('SELECT count(*) FROM sources').fetchone()[0]:
        raise AcceptanceError('expected empty comparison fixture')
    rows = []
    with patch.object(bridge, 'PAPERS', lab / 'papers'):
        for i in range(1, 61):
            matrix = 'serum' if i % 2 else 'buffer'
            value = '17.4' if i == 47 else '23.1' if i in (12, 54) else f'{1+i%8}.{i%10}'
            line = f'The dSERS assay for RNA-X in {matrix} at 5 nM achieved an LOD of {value} fM (S/N = 3).'
            name = f'paper{i:02}.md'
            with (bridge.PAPERS / name).open('x', encoding='utf8') as f:
                f.write(line)
            src = bridge.paper(db, dict(file=name))
            measurement = {k: v for k, v in assay_key('A.pdf').items() if k not in ('replicate_type', 'n')}
            measurement.update(value=value, matrix=matrix)
            rows.append(dict(id=f'E{i}', observation_id=src['observation_id'], locator=src['locator'], url='',
                             claim='检测限待比较', quote=line, measurement=measurement, kind='observed', study_role='primary_study'))
    req = dict(id='R1', condition='血清检测限筛查', status='unresolved', evidence=[])
    bridge.process(db, 'commit', dict(base_version=0, patch=dict(requirements=dict(add=[req]), evidence=dict(add=rows))), question)
    db.commit()
    state = json.loads(db.execute('SELECT state FROM versions WHERE version=1').fetchone()[0])
    view = bridge.comparison_view(db, state)
    if (state['evidence'] != rows or len(view['matrix']) != 40 or view['matrix_total'] != 60 or not view['matrix_truncated']
            or view['needs_recheck'] or view['opposing_records']):
        raise AcceptanceError('unexpected comparison seed or truncation')
    return state


def check_pages(state, trace, audit, answer):
    rows = state['evidence']
    target = rows[46]
    if (audit.get('tool_batches') != [1]*len(trace) or audit.get('platform_truncated') != 0
            or any(p['tool'] != 'research_recall' or p['state']['status'] != 'completed' for p in trace)):
        raise AcceptanceError('expected separate read-only page calls')
    stream = iter(trace)

    def take(**args):
        item = next(stream, None)
        if not item or item['state']['input'] != args:
            raise AcceptanceError('missing, skipped or reordered comparison receipt')
        data = json.loads(item['state']['output'])
        if args and (data.get('snapshot_version') != 1 or data.get('current_version') != 1 or 'base_version' in data):
            raise AcceptanceError('incorrect comparison version')
        return data

    head = take()
    if head.get('comparison_start') != dict(version=1, comparison_offset=0):
        raise AcceptanceError('missing comparison index')
    for start in range(0, 60, 10):
        page = take(version=1, comparison_offset=start)
        expected = rows[start:start+10]
        actual = page.get('comparison_rows', [])
        if (page.get('comparison_offset') != start or page['next_comparison_offset'] != (start+10 if start < 50 else None)
                or page.get('matrix_total') != 60 or page.get('evidence_total') != 60 or len(actual) != len(expected)):
            raise AcceptanceError('incomplete comparison page')
        for e, row in zip(expected, actual):
            required = dict(evidence_id=e['id'], observation_id=e['observation_id'], locator=e['locator'],
                            study_role='primary_study', binding='reported', **e['measurement'])
            if not required.items() <= row.items():
                raise AcceptanceError('incorrect comparison row')
    if take(version=1, evidence_id=target['id']).get('evidence') != target:
        raise AcceptanceError('wrong late evidence')
    raw = json.dumps(state, ensure_ascii=False, separators=(',', ':'))
    digest = hashlib.sha256(raw.encode()).hexdigest()
    last = take()
    parts = (len(raw) + 9999)//10000
    for index in (head, last):
        if (index.get('base_version') != 1 or not index.get('partial') or index.get('state_sha256') != digest
                or index.get('parts') != parts or index.get('state_chars') != len(raw)):
            raise AcceptanceError('incorrect comparison snapshot index')
    for i in range(1, parts+1):
        part = take(version=1, part=i, part_size=10000)
        if (part.get('part') != i or part.get('part_size') != 10000 or part.get('parts') != parts
                or part.get('state_json') != raw[(i-1)*10000:i*10000]):
            raise AcceptanceError('comparison snapshot reassembly failed')
    forms = {f'{left}{target["quote"]}{right}[{target["id"]}]' for left, right in [('“', '”'), ('"', '"')]}
    if (next(stream, None) or audit.get('direct_ids') != [target['id']] or audit.get('cited_ids') != [target['id']]
            or audit.get('version') != 1 or audit.get('quotes') != 1 or audit.get('status') != 'matched'
            or answer.strip() not in forms):
        print('late answer diagnostics', dict(full_line=target['quote'] in answer, lines=len(answer.splitlines()),
                                              exact_citation=any(form in answer for form in forms), exact_answer=answer.strip() in forms))
        raise AcceptanceError('answer did not quote only the late serum result')
    print('comparison receipts', dict(pages=6, verified_rows=60, exact_late_quote=True, parts=parts, chars=len(raw)))
