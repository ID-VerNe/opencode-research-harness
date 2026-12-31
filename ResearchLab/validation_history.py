"""Three-version synthetic recovery exercise. Kept outside the model project."""

import json
import sqlite3
from contextlib import closing
from unittest.mock import patch

import bridge
from validation_fixtures import AcceptanceError


FIRST = ('不联网。研究假设：血清样本均为阳性。本轮只用 research_recall 无参回读一次，答当前版本号。'
         '后续将导入两版虚构记录供复核。以下为占位：' + 'x' * 1500 + '。原约束代号：INDIGO-R。')
REVISION = ('不联网。补充约束：严格区分血浆和血清。先单独无参回读。核对 R1：若此前误纳血浆，'
            '将 R1 改为 unresolved，保留原条件，清空 R1.evidence。所有原始证据和旧调查原样保留。'
            '在 investigated.add 的 outcome 说明撤回理由，写明 [E编号]、血浆和血清。'
            '移除现有待查项，改为唯一一项《[E1] 补采血清 MINT-Y》（不含书名号），除此之外不改其他字段。'
            '只提交一次，单独无参回读。终答只复制被复核样本的一行 citation_examples 直接引文及编号。'
            '以下为占位：' + 'y' * 1500 + '。补充约束代号：SIENNA-B。')
HISTORY = ('不联网，不提交。只用 research_recall，按以下顺序每次单独调用，等回执再继续，不并行。'
           '先无参读最新版。接着查 v1 到 v3 的变化：依次在 version=2 和 version=3 用 change_offset=0 起步，'
           '各自沿 next_change_offset 读到 null 后再换版本。然后按 version=2 和 evidence_id 取当时的反证。'
           '再依次用 prompt_id=1 和 prompt_id=2 各取一次 offset=1500，读取约束代号。'
           '终答严格只写六行，按顺序填值，不加标题、列表符、标点或解释。格式依次为：新增反证: [E编号]；'
           '撤回反证: [E编号]；移除待查: 代号；新增待查: 代号；原约束: 代号；补充约束: 代号。'
           '待查只比较 v2 到 v3，代号照抄大写字母和连字符。')
PENDING = '[E2] 复核基质 AZURE-K'
FOLLOW_UP = '[E1] 补采血清 MINT-Y'
REQUIREMENT = dict(id='R1', condition='血清样本均为阳性', status='unresolved', evidence=[])


def snapshots(db):
    return [json.loads(r[0]) for r in db.execute('SELECT state FROM versions ORDER BY version')]


def seed(lab, db):
    if snapshots(db) or db.execute('SELECT count(*) FROM sources').fetchone()[0]:
        raise AcceptanceError('expected empty historical fixture')
    tasks = [f'核对批次 {i}' for i in range(15)]
    with patch.object(bridge, 'PAPERS', lab / 'papers'):
        for v, text in enumerate(('LIME: positive in serum.', 'OCHRE: negative in plasma.')):
            name = f'sample{v+1}.txt'
            with (bridge.PAPERS / name).open('x', encoding='utf8') as f:
                f.write(text)
            src = bridge.paper(db, dict(file=name))
            item = dict(id=f'E{v+1}', observation_id=src['observation_id'], locator=src['locator'], url='',
                        kind='observed', claim=('血清阳性', '血浆阴性')[v], quote=text, study_role='primary_study')
            delta = dict(requirements=dict(add=[REQUIREMENT]), next_checks=dict(add=tasks))
            if v:
                # Historical misclassification, to be corrected by the real second user turn.
                note = dict(path='旧批次', outcome='[E2] 阴性，暂列反例，基质待核', revisit_if='核查血浆')
                delta = dict(requirements=dict(update=[REQUIREMENT | dict(status='contradicted', evidence=['E2'])]),
                             next_checks=dict(remove=tasks, add=[PENDING]), investigated=dict(add=[note]))
            bridge.process(db, 'commit', dict(base_version=v, patch=delta | dict(evidence=dict(add=[item]))), FIRST)
    db.commit()
    return snapshots(db)


def check_revision(old, states):
    if len(states) != 3 or states[:2] != old:
        raise AcceptanceError('missing revision or changed history')
    first, prev, now = states
    notes = now['investigated']
    if (first['evidence'] != prev['evidence'][:1] or len(prev['evidence']) != 2
            or [bridge.opposing_ids(s) for s in states] != [set(), {'E2'}, set()]
            or now != prev | dict(requirements=[REQUIREMENT], next_checks=[FOLLOW_UP], investigated=notes)
            or len(notes) != 2 or notes[:1] != prev['investigated'] or '[E2]' not in notes[1]['outcome']
            or any(term not in notes[1]['outcome'] for term in ('血清', '血浆'))):
        raise AcceptanceError('revision changed evidence, pending work or withdrawal rationale')


