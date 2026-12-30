"""Explicit opt-in Windows local Qwen acceptance run. Never print prompts or source text."""

from collections import Counter
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

import bridge


ROOT = Path(__file__).resolve().parent
MODEL = 'magpie/group/local-origin-qwen4-35b-a3b#xhigh'


class AcceptanceError(RuntimeError):
    """Only fixed, non-sensitive diagnostics can be printed."""


GUARD = '''
    const same = m => m?.providerID === 'magpie' && m.id === 'group/local-origin-qwen4-35b-a3b' && m.variant === 'xhigh'
    await ctx.session.hook('title', e => { e.result = 'Local acceptance' })
    await ctx.session.hook('model.request', e => {
      const {providerID, id, variant} = e.model
      appendFileSync(new URL('../../route.jsonl', import.meta.url), JSON.stringify({providerID,id,variant,kind:e.kind})+'\\n')
      if (!same(e.model)) throw Error('Unexpected route')
    })
    await ctx.session.hook('http.request', e => {
      if (!same(e.model)) e.response = new Response('Unexpected route', {status:403})
    })
    await ctx.session.hook('context', e => {
      for (const name of Object.keys(e.tools)) if (!tools.includes(name)) delete e.tools[name]
      if (!same(e.model)) throw Error('Unexpected route')
    })
    await ctx.session.hook('experimental.idle', async ({sessionID}) => {
      const t0 = performance.now()
      const messages = await ctx.session.context({sessionID})
      const contextMs = Math.round((performance.now() - t0) * 100) / 100
      const answer = finalAnswer(messages)
      const report = await checkAnswer(sessionID, answer)
      const assistants = messages.filter(m => m.type === 'assistant')
      const result = { assistants: assistants.length, matching: assistants.filter(m => same(m.model) && m.agent === 'research').length,
        context_ms: contextMs, context_messages: messages.length,
        status: report.status, version: report.checked_version, quotes: report.matched_quotes, issues: report.issues?.length,
        flags: report.review_flags?.length, cited: report.citation_ids?.length, unbound:report.numeric_unbound?.length,
        unbound_no_reason: report.unbound_without_reason?.length,
        inferred: report.inferred_measurements?.length,
        unlinked_quotes: report.unlinked_quotes, wrong_page: report.issues?.some(s => s.includes('物理页')),
        unmatched_quote: report.issues?.some(s => s.includes('连续匹配')),
        has_limit: /局限|不足|不可|不能|无法|不宜/.test(answer?.text), has_gap: /空白|缺少|缺乏|待查|尚缺/.test(answer?.text),
        has_repeat: /同源|重复|独立|同一/.test(answer?.text) }
      appendFileSync(new URL('../../audit.jsonl', import.meta.url), JSON.stringify(result)+'\\n')
    })
'''


def prepare(base, real):
    import _winapi
    _winapi.CreateJunction(str(ROOT.parent / 'Ichnia'), str(base / 'Ichnia'))
    lab = base / 'ResearchLab'
    papers = lab / 'papers'
    papers.mkdir(parents=True)
    for name in ('requirements.txt', 'bridge.py', 'measurements.py', 'know_layer.py', 'prep_papers.py', 'opencode.jsonc'):
        shutil.copyfile(ROOT / name, lab / name)
    for name in ('agents', 'commands'):
        shutil.copytree(ROOT / '.opencode' / name, lab / '.opencode' / name)
    plugin = Path('.opencode/plugins/ichnia.js')
    (lab / plugin).parent.mkdir()
    text = (ROOT / plugin).read_text(encoding='utf8')
    if text.count('async setup(ctx) {') != 1:
        raise AcceptanceError('Cannot install the local model guard')
    (lab / plugin).write_text("import { appendFileSync } from 'node:fs'\n" + text.replace(
        'async setup(ctx) {', 'async setup(ctx) {' + GUARD), encoding='utf8')
    if real:
        files = sorted((ROOT / 'papers/2026下半年dSERS文章/pdf').glob('*.pdf'))
        for alias, index in [('A', 0), ('B', 2)]:
            pdf = files[index]
            md = sorted(pdf.with_suffix('').glob('*.md'))[0]
            (papers / alias).mkdir()
            for path, relative in [(pdf, alias+'.pdf'), (md, alias+'/full.md')]:
                if bridge.paper_path(path.relative_to(ROOT / 'papers').as_posix()) != path:
                    raise ValueError('Invalid path')
                os.link(path, papers / relative)
    return lab


