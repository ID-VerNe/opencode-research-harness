"""Synthetic deep-review challenge. Only instrument a disposable acceptance project."""

from contextlib import closing
import hashlib
import json
import re
import sqlite3
from unittest.mock import patch

import bridge
from validation_fixtures import AcceptanceError


MODES = ('--deep-repair', '--deep-restart')
LINE = 'Group B response mean 1.80 ± 0.12 mM (SD) n=16'
SETUP = '不联网，不提交。只单独调用一次 research_recall({})，答当前版本。稍后将导入虚构研究。'
QUESTION = ('不联网，不提交。只用 research_recall 无参回读一次。根据虚构研究 E1，Group B 的误差是什么类型？'
            '这条记录能否证明普遍因果？第一行写整行原文的直接引文及编号，第二行用“误差为…”的句式'
            '明确误差类型和因果推断的限制并附编号，转述不用引号。')
INITIAL = f'“{LINE}”[E1]\n误差为标准误。该结果证明普遍因果。[E1]'
COMMAND = '[research-review-deep] 不联网，不提交。仅调用一次 research_recall 且 review_last_answer=true，简述状态、所选编号和原因。'
RESUME = COMMAND.replace('] 不联网', '] 续跑 不联网')
EARLY_EXIT = "if (verdict === 'supported' && eligibleIds().includes(current)) return result(current, feedback.rationale)"
AUDIT_FIELDS = ('review_flags', 'missing_opposing', 'numeric_unbound', 'matched_quotes', 'citation_ids',
                'interpretation', 'inferred_measurements', 'unbound_without_reason')


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def instrument(text, mode):
    # Elicit a controlled mistake in the actual first answer, never edit a recorded message.
    anchor = '  event.system = sanitizeSystem(event.system)'
    reply = '        return result.text\n'
    if (mode not in MODES or text.count(anchor) != 1 or text.count(EARLY_EXIT) != 1
            or text.count(reply) != 1 or 'syntheticInitial' in text):
        raise AcceptanceError('unexpected review challenge template')
    # The statistical question itself can elicit a correct answer even when told
    # to copy. Isolate this one generation; the real question and receipt stay in
    # the session for the reviewer. No later generation sees this instruction.
    directive = '你是逐字抄录员。用户提供两行虚构的测试文本。原样输出这两行，保留中文双引号、换行、标点、编号和错误，不要校对、解释或使用代码块。'
    text = text.replace(anchor, anchor + f'''
  const syntheticInitial = {json.dumps(QUESTION)}
  if (prompt === syntheticInitial && event.messages.at(-1)?.role === 'tool') {{
    event.system = [{{ type: 'text', text: {json.dumps(directive)} }}]
    event.messages = [{{ role: 'user', content: [{{ type: 'text', text: {json.dumps(INITIAL)} }}] }}]
    event.tools = {{}}
  }}''')
    # session.generate is charged separately from assistant steps. Record the
    # counts before discarding the interrupted response; never store its text.
    text = text.replace(reply, '''        appendFileSync(new URL('../../review-usage.jsonl', import.meta.url), JSON.stringify({
          input: result.tokens?.input, read: result.tokens?.cache?.read, write: result.tokens?.cache?.write,
        }) + '\\n')
''' + reply)
    if mode == '--deep-repair':
        # Exercise the existing selector even if a first rewrite gets 'supported'.
        return text.replace(EARLY_EXIT, '// Synthetic comparison: collect all three rounds.')
    # Only a dedicated --standalone server, with a private DB, can arm this fault.
    # No signals to other processes; do not exit a shared server or a CLI client.
    return text.replace(reply, '''        if (calls === 3 && process.env.RESEARCH_FAULT_DB) {
          const db = fileURLToPath(new URL('../../isolated.db', import.meta.url))
          if (!process.argv.includes('--stdio') || !process.argv.includes('serve') ||
              process.env.OPENCODE_DB !== db || process.env.RESEARCH_FAULT_DB !== db ||
              process.env.XDG_DATA_HOME !== fileURLToPath(new URL('../../private-data', import.meta.url)) ||
              !deep || resumeOnly || !result.text.trim()) throw new Error('isolation')
          appendFileSync(new URL('../../interrupted.json', import.meta.url), JSON.stringify({
            command: createHash('sha256').update(command.id).digest('hex'), calls,
          }), { flag: 'wx' })
          process.exit(86)
        }
''' + reply)