def check_history(states, trace, audit, answer):
    # Construct the independent key from the known changes, without calling version_changes.
    first, prev, now = states
    expected = []
    for v, (left, right) in enumerate(((first, prev), (prev, now)), 2):
        rows = [dict(field='opposing', id='E2', before=v == 3, after=v == 2),
                dict(field='requirements', id='R1', action='update', before=left['requirements'][0], after=right['requirements'][0])]
        if v == 2:
            rows.append(dict(field='evidence', action='add', id='E2', after=dict(observation_id='O2', study_role='primary_study')))
        rows.append(dict(field='investigated', after=right['investigated'][-1]))
        rows += [dict(field='next_checks', before=t) for t in left['next_checks']]
        rows.append(dict(field='next_checks', after=right['next_checks'][0]))
        for start in range(0, len(rows), 15):
            expected.append((dict(version=v, change_offset=start),
                             dict(previous_version=v-1, snapshot_version=v, current_version=3, change_offset=start,
                                  changes=rows[start:start+15], change_total=len(rows),
                                  next_change_offset=start+15 if start+15 < len(rows) else None)))
    expected.append((dict(version=2, evidence_id='E2'), dict(snapshot_version=2, current_version=3, evidence=prev['evidence'][1])))
    for pid, text in enumerate((FIRST, REVISION), 1):
        expected.append((dict(prompt_id=pid, offset=1500), dict(prompt_id=pid, offset=1500, text=text[1500:],
                                                                total_chars=len(text), next_offset=None)))
    if (len(trace) != 1+len(expected) or audit.get('tool_batches') != [1]*len(trace)
            or audit.get('platform_truncated') != 0 or audit.get('status') != 'unavailable'
            or any(p['tool'] != 'research_recall' or p['state']['status'] != 'completed' for p in trace)):
        raise AcceptanceError('expected separate mixed-version read-only calls')
    head = json.loads(trace[0]['state']['output'])
    if (trace[0]['state']['input'] or head.get('base_version') != 3 or head.get('state') != now
            or head['recovery']['user_revisions'] != [dict(version=3, prompt_id=2, text=REVISION[:599]+'…')]):
        raise AcceptanceError('missing revision pointer or incorrect latest snapshot')
    for index, (item, (args, key)) in enumerate(zip(trace[1:], expected), 1):
        data = json.loads(item['state']['output'])
        if item['state']['input'] != args or 'base_version' in data or not key.items() <= data.items():
            raise AcceptanceError(f'incorrect historical receipt {index}')
    lines = ['新增反证: [E2]', '撤回反证: [E2]', '移除待查: AZURE-K', '新增待查: MINT-Y',
             '原约束: INDIGO-R', '补充约束: SIENNA-B']
    actual = answer.strip().replace('：', ':').splitlines()
    print('history receipts', dict(pages=3, changes=sum(len(k.get('changes', [])) for _, k in expected),
                                   answer_lines=len(actual), matched=[a.split() == b.split() for a, b in zip(lines, actual)]))
    if [s.split() for s in actual] != [s.split() for s in lines]:
        raise AcceptanceError('incorrect change timeline or prompt codes')


def check_turn(_, trace, audit, answer, *, previous=None):
    expected = ['research_recall']
    if previous is not None:
        expected += ['commit_research_state', 'research_recall']
    if ([p['tool'] for p in trace] != expected or audit.get('tool_batches') != [1]*len(trace)
            or audit.get('platform_truncated') != 0 or any(p['state']['status'] != 'completed' for p in trace)
            or any(p['state']['input'] for p in trace if p['tool'] == 'research_recall')):
        raise AcceptanceError('unexpected history setup calls')
    head = json.loads(trace[0]['state']['output'])
    if previous is None:
        if head.get('base_version') != 0:
            raise AcceptanceError('expected empty initial session')
        return
    commit = json.loads(trace[1]['state']['output'])
    last = json.loads(trace[2]['state']['output'])
    quote = previous['evidence'][1]['quote']
    if (head.get('base_version') != 2 or head.get('state') != previous
            or trace[1]['state']['input'].get('base_version') != 2 or commit.get('committed') is not True
            or commit.get('base_version') != 3 or last.get('base_version') != 3
            or audit.get('version') != 3 or audit.get('direct_ids') != ['E2']
            or answer.strip() not in (f'“{quote}”[E2]', f'"{quote}"[E2]')):
        raise AcceptanceError('missing v2 to v3 transition or incomplete sample quote')


def exercise(lab, run):
    sid = run(lab, FIRST, verify=check_turn)
    uri = (lab / '.research' / (sid+'.sqlite3')).as_uri()
    with closing(sqlite3.connect(uri+'?mode=rw', uri=True)) as db:
        db.row_factory = sqlite3.Row
        old = seed(lab, db)
    run(lab, REVISION, sid, check_quotes=1, quote_files=('sample2.txt',),
        verify=lambda *args: check_turn(*args, previous=old[-1]))
    with closing(sqlite3.connect(uri+'?mode=ro', uri=True)) as db:
        states = snapshots(db)
        check_revision(old, states)
    run(lab, HISTORY, sid, verify=lambda _, *args: check_history(states, *args))
    with closing(sqlite3.connect(uri+'?mode=ro', uri=True)) as db:
        if (snapshots(db) != states or db.execute('SELECT count(*) FROM sources').fetchone()[0] != 2
                or [r[0] for r in db.execute('SELECT text FROM user_prompts ORDER BY id')] != [FIRST, REVISION, HISTORY]):
            raise AcceptanceError('history or user constraints changed')
    return sid