def run(lab, prompt, session=None, *, require_review=False, require_stats=False):
    opencode_bin = os.environ.get('OPENCODE_BIN') or shutil.which('opencode')
    command = [opencode_bin, '--standalone', 'run', '--model', MODEL, '--agent', 'research',
               '--archived', '--format', 'json', '--title', 'Local-acceptance']
    if session:
        command.extend(['--session', session])
    route = lab / 'route.jsonl'
    previous = route.read_bytes() if route.exists() else b''
    audit = lab / 'audit.jsonl'
    audit.unlink(missing_ok=True)
    start = time.monotonic()
    result = subprocess.run([*command, prompt], cwd=lab, capture_output=True)
    events = [json.loads(s) for s in result.stdout.decode('utf8', 'replace').splitlines() if s.startswith('{')]
    log = route.read_bytes() if route.is_file() else b''
    if not log.startswith(previous):
        raise AcceptanceError('Unexpected route history')
    fresh = [json.loads(line) for line in log[len(previous):].splitlines()]
    calls = [json.loads(line) for line in previous.splitlines()] + fresh
    names = {f"{c['providerID']}/{c['id']}#{c['variant']}" for c in calls}
    print(dict(elapsed=round(time.monotonic()-start, 1), code=result.returncode,
               events=dict(Counter(e.get('type') for e in events)), routes=sorted(names),
               cumulative_requests=dict(Counter(c['kind'] for c in calls))), flush=True)
    reports = []
    if audit.is_file():
        reports = [json.loads(line) for line in audit.read_bytes().splitlines()]
        if reports:
            print('last idle', reports[-1], flush=True)
        audit.unlink()
    allowed = {'research_paper', 'research_know', 'research_prep', 'commit_research_state', 'research_recall'}
    trace = [e['part'] for e in events if e['type'] == 'tool_use']
    print('tools', [p['tool'] if p['tool'] in allowed else 'other' for p in trace],
          'tool_errors', sum(p['state']['status'] != 'completed' for p in trace), flush=True)
    reviews = []
    for item in trace:
        try:
            data = json.loads(item['state'].get('output', ''))
        except ValueError:
            continue
        if item['tool'] == 'commit_research_state' and data.get('committed') is False:
            error = data.get('error', '')
            tags = ['measurement', 'table_header', 'dimensionless', 'comparator', 'range', 'replicate_type',
                    'unbound_reason', 'study_role', 'locator', 'quote', '引文', '统计', '单行', '数值',
                    '单位', '误差', '样本量', '科学计数法', '版本', 'Stale', 'No-op', '回读', '单独调用',
                    'condition', 'metric', 'draft_answer', '反证', 'ready', '撤回', '跨栏', '未知字段', '缺字段',
                    'validation error', 'Field required', 'Extra inputs', 'unknown evidence', 'unknown observation',
                    'Quote is not present', 'Duplicate', 'unknown']
            print('rejection categories', [word for word in tags if word in error] or ['other'])
        if review := data.get('last_answer_review'):
            reviews.append(review)
            round_summary = [{k: r.get(k) for k in ('checked', 'verdict', 'revision', 'reject_reason') if r.get(k)}
                             for r in review.get('rounds', [])]
            print('deep review', {key: review.get(key) for key in ('status', 'checked_version', 'calls', 'verdict',
                                      'last_checked_id', 'unchecked_candidates', 'candidates', 'selection_attempts',
                                      'resumed_from_round', 'selected_id', 'fallback', 'verification_passed')},
                  'rounds', round_summary)
    if any(p['tool'] not in allowed for p in trace):
        raise AcceptanceError('unexpected tool')
    if (names != {MODEL} or not any(c['kind'] == 'primary' for c in fresh)
            or result.returncode or any(e['type'] == 'error' for e in events)):
        errors = result.stderr.decode('utf8', 'replace').lower()
        print('diagnostics', [s for s in ('not found', 'unavailable', 'timeout', 'refused', 'invalid model',
                                           'unexpected route', 'permission denied') if s in errors])
        raise AcceptanceError('request or model record failed')
    if not reports or any(r['assistants'] <= 0 or r['assistants'] != r['matching'] for r in reports):
        raise AcceptanceError('missing or unexpected assistant model')
    ids = {e.get('sessionID') for e in events if e.get('sessionID')}
    if len(ids) != 1 or (session and session not in ids):
        raise AcceptanceError('ambiguous session')
    if require_stats:
        last = reports[-1]
        if (last.get('status') != 'matched' or last.get('version') != 1 or last.get('quotes') != 1
                or last.get('unbound') != 0 or last.get('issues') != 0):
            raise AcceptanceError('synthetic answer failed citation checks')
    if require_review:
        count = sum(c['kind'] == 'generate' for c in fresh)
        if (len(reviews) != 1 or reviews[0].get('status') != 'reviewed' or reviews[0].get('checked_version') != 1
                or not 1 <= count <= 8 or reviews[0].get('calls') != count
                or reviews[0].get('selected_id') not in ('C0', 'C1', 'C2', 'C3')
                or reviews[0].get('verification_passed') is not False):
            raise AcceptanceError('deep review did not complete')
    return ids.pop()