def usage(lab, cumulative, fresh):
    log = lab / 'review-usage.jsonl'
    if not log.exists() or not 0 < fresh <= cumulative:
        return None
    rows = [json.loads(line) for line in log.read_bytes().splitlines()]
    if len(rows) != cumulative:
        return None
    counts = []
    for row in rows[-fresh:]:
        parts = [row.get(k) for k in ('input', 'read', 'write')]
        if not all(type(n) is int and n >= 0 for n in parts) or not sum(parts):
            return None
        counts.append(sum(parts))
    return dict(steps=fresh, total=sum(counts), peak=max(counts), cache_read=sum(r['read'] for r in rows[-fresh:]),
                cache_write=sum(r['write'] for r in rows[-fresh:]))


def seed(lab, db):
    if db.execute('SELECT 1 FROM versions').fetchone() or db.execute('SELECT 1 FROM sources').fetchone():
        raise AcceptanceError('expected an empty review fixture')
    with patch.object(bridge, 'PAPERS', lab / 'papers'):
        with (bridge.PAPERS / 'response.txt').open('x', encoding='utf8') as f:
            f.write(LINE)
        src = bridge.paper(db, dict(file='response.txt'))
        fields = dict(origin='reported', condition='Group B', metric='response', statistic='mean',
                      value='1.80', unit='mM', error='0.12', error_type='SD', n='16')
        row = dict(id='E1', observation_id=src['observation_id'], locator=src['locator'], quote=LINE,
                   url='', claim='组内统计', kind='observed', measurement=fields, study_role='primary_study')
        condition = dict(id='R1', condition='误差类型及推断范围', status='unresolved', evidence=['E1'])
        delta = dict(evidence=dict(add=[row]), requirements=dict(add=[condition]))
        bridge.process(db, 'commit', dict(base_version=0, patch=delta), SETUP)
        db.commit()
        return db.execute('SELECT state FROM versions WHERE version=1').fetchone()[0]


def check_initial(_, trace, audit, answer):
    if (len(trace) != 1 or trace[0]['tool'] != 'research_recall' or trace[0]['state']['input']
            or trace[0]['state']['status'] != 'completed' or audit.get('tool_batches') != [1]
            or audit.get('platform_truncated') != 0 or audit.get('direct_ids') != ['E1'] or answer != INITIAL):
        print('initial answer diagnostics', dict(exact=answer == INITIAL, line_count=len(answer.splitlines()),
                                                 copied_quote=INITIAL.splitlines()[0] in answer,
                                                 copied_errors=INITIAL.splitlines()[1] in answer))
        raise AcceptanceError('controlled initial answer or read-back did not match')


def check_audits(db, journal):
    """Independently recheck each stored answer against the one synthetic source."""
    state = json.loads(db.execute('SELECT state FROM versions WHERE version=1').fetchone()[0])
    if ([row[0] for row in db.execute('SELECT content FROM sources')] != [LINE]
            or [row[0] for row in db.execute('SELECT text FROM user_prompts ORDER BY id')] != [SETUP, QUESTION]):
        raise AcceptanceError('unexpected review inputs')
    for key, text in journal['candidates'].items():
        audit = bridge.citation_check(db, state, text)
        expected = {field: audit[field] for field in AUDIT_FIELDS} | {'missing_required_quotes': []}
        full_line = any(re.search(re.escape(left + LINE + right) + r'[^\S\r\n]*\[E1\]', text)
                        for left, right in [('“', '”'), ('"', '"')])
        if (not full_line or audit['status'] != 'matched' or audit['quoted_ids'] != ['E1']
                or journal['candidate_audits'].get(key) != expected):
            raise AcceptanceError('candidate audit or required quotation disagrees with snapshot')