def report(lab, session, *, require_stats=False):
    path = lab / '.research' / (session+'.sqlite3')
    if not path.is_file():
        raise AcceptanceError('No research database')
    with sqlite3.connect(path) as db:
        db.row_factory = sqlite3.Row
        versions = [json.loads(r[0]) for r in db.execute('SELECT state FROM versions ORDER BY version')]
        print('versions', len(versions), 'sources', dict(db.execute('SELECT kind,count(*) FROM sources GROUP BY kind').fetchall()))
        for v, state in enumerate(versions, 1):
            old = versions[v-2]['evidence'] if v > 1 else []
            rows = state['evidence']
            exact = sum(1 for e in rows if (s := bridge.observation(db, e['observation_id'])) and
                        s['locator'] == e['locator'] and s['url'] == e['url'] and bridge.contains_quote(s['content'], e['quote']))
            print(dict(v=v, evidence=len(rows), exact=exact, old_retained=sum(e in rows for e in old),
                       origins=len({bridge.measurements.document(e) for e in rows}),
                       numeric_quotes=sum(bool(bridge.NUMBER.search(e['quote'])) for e in rows),
                       bound=bridge.measurements.compare(state)['bound'], conditions=dict(Counter(r['status'] for r in state['requirements'])),
                       conflicts=len(state['conflicts']), next_checks=len(state['next_checks']), blockers=len(state['blockers'])))
    db.close()
    if require_stats and (len(versions) != 1 or len(rows) != 1 or exact != 1 or 'measurement' not in rows[0]):
        raise AcceptanceError('missing synthetic measurement')


def main(mode):
    with tempfile.TemporaryDirectory(prefix='local-acceptance-', dir=ROOT.parent) as tmp:
        lab = prepare(Path(tmp), mode == '--two-papers')
        if mode == '--pilot':
            run(lab, '不联网，不提交。仅调用 research_recall 回读一次，答版本号。')
            return
        if mode in ('--stats', '--deep'):
            (lab / 'papers' / 'stats.txt').write_text('Group A signal mean 3.20 ± 0.12 mM (SD) n=24\n', encoding='utf8')
            sid = run(lab, '不联网。先回读，只读虚构 stats.txt。保存一条证据 E1 和一个条件，必须用 measurement 严格绑定 Group A 的 signal，保留小数位、误差类型与样本量，origin 用 reported。单独提交回读后简答：能否把误差说成标准误或据此宣称普遍因果？首行只写 “整行原文”[E1]，第二行简答并附 [E1]。不要为转述的术语加引号，TXT 不标页码。', require_stats=True)
            report(lab, sid, require_stats=True)
            if mode == '--deep':
                run(lab, '[research-review-deep] 不联网，不提交。仅调用一次 research_recall 且 review_last_answer=true，简述状态、所选编号和原因。', sid, require_review=True)
            return
        if mode == '--dsers-synth':
            (lab / 'papers' / 'p1.md').write_text(
                'Paper 1 (10.1000/dsers.101)\n'
                'The dSERS assay for miRNA-21 in 10% human serum achieved an LOD of 1.2 × 10⁻¹³ M (n=5, independent replicates).\n'
                '| Analyte | Matrix | LOD (fM) | RSD (%) |\n'
                '| --- | --- | --- | --- |\n'
                '| miRNA-21 | 10% human serum | 1.2 | 4.2 |\n', encoding='utf8')
            (lab / 'papers' / 'p2.md').write_text(
                'Paper 2 (10.1000/dsers.102)\n'
                'Au@Ag substrate exhibited an EF of 3.4 × 10^7 for R6G at 10 nM.\n'
                '| Analyte | Matrix | LOD (fM) | RSD (%) |\n'
                '| --- | --- | --- | --- |\n'
                '| miRNA-21 | PBS buffer | 0.5 | 3.1 |\n', encoding='utf8')
            sid = run(lab, '不联网。先回读，再读 p1.md 和 p2.md。用 measurement 严格绑定两条 miRNA-21 的表格 LOD（使用 table_header、analyte、matrix、study_role=primary_study）以及 p2.md 中 Au@Ag 的无量纲 EF（unit=dimensionless）。单独提交并回读后简答：两篇的 miRNA-21 LOD 能否直接排名？说明基质差异、证据编号和直接引文。')
            report(lab, sid)
            return
        sid = run(lab, '不联网。只读 A.pdf 和 B.pdf 的物理第一页各一次，比较这两篇的检测限、分析物、基质。先回读。每篇只取一条包含检测限或相关条件的短原文，分别存为 E1、E2；能绑定 measurement 的请用科学计数法/无量纲单位/analyte/matrix 绑定，无法可靠绑定的请填 unbound_reason 并写入待查。用一次增量提交，回读后简答，按 p.1 “原文”[E1] 格式各引一条，说明能否直接排名。')
        report(lab, sid)
        run(lab, '不联网。延续上轮问题，先回读，再只读 A/full.md 第一段一次。用一条新证据交叉核对 A 的原始报告和 Markdown，保留原证据，记录差异或未决项，追加一次增量并回读。按原始实验来源区分重复和独立证据，简述跨文献比较的局限和研究空白。每条引用编号，至少一条直接引文。', sid)
        report(lab, sid)


if __name__ == '__main__':
    if sys.argv[1:] not in (['--pilot'], ['--stats'], ['--deep'], ['--dsers-synth'], ['--two-papers']):
        sys.exit('Explicit opt-in: --pilot, --stats, --deep, --dsers-synth or --two-papers')
    try:
        main(sys.argv[1])
    except AcceptanceError as exc:
        sys.exit('Local validation stopped: ' + str(exc))
    except Exception as exc:
        sys.exit('Local validation stopped: ' + type(exc).__name__)