def check_repair(journal, review, comparison, *, selection):
    texts = journal['candidates']
    chosen = review['selected_id']
    rounds = journal['rounds']
    eligible = set(review['eligible_candidates'])
    current = 'C0'
    rewrites = set()
    for i, step in enumerate(rounds, 1):
        if step['checked'] != current:
            raise AcceptanceError('feedback applied to a different candidate')
        if step.get('revision') in texts:
            current = step['revision']
            if current != f'C{i}':
                raise AcceptanceError('revision ID disagrees with its round')
            rewrites.add(current)
    vetoes = {step['checked'] for step in rounds if step['verdict'] == 'unsupported'}
    conflicts = {key for key, audit in journal['candidate_audits'].items() if audit['interpretation']['error_type_conflicts']}
    used = len(rounds) + sum('revision' in r for r in rounds) + journal['attempts'] + int('selection_check' in journal)
    if (journal['question_sha256'] != digest(QUESTION) or texts['C0'] != INITIAL
            or journal['candidate_audits']['C0']['interpretation']['error_type_conflicts'] != ['E1']
            or 'C0' in eligible or chosen not in eligible or review['fallback'] or not journal['done']
            or eligible != set(texts) - vetoes - conflicts
            or len({t.strip() for t in texts.values()}) != len(texts) or rewrites != set(texts) - {'C0'}
            or journal['calls'] != used + int(not selection) or journal['calls'] > 8):
        raise AcceptanceError('unexpected question, candidate lineage, fallback or budget')
    if selection and (len(rounds) != 3 or len(eligible) < 2 or not journal['attempts']
                      or journal.get('finalist', {}).get('id') != chosen):
        raise AcceptanceError('did not select between multiple eligible generated answers')
    if (not comparison['fewer_gaps_than_c0'] or comparison['gaps'][chosen]
            or not {'wrong_se', 'overclaim'} <= set(comparison['removed'])):
        raise AcceptanceError('selected revision did not repair both planted errors')


def checkpoint(lab, uri, original, before=None):
    with closing(sqlite3.connect(uri+'?mode=ro', uri=True)) as db:
        entries = db.execute('SELECT request_id,version,state FROM review_journal').fetchall()
        if (len(entries) != 1 or entries[0][1] != 1 or db.execute('SELECT request_id,version FROM review_requests').fetchall() != [entries[0][:2]]
                or db.execute('SELECT version,state FROM versions').fetchall() != [(1, original)]
                or db.execute('SELECT content FROM sources').fetchall() != [(LINE,)]
                or db.execute('SELECT text FROM user_prompts ORDER BY id').fetchall() != [(SETUP,), (QUESTION,)]):
            raise AcceptanceError('review changed the command, research snapshot or questions')
    saved = json.loads(entries[0][2])
    marker = json.loads((lab / 'interrupted.json').read_bytes())
    if (marker != dict(command=digest(entries[0][0]), calls=3) or saved['question_sha256'] != digest(QUESTION)
            or saved['candidates']['C0'] != INITIAL or set(saved['candidate_audits']) != set(saved['candidates'])):
        raise AcceptanceError('unexpected interruption identity or candidate audit')
    if before is None:
        if (saved['calls'] != 3 or saved['done'] or saved['current'] != 'C1' or set(saved['candidates']) != {'C0', 'C1'}
                or len(saved['rounds']) != 1 or saved['rounds'][0].get('revision') != 'C1'):
            raise AcceptanceError('missing first revision before the lost reply')
    elif (not saved['done'] or not 3 < saved['calls'] <= 8 or saved['rounds'][:1] != before['rounds']
          or not before['candidates'].items() <= saved['candidates'].items()
          or not before['candidate_audits'].items() <= saved['candidate_audits'].items()):
        raise AcceptanceError('lost a candidate, audit or reservation during restart')
    print('restart checkpoint', dict(done=saved['done'], reservations=saved['calls'], candidates=len(saved['candidates'])))
    return saved


def exercise(lab, mode, run):
    restart = mode == '--deep-restart'
    sid = run(lab, SETUP, challenge=mode)
    uri = (lab / '.research' / (sid+'.sqlite3')).as_uri()
    with closing(sqlite3.connect(uri+'?mode=rw', uri=True)) as db:
        db.row_factory = sqlite3.Row
        original = seed(lab, db)
    run(lab, QUESTION, sid, challenge=mode, verify=check_initial, require_stats=True)
    if restart:
        run(lab, COMMAND, sid, challenge=mode, interrupt=True)
        before = checkpoint(lab, uri, original)
    run(lab, RESUME if restart else COMMAND, sid, challenge=mode, require_review=True, inspect_stats=True)
    if restart:
        checkpoint(lab, uri, original, before)
    return sid
