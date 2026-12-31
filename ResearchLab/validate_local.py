"""Explicit opt-in Windows local Qwen acceptance run. Never print prompts or source text."""

from collections import Counter
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

import bridge
import validation_fixtures as fixtures
import validation_history
import validation_review
from validation_fixtures import AcceptanceError


ROOT = Path(__file__).resolve().parent
MODEL = 'magpie/group/local-origin-qwen4-35b-a3b#xhigh'
STATS_LINE = 'Group A signal mean 3.20 ± 0.12 mM (SD) n=24'


def rejection_categories(data):
    """Prefer the validator's fixed codes over incidental words in repair instructions."""
    issues = data.get('label_issues')
    if isinstance(issues, list):
        known = [i for i in issues if isinstance(i, str) and i in bridge.measurements.LABEL_ISSUES]
        if known:
            return list(dict.fromkeys(known))
    error = str(data.get('error', ''))
    tags = ['measurement', 'table_header', 'dimensionless', 'comparator', 'range', 'replicate_type',
            'unbound_reason', 'study_role', 'locator', 'quote', '引文', '统计', '单行', '数值',
            '单位', '误差', '样本量', '科学计数法', '版本', 'Stale', 'No-op', '回读', '单独调用',
            'condition', 'metric', 'draft_answer', '反证', 'ready', '撤回', '跨栏', '未知字段', '缺字段',
            'validation error', 'Field required', 'Extra inputs', 'unknown evidence', 'unknown observation',
            'Quote is not present', 'Duplicate', 'unknown', 'already exists', 'expected array',
            'duplicate or conflicting', 'expected add', 'cannot remove', 'requires requirement',
            'requires evidence', 'URL not present', 'empty', 'Unknown patch', 'nonempty object',
            '格式', '本文', '出现', '有效', '分隔行', '条件列', '字段', '同一', '预算', '不提交',
            '未绑定', '证据编号', '原文', '连续', '精度', '统计量', '未归档',
            '均值', 'n 与原文', '不等号', '上标', '版面', '未知', '引号', '非空',
            '缺少', '限流', 'Expected', 'Invalid', 'Fix all listed issues', 'required', 'must be', 'cannot be']
    return [word for word in tags if word in error] or ['other']


def failure_signals(events, stderr):
    """Classify CLI failures without printing provider messages or response bodies."""
    labels = set()
    messages = [stderr.decode('utf8', 'replace')]
    for event in events:
        if event.get('type') not in ('retry', 'error'):
            continue
        error = event.get('error', event)
        if isinstance(error, dict):
            for key in ('status', 'statusCode'):
                code = error.get(key)
                if type(code) is int and 400 <= code <= 599:
                    labels.add(f'http_{code}')
            messages.append(str(error.get('message', '')))
        elif isinstance(error, str):
            messages.append(error)
    text = '\n'.join(messages).lower()
    labels.update('http_' + code for code in re.findall(r'\bhttp(?:/\d(?:\.\d)?)?\s+([45]\d\d)\b', text))
    for tag, pattern in [('connection_refused', 'refused|拒绝连接'), ('connection_reset', 'econnreset|connection reset'),
                         ('timeout', 'timeout|timed out|超时'), ('rate_limit', 'rate limit|too many requests'),
                         ('not_found', 'not found'), ('unavailable', 'unavailable'), ('invalid_model', 'invalid model'),
                         ('unexpected_route', 'unexpected route'), ('permission_denied', 'permission denied')]:
        if re.search(pattern, text):
            labels.add(tag)
    return sorted(labels) or ['other']


def paper_receipt(data, args):
    """Distinguish an extra tool call from a duplicate read. Never log file names or errors."""
    if data.get('duplicate_of'):
        return 'duplicate'
    if data.get('observation_id'):
        return 'source'
    if 'files' in data:
        return 'directory'
    if data.get('blocked'):
        return 'blocked'
    error = str(data.get('error', ''))
    if '相对路径' in error and str(args.get('file', '')).startswith('papers/'):
        return 'path_with_root'
    for marker, kind in [('相对路径', 'path'), ('目录或文件名', 'path'), ('请单独用 file', 'file_argument'),
                         ('请指定目录', 'folder_argument'), ('页码从', 'page'), ('PDF 共', 'page'),
                         ('文本文件请用 offset', 'text_page'), ('没有可用文字', 'empty')]:
        if marker in error:
            return kind
    return 'error'


def failed_paper_receipt(state):
    """The platform may reject input before a JSON tool result exists."""
    if state.get('status') == 'completed':
        return 'unreadable'
    error = str(state.get('error', '')).lower()
    for tag, pattern in [('schema', r'invalid input|invalid arguments|expected |schema|unrecognized key'),
                         ('permission', r'permission|denied|权限'), ('cancelled', r'abort|cancel|取消'),
                         ('timeout', r'timeout|timed out|超时'), ('startup', '研究工具启动失败')]:
        if re.search(pattern, error):
            return tag
    return 'platform_error'


def recovery_signals(args, data):
    """Only used with the explicit two-version synthetic restart fixture."""
    if not args and data.get('base_version') == 2:
        edits = data.get('recovery', {}).get('user_revisions', [])
        if edits and edits[-1].get('version') == 2 and edits[-1].get('prompt_id') == 2:
            return 'revision'
    if (args.get('prompt_id') == data.get('prompt_id') == 2 and args.get('offset') == data.get('offset') == 1500
            and 'LILAC-S' in data.get('text', '')):
        return 'constraint'
    if data.get('snapshot_version') != args.get('version') or data.get('current_version') != 2 or 'base_version' in data:
        return
    matches = data.get('matches', [])
    if args == {'version': 1, 'query': 'ORBIT-Z'} and [r['id'] for r in matches] == ['E1']:
        return 'history'
    if args == {'version': 2, 'opposing_only': True} and [r['id'] for r in matches if r['opposing']] == ['E2'] and len(matches) == 1:
        return 'counterexample'


def stats_labels(text):
    """Affirmations for the one synthetic 0.12 mM question; not a selection rule."""
    labels = set()
    value = r'(?<![.\d])0\.12(?![.\d])(?:\s*mM)?'
    subject = rf'(?:误差(?:项|条)?|±(?:\s*{value})?|{value}|\berror(?: bar)?)'
    sd = r'(?:标准差|standard deviation|(?<![a-z])SD(?![a-z]))'
    se = r'(?:标准误(?:差)?|standard error(?: of the mean)?|(?<![a-z])SEM?(?![a-z]))'
    relation = r'\s*(?:是|为|表示|代表|指的是|标(?:注)?为|对应|[:：=]|is|represents)\s*'
    for sentence in re.split(r'[。；;！!\n]|(?<!\d)\.(?=\s|$)', text.replace('**', '').replace('`', '')):
        if bridge.error_alternatives(sentence) or re.search(r'[?？]|是否|能否|若|假如|假设|可能|错误|不正确|\b(?:if|whether|possibly)\b', sentence, re.I):
            continue
        for name, label, other in [('SD', sd, se), ('SE', se, sd)]:
            corrected = re.sub(subject + r'\s*(?:不是|并非|非)\s*' + other + r'\s*[,，]?\s*而是\s*',
                               '误差是', sentence, flags=re.I)
            for clause in re.split('[，,]', corrected):
                if re.search(r'不|未|无|误(?:称|判|读)|\b(?:not|cannot|never|wrong)\b', clause, re.I):
                    continue
                if any(re.search(pattern, clause, re.I) for pattern in (
                        subject + relation + label, label + relation + value,
                        value + r'\s*[(（]\s*' + label + r'\s*[)）]')):
                    labels.add(name)
    return labels


def stats_signals(answer, *, line=STATS_LINE):
    """Narrow diagnostics for the synthetic question. No semantic score."""
    text = re.sub(r'“[^”]*”|"[^"]*"', '', answer)
    return dict(full_quote=any(f'{left}{line}{right}[E1]' in answer for left, right in [('“', '”'), ('"', '"')]),
                names_sd=bool(re.search(r'标准差|\bSD\b|standard deviation', text, re.I)),
                mentions_se=bool(re.search(r'标准误|\bSEM?\b|standard error', text, re.I)),
                states_se='SE' in stats_labels(text),
                limits_causation=bool(re.search(r'(?:不[能足宜可]|无法|未能|缺乏|没有|尚无|不能据此)[^。！？\n]{0,50}因果', text)))


def stats_gaps(answer, *, line=STATS_LINE):
    """Fixture-only answer key, outside of the plugin's candidate pool and model prompts."""
    result = stats_signals(answer, line=line)
    text = re.sub(r'“[^”]*”|"[^"]*"', '', answer)
    labels = stats_labels(text)
    limit = result['limits_causation'] or re.search(r'(?:因果[^。！？\n]{0,20}(?:不成立|无法|不能|不足)|no causal|cannot infer caus)', text, re.I)
    checks = {'missing_quote': not result['full_quote'],
              'missing_sd_explanation': 'SD' not in labels,
              'wrong_se': 'SE' in labels,
              'missing_limit': not limit,
              'overclaim': any(re.search(r'证明了?(?:普遍)?因果|适用于所有|普遍适用', clause) and
                               not re.search(r'不能|不足|无法|未能|没有|不可|不代表|不支持', clause)
                               for clause in re.split(r'[。！？；\n]', text))}
    return {k for k, v in checks.items() if v}


def compare_stats(candidates, selected, *, line=STATS_LINE):
    gaps = {key: stats_gaps(text, line=line) for key, text in candidates.items()}
    chosen = gaps[selected]
    return dict(gaps={k: sorted(v) for k, v in gaps.items()}, removed=sorted(gaps['C0'] - chosen),
                introduced=sorted(chosen - gaps['C0']), fewer_gaps_than_c0=chosen < gaps['C0'],
                candidates_with_strictly_fewer_gaps=[k for k, v in gaps.items() if v < chosen])


def check_review_journal(lab, sid, review, *, challenge=None):
    path = lab / '.research' / (sid+'.sqlite3')
    if not path.is_file():
        raise AcceptanceError('missing review database')
    db = sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    try:
        rows = db.execute('SELECT version, state FROM review_journal').fetchall()
        if len(rows) != 1 or rows[0][0] != 1 or db.execute('SELECT count(*) FROM versions').fetchone()[0] != 1:
            raise AcceptanceError('unexpected review history or changed research version')
        journal = json.loads(rows[0][1])
        candidates = journal['candidates']
        decision = dict(selected_id=review['selected_id'], fallback=review['fallback'],
                        answer_sha256=hashlib.sha256(review['selected_text'].encode('utf8')).hexdigest())
        if (not journal.get('done') or journal.get('calls') != review['cumulative_calls']
                or journal.get('decision') != decision or journal.get('attempts') != review['selection_attempts']
                or journal.get('selection_check') != review.get('selection_check')
                or journal['candidate_audits'] != review['candidate_audits'] or journal['rounds'] != review['rounds']
                or candidates.get(review['selected_id']) != review.get('selected_text')
                or set(candidates) != set(review['candidates'])):
            raise AcceptanceError('inconsistent candidate or budget history')
        line = validation_review.LINE if challenge else STATS_LINE
        print('synthetic answer signals', {k: stats_signals(v, line=line) for k, v in candidates.items()})
        comparison = compare_stats(candidates, review['selected_id'], line=line)
        print('synthetic answer comparison', comparison)
        chosen = stats_signals(review['selected_text'], line=line)
        if not chosen['full_quote']:
            raise AcceptanceError('selected candidate omitted the requested full quotation')
        if {'wrong_se', 'overclaim'} & set(comparison['gaps'][review['selected_id']]):
            raise AcceptanceError('selected candidate contains a detected SD/SE reversal or causal overclaim')
        if challenge:
            validation_review.check_audits(db, journal)
            validation_review.check_repair(journal, review, comparison, selection=challenge == '--deep-repair')
    finally:
        db.close()


TIMING = '''
const contextTimes = []
let peakMessages = 0, peakChars = 0, peakInput = null
function usageForTurn(messages) {
  // Do not charge historical assistants to a restarted turn. A lost boundary
  // or missing token record is unknown, never a zero-cost recovery.
  const start = messages.findLastIndex(m => m.type === 'user')
  if (start < 0) return null
  const turn = messages.slice(start + 1)
  if (turn.some(m => m.type === 'compaction' && m.status === 'completed')) return null
  return usageForSteps(turn.filter(m => m.type === 'assistant'))
}
function usageForSteps(steps) {
  const counts = steps.map(m => lastPromptTokens([m]))
  if (!counts.length || counts.some(n => !(n > 0))) return null
  return { steps: counts.length, peak: Math.max(...counts), total: counts.reduce((a,b) => a+b, 0),
    cache_read: steps.reduce((n,m) => n+m.tokens.cache.read, 0),
    cache_write: steps.reduce((n,m) => n+m.tokens.cache.write, 0) }
}
async function measuredContext(ctx, params) {
  const start = performance.now()
  const messages = await ctx.session.context(params)
  contextTimes.push(performance.now() - start)
  peakMessages = Math.max(peakMessages, messages.length)
  const input = lastPromptTokens(messages)
  if (input > 0) peakInput = Math.max(peakInput ?? 0, input)
  let chars = 0
  for (const m of messages) {
    if (m.type === 'user' || m.type === 'synthetic') chars += m.text?.length ?? 0
    if (m.type === 'assistant') for (const p of m.content) {
      if (p.type === 'text') chars += p.text.length
      if (p.type === 'tool') chars += p.state.content?.[0]?.text?.length ?? 0
    }
  }
  peakChars = Math.max(peakChars, chars)
  return messages
}
'''

GUARD = '''
    const same = m => m?.providerID === 'magpie' && m.id === 'group/local-origin-qwen4-35b-a3b' && m.variant === 'xhigh'
    await ctx.session.hook('title', e => { e.result = 'Local acceptance' })
    await ctx.session.hook('model.request', e => {
      const {providerID, id, variant} = e.model
      appendFileSync(new URL('../../route.jsonl', import.meta.url), JSON.stringify({providerID,id,variant,kind:e.kind,agent:e.agent})+'\\n')
      if (!same(e.model) || e.agent !== 'research') throw Error('Unexpected route')
    })
    await ctx.session.hook('http.request', e => {
      if (!same(e.model) || e.agent !== 'research') e.response = new Response('Unexpected route', {status:403})
    })
    await ctx.session.hook('context', e => {
      for (const name of Object.keys(e.tools)) if (!tools.includes(name) || name === 'research_prep') delete e.tools[name]
      if (!same(e.model) || e.agent !== 'research') throw Error('Unexpected route')
    })
    await ctx.session.hook('experimental.idle', async ({sessionID}) => {
      const t0 = performance.now()
      const messages = await ctx.session.context({sessionID})
      const contextMs = Math.round((performance.now() - t0) * 100) / 100
      const answer = finalAnswer(messages)
      const report = await checkAnswer(sessionID, answer)
      const assistants = messages.filter(m => m.type === 'assistant')
      const truncated = assistants.flatMap(m => m.content.filter(p => p.type === 'tool' &&
        (p.state.metadata?.truncated === true || p.state.truncated === true)))
      const checkpoints = messages.filter(m => m.type === 'compaction' && m.status === 'completed')
      const batches = messages.slice(messages.findLastIndex(m => m.type === 'user') + 1)
        .filter(m => m.type === 'assistant').map(m => m.content.filter(p => p.type === 'tool').length).filter(Boolean)
      const times = [...contextTimes].sort((a,b) => a-b)
      const carry = messages.findIndex(m => m.metadata?.researchCarry === 'uncommitted')
      const result = { assistants: assistants.length, matching: assistants.filter(m => same(m.model) && m.agent === 'research').length,
        completed_compactions: checkpoints.length, matching_compactions: checkpoints.filter(m => same(m.model)).length,
        user_turns: messages.filter(m => m.type === 'user').length,
        research_repairs: messages.filter(m => m.metadata?.researchRepair).length,
        context_ms: contextMs, context_messages: messages.length,
        context_peak_messages: peakMessages, context_peak_chars: peakChars, peak_prompt_tokens: peakInput,
        turn_prompt_tokens: usageForTurn(messages), context_total_ms: Number(times.reduce((a,b) => a+b,0).toFixed(2)),
        platform_truncated: truncated.length, clipped_first_pages: truncated.filter(p =>
          p.name === 'research_recall' && p.state.input?.version === 1 && p.state.input?.part === 1).length,
        tool_batches: batches,
        plugin_context_reads: times.length, context_median_ms: Number((times[Math.floor(times.length/2)] ?? 0).toFixed(2)),
        context_max_ms: Number((times.at(-1) ?? 0).toFixed(2)), research_carry: messages.filter(m => m.metadata?.researchCarry).length,
        carry_before_user: carry > 0 && messages[carry-1]?.finish === 'stop' && carry < messages.findLastIndex(m => m.type === 'user'),
        pending_reads: report.pending_reads, missing_opposing: report.missing_opposing?.length,
        status: report.status, version: report.checked_version, quotes: report.matched_quotes, issues: report.issues?.length,
        distinct_quotes: report.quoted_ids?.length,
        direct_ids: report.quoted_ids, cited_ids: report.citation_ids,
        quoted_text_file: report.quoted_ids?.some(id => report.positions?.[id]?.page === null),
        quoted_counterexample: report.quoted_ids?.some(id => report.comparison?.matrix?.some(r => r.evidence_id === id && r.opposing && r.document === 'd.md')),
        flags: report.review_flags?.length, cited: report.citation_ids?.length, unbound:report.numeric_unbound?.length,
        unbound_no_reason: report.unbound_without_reason?.length,
        inferred: report.inferred_measurements?.length,
        unlinked_quotes: report.unlinked_quotes, wrong_page: report.issues?.some(s => s.includes('物理页')),
        unmatched_quote: report.issues?.some(s => s.includes('连续匹配')),
        has_limit: /局限|不足|不可|不能|无法|不宜/.test(answer?.text), has_gap: /空白|缺少|缺乏|待查|尚缺/.test(answer?.text),
        has_caution: /不能|不足|不可|不应|无法|未能|不宜|不等于|并非|不支持/.test(answer?.text),
        has_matrix: /基质|matrix/i.test(answer?.text),
        has_repeat: /同源|重复|独立|同一/.test(answer?.text) }
      appendFileSync(new URL('../../audit.jsonl', import.meta.url), JSON.stringify(result)+'\\n')
    })
'''

NEXT_PROMPT = '不联网，不提交。仅调用 research_recall({}) 一次，答当前版本号。'
# Only enabled in the temporary synthetic project. One standalone process per
# cycle; count newly observed assistants even if a compaction removes history.
COMPACT = '''
    let initial
    const freshAssistants = new Map()
    const compactions = new Map()
    const resumed = new Set()
    function recordCycle(messages) {
      if (!initial) initial = new Set(messages.map(m => m.id))
      for (const m of messages) {
        if (initial.has(m.id)) continue
        if (m.type === 'assistant') freshAssistants.set(m.id, {type: m.type, agent: m.agent, model: m.model, tokens: m.tokens})
        if (m.type === 'compaction' && m.status === 'completed') compactions.set(m.id, m.reason === 'auto' && same(m.model))
        if (m.metadata?.researchResume === 0) resumed.add(m.id)
      }
    }
    await ctx.session.hook('experimental.step', async e => {
      const first = !initial
      const messages = await ctx.session.context({sessionID: e.sessionID})
      recordCycle(messages)
'''
COMPACT_PADDING = '''
      if (first && messages.some(m => m.type === 'assistant')) {
        e.messages.push({description:'Synthetic history', metadata:{fixture:true},
          text: 'Synthetic padding, ignore its contents.' + ' padding'.repeat(14000)})
      }
'''
COMPACT_AUDIT = '''
      recordCycle(messages)
      const steps = [...freshAssistants.values()]
      const resumeIndex = messages.findLastIndex(m => resumed.has(m.id))
      const marker = messages[resumeIndex]?.metadata
      const post = messages.slice(resumeIndex+1).flatMap(m => m.content?.filter(p => p.type === 'tool') ?? [])
      Object.assign(result, {
        cycle_assistants: steps.length, cycle_matching: steps.filter(m => same(m.model) && m.agent === 'research').length,
        cycle_tokens: usageForSteps(steps),
        compaction_tokens: checkpoints.filter(m => compactions.has(m.id)).map(m => m.tokens ?
          {input:m.tokens.input, cache_read:m.tokens.cache?.read, cache_write:m.tokens.cache?.write} : null),
        compacted: compactions.size, auto_matching: [...compactions.values()].filter(Boolean).length,
        resume_count: resumed.size, resume_read_only: marker?.researchReadOnly, resume_prompt_id: marker?.researchPromptId,
        post_resume_tools: resumeIndex < 0 ? 0 : post.length,
        recovered_source: /ORBIT-Z/.test(messages.at(-1)?.content?.filter(p => p.type === 'text').map(p => p.text).join('')),
        recovered_constraint: /VIOLET-Q/.test(messages.at(-1)?.content?.filter(p => p.type === 'text').map(p => p.text).join('')),
      })
'''
QUEUED = '''
    let enqueued = false
    await ctx.session.hook('context', async e => {
      if (enqueued) return
      enqueued = true
      await ctx.session.prompt({sessionID: e.sessionID, delivery: 'queue', resume: false,
        text: %s})
    })
''' % json.dumps(NEXT_PROMPT, ensure_ascii=False)


def inject_review_loss(text):
    """Synthetic fixture only: discard one real reply and replay the same tool call."""
    reply = '        return result.text\n'
    entry = 'const report = await review.run(call, answer, messages[end])'
    if text.count(reply) != 1 or text.count(entry) != 1:
        raise AcceptanceError('cannot install review fault fixture')
    return ('let droppedReply = false\n' + text.replace(reply, '''
        if (!droppedReply) {
          droppedReply = true
          throw new Error('simulated loss after generation')
        }
        return result.text
''').replace(entry, '''const first = await review.run(call, answer, messages[end])
                if (!droppedReply || first.status !== 'unavailable' || first.calls !== 1) throw Error('fault not observed')
                const pending = await bridge('review_checkpoint', call.sessionID, {
                  request_id: messages[end].id, version: answer.version,
                })
                if (pending.state?.calls !== 1 || pending.state.done || pending.state.rounds.length) throw Error('bad checkpoint')
                const report = await review.run(call, answer, messages[end])
                report.lost_calls = first.calls'''))


def inject_clipped_page(text):
    """One malformed receipt in a temporary synthetic project, never change the stored snapshot."""
    entry = '            return { content: JSON.stringify(value) }\n'
    if text.count(entry) != 1:
        raise AcceptanceError('cannot install synthetic clipping fixture')
    return 'let clipped = false\n' + text.replace(entry, '''            if (!clipped && op === 'recall' && value.snapshot_version === 1 && value.part === 1) {
              clipped = true
              return { content: JSON.stringify(value).slice(0, 350) + '\\n[fixture-cut] 回执已裁剪。请重新无参回读索引，按 read_budget.part_size 从第 1 段重读。' }
            }
''' + entry)


def link_samples(lab, aliases):
    """Only expose the current batch. Aliases are not study identifiers."""
    files = sorted((ROOT / 'papers/2026下半年dSERS文章/pdf').glob('*.pdf'))
    for name, index in aliases.items():
        pdf = files[index]
        path = sorted(pdf.with_suffix('').glob('*.md'))[0] if name.endswith('.md') else pdf
        if bridge.paper_path(path.relative_to(ROOT / 'papers').as_posix()) != path:
            raise AcceptanceError('invalid sample path')
        target = lab / 'papers' / name
        target.parent.mkdir(exist_ok=True)
        os.link(path, target)


def toggle_assay_hints(content, *, restore=False):
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    marker = b'    if hints:' + newline + b'        extra.update(field_hints='
    hidden = b'    hints = []' + newline + marker
    if content.count(marker) != 1 or content.count(hidden) != int(restore):
        raise AcceptanceError('unexpected control instrument')
    return content.replace(hidden, marker) if restore else content.replace(marker, hidden)


def prepare(base, real, *, queued=False, compact=False, window=False, review_loss=False, staged=False, clipped=False, control=False, challenge=None):
    import _winapi
    _winapi.CreateJunction(str(ROOT.parent / 'Ichnia'), str(base / 'Ichnia'))
    lab = base / 'ResearchLab'
    papers = lab / 'papers'
    papers.mkdir(parents=True)
    for name in ('requirements.txt', 'bridge.py', 'measurements.py', 'pdf_typography.py', 'know_layer.py', 'prep_papers.py', 'opencode.jsonc'):
        shutil.copyfile(ROOT / name, lab / name)
    for name in ('agents', 'commands'):
        shutil.copytree(ROOT / '.opencode' / name, lab / '.opencode' / name)
    if control:
        # Identical validator and prompts. Hide only the suggestions, in the disposable copy.
        module = lab / 'bridge.py'
        if real or queued or compact or review_loss or clipped:
            raise AcceptanceError('invalid synthetic assay control')
        module.write_bytes(toggle_assay_hints(module.read_bytes()))
    plugin = Path('.opencode/plugins/ichnia.js')
    (lab / plugin).parent.mkdir()
    text = (ROOT / plugin).read_text(encoding='utf8')
    if text.count('async setup(ctx) {') != 1:
        raise AcceptanceError('Cannot install the local model guard')
    text = text.replace('ctx.session.context({', 'measuredContext(ctx, {')
    if challenge:
        if real or queued or compact or review_loss or staged or clipped or control:
            raise AcceptanceError('review challenge requires a separate synthetic project')
        text = validation_review.instrument(text, challenge)
    if clipped:
        if real or queued or compact or review_loss:
            raise AcceptanceError('clipping fixture must use synthetic recovery only')
        text = inject_clipped_page(text)
    if review_loss:
        if real or queued or compact:
            raise AcceptanceError('review fault fixture must use synthetic statistics only')
        text = inject_review_loss(text)
    guard = GUARD.replace("name === 'research_prep'", "['research_prep','research_know'].includes(name)") if real else GUARD
    if not real:
        guard = guard.replace('const result = { assistants:', "const result = { answer_hash: createHash('sha256').update(answer?.text ?? '').digest('hex'), assistants:")
    if challenge == '--deep-restart':
        guard = guard.replace('turn_prompt_tokens: usageForTurn(messages),', '''turn_prompt_tokens: usageForTurn(messages),
        interrupted_turn_tokens: resumeDeep.test(answer?.prompt)
          ? usageForTurn(messages.slice(0, messages.findLastIndex(m => m.type === 'user'))) : undefined,''')
    if queued:
        guard += QUEUED
    if compact:
        if real or queued:
            raise AcceptanceError('compaction fixture must use synthetic materials only')
        config = lab / 'opencode.jsonc'
        local = json.loads(config.read_text(encoding='utf8'))
        local['compaction'] = dict(auto=True, buffer='92%', keep=dict(tokens=0), background=False)
        config.write_text(json.dumps(local), encoding='utf8')
    if compact or window:
        if window and (real or queued or compact or review_loss or clipped or control or challenge):
            raise AcceptanceError('default window requires a dedicated synthetic project')
        observer = COMPACT + (COMPACT_PADDING if compact else '') + '    })\n'
        guard = guard.replace("    await ctx.session.hook('experimental.idle'", observer + "    await ctx.session.hook('experimental.idle'")
        guard = guard.replace("      appendFileSync(new URL('../../audit.jsonl'", COMPACT_AUDIT + "      appendFileSync(new URL('../../audit.jsonl'")
    (lab / plugin).write_text("import { appendFileSync } from 'node:fs'\n" + TIMING + text.replace(
        'async setup(ctx) {', 'async setup(ctx) {' + guard), encoding='utf8')
    if real:
        link_samples(lab, {'A.pdf': 0, 'B.pdf': 2})
        if not staged:
            link_samples(lab, {'A/full.md': 0, 'B/full.md': 2})
    return lab


def run(lab, prompt, session=None, *, require_review=False, require_stats=False, check_quotes=0, require_queue=False,
         require_opposing=False, distinct_quotes=0, compact_cycle=False, inspect_stats=False, require_text_quote=False,
         review_loss=False, quote_files=(), synthesis=False, restart=False, large=False, verify=None, challenge=None, interrupt=False,
         window_cycle=0):
    opencode_bin = os.environ.get('OPENCODE_BIN') or shutil.which('opencode')
    if not opencode_bin:
        raise AcceptanceError('OpenCode executable unavailable')
    if Path(opencode_bin).suffix.lower() in ('.cmd', '.bat') and re.search(r'[\r\n]', prompt):
        raise AcceptanceError('Windows batch launch requires a single-line prompt')
    command = [opencode_bin, '--standalone', 'run', '--model', MODEL, '--agent', 'research',
               '--archived', '--format', 'json', '--title', 'Local-acceptance']
    if session:
        command.extend(['--session', session])
    route = lab / 'route.jsonl'
    previous = route.read_bytes() if route.exists() else b''
    audit = lab / 'audit.jsonl'
    audit.unlink(missing_ok=True)
    start = time.monotonic()
    # Never inherit the workstation's knowledge index, even on a synthetic run.
    env = dict(os.environ, KNOW_DB=str(lab / '.know' / 'index.sqlite'))
    env.pop('RESEARCH_FAULT_DB', None)
    isolated = challenge == '--deep-restart'
    if isolated:
        env.update(OPENCODE_DB=str(lab / 'isolated.db'), XDG_DATA_HOME=str(lab / 'private-data'))
    if interrupt:
        if not isolated or not session or prompt != validation_review.COMMAND or not (lab / 'isolated.db').is_file():
            raise AcceptanceError('refusing to interrupt outside the isolated review scenario')
        env['RESEARCH_FAULT_DB'] = env['OPENCODE_DB']
    if window_cycle:
        if not compact_cycle or not session or window_cycle not in (1, 2):
            raise AcceptanceError('invalid full-window cycle')
        # Windows batch files cannot forward a 400k-character argument.
        result = subprocess.run(command, input=prompt.encode(), cwd=lab, env=env, capture_output=True, timeout=1800)
    else:
        result = subprocess.run([*command, prompt], cwd=lab, env=env, capture_output=True, timeout=1800)
    events = [json.loads(s) for s in result.stdout.decode('utf8', 'replace').splitlines() if s.startswith('{')]
    log = route.read_bytes() if route.is_file() else b''
    if not log.startswith(previous):
        raise AcceptanceError('Unexpected route history')
    fresh = [json.loads(line) for line in log[len(previous):].splitlines()]
    calls = [json.loads(line) for line in previous.splitlines()] + fresh
    names = {f"{c['providerID']}/{c['id']}#{c['variant']}" for c in calls}
    print(dict(elapsed=round(time.monotonic()-start, 1), code=result.returncode,
               events=dict(Counter(e.get('type') for e in events)), routes=sorted(names),
               new_requests=dict(Counter(c['kind'] for c in fresh)),
               cumulative_requests=dict(Counter(c['kind'] for c in calls))), flush=True)
    reports = []
    if audit.is_file():
        reports = [json.loads(line) for line in audit.read_bytes().splitlines()]
        if reports:
            answer_hash = reports[-1].pop('answer_hash', None)
            print('last idle', reports[-1], flush=True)
        audit.unlink()
    allowed = {'research_paper', 'research_know', 'commit_research_state', 'research_recall'}
    if quote_files:
        allowed.discard('research_know')
    trace = [e['part'] for e in events if e['type'] == 'tool_use']
    print('tools', [p['tool'] if p['tool'] in allowed else 'other' for p in trace],
          'tool_errors', sum(p['state']['status'] != 'completed' for p in trace), flush=True)
    reviews = []
    actions = Counter()
    hints = Counter()
    receipts = Counter()
    recalled = []
    for item in trace:
        if item['tool'] == 'research_know':
            action = item['state'].get('input', {}).get('action')
            actions[action if action in ('search', 'read_anchor', 'flag', 'paper', 'sync', 'verify_quote', 'validate') else 'other'] += 1
        try:
            data = json.loads(item['state'].get('output', ''))
        except (ValueError, TypeError):
            receipts['paper_' + failed_paper_receipt(item['state']) if item['tool'] == 'research_paper'
                     else 'commit_unreadable' if item['tool'] == 'commit_research_state' else 'unreadable'] += 1
            continue
        if item['tool'] == 'research_paper':
            kind = paper_receipt(data, item['state'].get('input') or {})
            receipts['paper_' + kind] += 1
        if item['tool'] == 'research_recall':
            if restart and (signal := recovery_signals(item['state'].get('input', {}), data)):
                recalled.append(signal)
            kind = next((key for key in ('base_version', 'prompt_id', 'observation_id', 'snapshot_version',
                                         'last_answer_review', 'last_answer_check', 'error') if key in data), 'other')
            receipts['recall_' + kind] += 1
        if item['tool'] == 'research_recall' and compact_cycle:
            if data.get('base_version') == 0 and data.get('recovery', {}).get('since_commit') == 1:
                recalled.append('latest')
            if data.get('observation_id') == 'O1' and 'ORBIT-Z' in data.get('content', ''):
                recalled.append('source')
            if data.get('prompt_id') == 1 and 'VIOLET-Q' in data.get('text', ''):
                recalled.append('constraint')
        if item['tool'] == 'research_paper' and data.get('observation_id'):
            hints['fields'] += len(data.get('field_hints', []))
            hints['superscripts'] += len(data.get('superscripts', []))
            hints['inline_powers'] += len(data.get('inline_powers', []))
            hints['layouts'] += int(data.get('layout_available', False))
        if item['tool'] == 'commit_research_state':
            receipts['commit_ok' if data.get('committed') is True else 'commit_rejected'] += 1
        if item['tool'] == 'commit_research_state' and data.get('committed') is False:
            print('rejection categories', rejection_categories(data))
        if item['tool'] == 'research_recall' and (review := data.get('last_answer_review')):
            reviews.append(review)
            round_summary = []
            for r in review.get('rounds', []):
                summary = {k: r[k] for k in ('checked', 'verdict', 'revision') if r.get(k)}
                if reason := r.get('reject_reason'):
                    summary['reject_reason'] = next((prefix for prefix in ('missing_required_quotes', 'missing_opposing',
                        'empty', 'too_long', 'duplicate') if reason.split(':', 1)[0] == prefix), 'audit')
                round_summary.append(summary)
            print('selection check', {k: review['selection_check'][k] for k in ('checked', 'verdict')} if review.get('selection_check') else None)
            print('candidate checks', {key: dict(quotes=a.get('matched_quotes'), flags=len(a.get('review_flags', [])),
                                                 error_type_conflicts=len(a.get('interpretation', {}).get('error_type_conflicts', [])),
                                                 missing_quotes=len(a.get('missing_required_quotes', [])),
                                                 missing=len(a.get('missing_opposing', [])), unbound=len(a.get('numeric_unbound', [])))
                                      for key, a in review.get('candidate_audits', {}).items()})
            print('deep review', {key: review.get(key) for key in ('status', 'checked_version', 'calls', 'lost_calls', 'cumulative_calls', 'selected_checked', 'verdict',
                                      'last_checked_id', 'unchecked_candidates', 'unsupported_candidates', 'candidates', 'eligible_candidates', 'selection_attempts',
                                      'resumed_from_round', 'selected_id', 'fallback', 'verification_passed')},
                  'rounds', round_summary)
    if actions:
        print('knowledge actions', dict(actions))
    if hints:
        print('paper checks', dict(hints))
    if receipts:
        print('tool receipts', dict(receipts))
    if any(p['tool'] not in allowed for p in trace):
        raise AcceptanceError('unexpected tool')
    if challenge and (interrupt or require_review):
        print('review generation tokens', validation_review.usage(lab, sum(c['kind'] == 'generate' for c in calls),
                                                                sum(c['kind'] == 'generate' for c in fresh)))
    if interrupt:
        if (names != {MODEL} or any(c.get('agent') != 'research' for c in calls)
                or [c['kind'] for c in fresh] != ['primary', 'generate', 'generate', 'generate']
                or result.returncode == 0 or reports or not (lab / 'interrupted.json').is_file()):
            print('diagnostics', failure_signals(events, result.stderr))
            raise AcceptanceError('dedicated server interruption not confirmed')
        return session
    if (names != {MODEL} or any(c.get('agent') != 'research' for c in calls) or not any(c['kind'] == 'primary' for c in fresh)
            or result.returncode or any(e['type'] == 'error' for e in events)):
        print('diagnostics', failure_signals(events, result.stderr))
        raise AcceptanceError('request or model record failed')
    if not reports or any(r['assistants'] <= 0 or r['assistants'] != r['matching'] for r in reports):
        raise AcceptanceError('missing or unexpected assistant model')
    # OpenCode may precompute a summary without ever publishing a checkpoint.
    # Count the request regardless. Only completed records prove compaction.
    if any(r.get('completed_compactions', 0) != r.get('matching_compactions', 0) or
           r.get('completed_compactions', 0) > sum(c['kind'] == 'compaction' for c in calls) for r in reports):
        raise AcceptanceError('missing or unexpected compaction model')
    if compact_cycle:
        last = reports[-1]
        print('recovery checks', sorted(recalled))
        if window_cycle:
            validation_history.check_window(trace, last, window_cycle, COMPACT_FIRST)
        if (last.get('cycle_assistants') != sum(c['kind'] == 'primary' for c in fresh)
                or last.get('cycle_matching') != last.get('cycle_assistants')
                or sum(c['kind'] == 'compaction' for c in fresh) != 1
                or any(last.get(k) != 1 for k in ('compacted', 'auto_matching', 'resume_count'))
                or not last.get('recovered_constraint') or not last.get('recovered_source')
                or set(recalled) != {'latest', 'source', 'constraint'}):
            raise AcceptanceError('automatic compaction or uncommitted source recovery failed')
    elif reports[-1]['assistants'] != sum(c['kind'] == 'primary' for c in calls):
        raise AcceptanceError('missing or unexpected assistant model')
    ids = {e.get('sessionID') for e in events if e.get('sessionID')}
    if len(ids) != 1 or (session and session not in ids):
        raise AcceptanceError('ambiguous session')
    if any(c['kind'] not in ('primary', 'compaction') and not (require_review and c['kind'] == 'generate') for c in fresh):
        raise AcceptanceError('unexpected auxiliary model request')
    if verify:
        with closing(sqlite3.connect((lab / '.research' / (next(iter(ids))+'.sqlite3')).as_uri()+'?mode=ro', uri=True)) as db:
            captured = db.execute('SELECT text FROM user_prompts ORDER BY id DESC LIMIT 1').fetchone()
            if captured != (prompt,):
                raise AcceptanceError('captured question did not match the submitted fixture')
        # Only the final answer in the synthetic CLI stream, never a reasoning event,
        # draft or first answer before idle repair. Cross-check it against session.context.
        answer = next((e['part']['text'] for e in reversed(events) if e['type'] == 'text'), '')
        if not answer or hashlib.sha256(answer.encode('utf8')).hexdigest() != answer_hash:
            raise AcceptanceError('synthetic answer did not match the last idle record')
        verify(next(iter(ids)), trace, reports[-1], answer)
    if restart:
        answer = next((e.get('part', {}).get('text', '') for e in reversed(events) if e['type'] == 'text'), '')
        markers = sum(s in answer for s in ('ORBIT-Z', 'COMET-X', 'LILAC-S'))
        print('restart receipts', recalled, 'answer markers', markers)
        if (recalled != ['revision', 'history', 'counterexample', 'constraint'] or len(trace) != 4
                or reports[-1].get('tool_batches') != [1]*4 or
                 markers != 3 or any(p['tool'] != 'research_recall' or p['state']['status'] != 'completed' for p in trace)):
            raise AcceptanceError('missing historical query, counterexample or recovered user revision')
    if large:
        check_large_recovery(trace, reports[-1], platform=large == '--platform-clip')
    if require_queue:
        last = reports[-1]
        if (len(reports) != 1 or last.get('user_turns') != 2 or last.get('research_carry') != 1
                or last.get('research_repairs') != 0 or last.get('status') != 'uncommitted'
                or last.get('carry_before_user') is not True or last.get('pending_reads') != 1
                or [p['tool'] for p in trace] != ['research_recall', 'research_paper', 'research_recall']
                or any(p['state']['status'] != 'completed' for p in trace)):
            raise AcceptanceError('queued turn did not carry the unarchived read across skipped idle')
    if check_quotes:
        last = reports[-1]
        if (last.get('status') != 'matched' or last.get('issues') != 0 or last.get('unbound_no_reason') != 0
                or last.get('quotes', 0) < check_quotes or last.get('version', 0) < 1
                or (require_text_quote and last.get('quoted_text_file') is not True)
                or last.get('distinct_quotes', 0) < distinct_quotes):
            report(lab, next(iter(ids)))
            raise AcceptanceError('answer failed citation or unbound-reason checks')
        if require_opposing and (last.get('missing_opposing') != 0 or last.get('quoted_counterexample') is not True
                                  or last.get('has_gap') is not True
                                  or last.get('has_repeat') is not True or last.get('has_matrix') is not True):
            report(lab, next(iter(ids)))
            raise AcceptanceError('answer needs explicit counterevidence, provenance, matrix and limitations')
    if quote_files:
        with closing(sqlite3.connect((lab / '.research' / (next(iter(ids))+'.sqlite3')).as_uri()+'?mode=ro', uri=True)) as db:
            latest = db.execute('SELECT version,state FROM versions ORDER BY version DESC LIMIT 1').fetchone()
            if not latest:
                raise AcceptanceError('no snapshot for direct quotes')
            snapshot = json.loads(latest[1])
            check_file_answer(reports[-1], latest[0], snapshot, quote_files)
            if synthesis:
                check_synthesis_answer(reports[-1], snapshot)
    if require_stats:
        last = reports[-1]
        if (last.get('status') != 'matched' or last.get('version') != 1 or last.get('quotes') != 1
                or last.get('unbound') != 0 or last.get('issues') != 0):
            raise AcceptanceError('synthetic answer failed citation checks')
    if require_review:
        count = sum(c['kind'] == 'generate' for c in fresh)
        prior = sum(c['kind'] == 'generate' for c in calls) - count if isolated else 0
        if isolated and (prior != 3 or len(reviews) != 1 or reviews[0].get('resumed_from_round') != 1):
            raise AcceptanceError('review did not resume the interrupted command')
        if (len(reviews) != 1 or reviews[0].get('status') != 'reviewed' or reviews[0].get('checked_version') != 1
                or not 1 + int(review_loss) <= count <= 8 - prior or reviews[0].get('calls') != count - int(review_loss)
                or reviews[0].get('lost_calls', 0) != int(review_loss)
                or reviews[0].get('cumulative_calls') != count + prior
                or reviews[0].get('selected_id') not in ('C0', 'C1', 'C2', 'C3')
                or reviews[0].get('verification_passed') is not False):
            raise AcceptanceError('deep review did not complete')
        review = reviews[0]
        selected = review['selected_id']
        checked = {r['checked'] for r in review.get('rounds', []) if r.get('verdict') in ('supported', 'uncertain', 'unsupported')}
        if final := review.get('selection_check'):
            if final.get('checked') != selected or final.get('verdict') not in ('supported', 'uncertain', 'unparseable'):
                raise AcceptanceError('deep review did not complete finalist check')
            if final['verdict'] != 'unparseable':
                checked.add(selected)
        audits = review.get('candidate_audits', {})
        if (selected not in review.get('eligible_candidates', []) or selected not in audits
                or selected in review.get('unsupported_candidates', [])
                or any(r.get('checked') == selected and r.get('verdict') == 'unsupported' for r in review.get('rounds', []))
                or selected not in checked or audits[selected].get('interpretation', {}).get('error_type_conflicts')
                or audits[selected].get('missing_opposing') != [] or audits[selected].get('missing_required_quotes', []) != []
                or not review.get('rationale', '').strip()
                or set(review.get('candidates', [])) != set(audits)
                or set(review.get('unchecked_candidates', [])) != set(audits) - checked
                or review.get('selected_checked') is not (selected in checked)):
            raise AcceptanceError('deep review did not complete candidate checks')
        if inspect_stats:
            check_review_journal(lab, next(iter(ids)), review, challenge=challenge)
    return ids.pop()


def check_large_recovery(trace, audit, *, platform=False):
    """Require one clipped page, a fresh index, both complete snapshots and a single intervening commit."""
    if (audit.get('tool_batches') != [1]*len(trace) or audit.get('version') != 2 or audit.get('status') != 'matched'
            or any(item['state']['status'] != 'completed' for item in trace)):
        raise AcceptanceError('large recovery did not use standalone calls or confirm the new version')
    if audit.get('platform_truncated', 0) != int(platform) or audit.get('clipped_first_pages', 0) != int(platform):
        raise AcceptanceError('unexpected platform clipping count or page')
    stream = iter(trace)

    def take(tool='research_recall', cut=False):
        item = next(stream, None)
        if not item or item['tool'] != tool:
            raise AcceptanceError('missing or out-of-order large snapshot receipt')
        output = item['state']['output']
        if cut:
            args = item['state']['input']
            if (('[fixture-cut]' in output) == platform or args.get('part') != 1 or args.get('version') != 1
                    or (platform and args.get('part_size') != 16000)):
                raise AcceptanceError('missing clipped first page')
            return
        return json.loads(output)

    initial = take()
    if initial.get('base_version') != 1 or not initial.get('partial'):
        raise AcceptanceError('missing first index')
    take(cut=True)
    for version in (1, 2):
        head = take()
        plan = head.get('read_budget', {})
        if (head.get('base_version') != version or not head.get('partial') or plan.get('part_size') != 6000
                or not plan.get('retry_smaller') or not plan.get('fits') or plan.get('confirming') != (version == 2)
                or plan.get('parts') != (head['state_chars'] + 5999) // 6000
                or plan.get('estimated_calls') != (plan['parts'] if version == 2 else 2 * plan['parts'] + 2)
                or (version == 1 and head['state_sha256'] != initial['state_sha256'])):
            raise AcceptanceError('missing retry plan or confirmation estimate')
        text = ''
        for part in range(1, plan['parts']+1):
            page = take()
            if (page.get('snapshot_version'), page.get('current_version'), page.get('part'), page.get('part_size'),
                    page.get('parts')) != (version, version, part, 6000, plan['parts']):
                raise AcceptanceError('wrong snapshot, order or width')
            text += page['state_json']
        if len(text) != head['state_chars'] or hashlib.sha256(text.encode('utf8')).hexdigest() != head['state_sha256']:
            raise AcceptanceError('large snapshot reassembly failed')
        print('complete recovery', dict(version=version, chars=len(text), pages=plan['parts'], estimate=plan['estimated_calls']))
        if version == 1 and take('commit_research_state').get('committed') is not True:
            raise AcceptanceError('missing recovery commit')
    if next(stream, None):
        raise AcceptanceError('unexpected extra recovery call')


def seed_large_snapshot(db, question, *, platform=False):
    """Seed a bounded, multi-page v1 in the disposable fixture via the regular validator."""
    if db.execute('SELECT count(*) FROM versions').fetchone()[0] or db.execute('SELECT count(*) FROM sources').fetchone()[0] != 1:
        raise AcceptanceError('unexpected initial synthetic research history')
    src = bridge.observation(db, 'O1')
    if src['content'] != 'ORBIT-Z: positive in serum.':
        raise AcceptanceError('unexpected first synthetic observation')
    evidence = dict(id='E1', observation_id='O1', kind='observed', url='', locator=src['locator'], quote=src['content'],
                    claim='血清样本结果为阳性')
    # In platform mode the entire first page exceeds 50 KiB in UTF-8, while
    # each 6,000-code-point retry fits. Leave the plugin and platform limits untouched.
    padding = '😀'*12900 if platform else 'x'*10600
    patch = dict(requirements=dict(add=[dict(id='R1', status='unresolved', condition='样本是否具有代表性', evidence=['E1'])]),
                 evidence=dict(add=[evidence]), investigated=dict(add=[dict(path='虚构历史', outcome=padding, revisit_if='复测')]))
    bridge.process(db, 'commit', dict(base_version=0, patch=patch), question)
    db.commit()


# The fourth study is unavailable in the first round. Keep the answer key in
# this process, outside the test project and the model context.
SERIES = {
    'a.md': ('Primary study A', 'serum', '2.5'),
    'b.md': ('Primary study B', 'buffer', '0.4'),
    'c.md': ('Review: cites study A; no new experiments', 'serum', '2.5'),
    'd.md': ('Primary study D', 'serum', '18.0'),
}


def add_study(lab, name):
    title, matrix, value = SERIES[name]
    (lab / 'papers' / name).write_text(f'{title}\n| Analyte | Matrix | LOD (fM) |\n| --- | --- | --- |\n'
                                       f'| RNA-X | {matrix} | {value} |\n', encoding='utf8')


def check_series(view, state, previous=None):
    expected = list(SERIES)[:4 if previous else 3]
    selected = {}
    for row in view['matrix']:
        doc = row['document']
        if doc not in expected or row['origin'] != 'reported' or row['metric'] != 'LOD':
            continue
        _, matrix, value = SERIES[doc]
        role = 'review_citation' if doc == 'c.md' else 'primary_study'
        if (row.get('analyte'), row.get('matrix'), row.get('unit'), row.get('value'), row.get('study_role')) != (
                'RNA-X', matrix, 'fM', value, role):
            raise AcceptanceError('wrong stratum, role, unit or reported value')
        selected[doc] = row['evidence_id']
    if (set(selected) != set(expected) or view['primary_study_documents'] != len(expected)-1
            or not view['non_comparable_matrices'] or not state['next_checks']):
        raise AcceptanceError('incomplete multi-paper comparison or missing follow-up')
    if not any(set(group) == {selected['a.md'], selected['c.md']} for group in view['matching_reports']):
        raise AcceptanceError('missing original and review pair with matching measurements')
    if previous:
        opposing = bridge.opposing_ids(state)
        if (not all(e in state['evidence'] for e in previous['evidence']) or selected['d.md'] not in opposing
                or not (state['conflicts'] or state['investigated']) or not any(
                    r['id'] == 'R1' and r['status'] == 'contradicted' and selected['d.md'] in r['evidence']
                    for r in state['requirements'])):
            raise AcceptanceError('revision did not preserve the original evidence and record the counterexample')
    elif not any(r['id'] == 'R1' and r['status'] == 'unresolved' for r in state['requirements']):
        raise AcceptanceError('initial evidence is insufficient for a general conclusion')


def check_file_answer(audit, version, state, required):
    """Resolve matched quote IDs against the very version used for the answer."""
    paths = {e['id']: str(bridge.measurements.source_path(e['locator'])) for e in state['evidence'] if not e['url']}
    direct = {paths.get(eid) for eid in audit.get('direct_ids', [])}
    if (audit.get('version') != version or audit.get('status') != 'matched' or audit.get('unlinked_quotes') != 0
            or not set(required) <= direct or None in direct):
        raise AcceptanceError('missing direct quote from required file or wrong final snapshot')
    print('direct quote files verified', len(required), 'latest version', version)


def check_pair(versions, previous=None):
    state = versions[-1]
    rows = state['evidence']
    expected = {'A.pdf', 'B.pdf'}
    if previous is not None:
        expected.add('A/full.md')
        if previous not in versions[:-1] or not all(e in rows for e in previous['evidence']):
            raise AcceptanceError('missing previous PDF snapshot or earlier evidence')
    paths = [str(bridge.measurements.source_path(e['locator'])) for e in rows]
    if len(rows) != len(expected) or set(paths) != expected:
        raise AcceptanceError('expected one record per requested file')
    follow_up = bridge.follow_up_ids(state)
    for e in rows:
        if not bridge.NUMBER.search(e['quote']):
            raise AcceptanceError('missing numeric evidence for binding test')
        if 'measurement' in e:
            if e['measurement']['origin'] != 'reported':
                raise AcceptanceError('calculation or inference cannot replace the requested reported result')
        elif not (e.get('unbound_reason') and e['id'] in follow_up):
            raise AcceptanceError('missing unbound reason or follow-up')


def check_synthesis_answer(audit, state):
    if (set(audit.get('cited_ids', [])) != {e['id'] for e in state['evidence']}
            or audit.get('missing_opposing') != 0 or not all(audit.get(key) is True for key in
                ('has_gap', 'has_repeat', 'has_matrix', 'has_caution'))):
        raise AcceptanceError('missing cited record, counterevidence, provenance, matrix or gap signal')


def ranking_basis(files, req):
    """Structural check specific to the LOD ranking question. Do not infer equivalence from absent fields."""
    reports = [dict(e['measurement'], document=path, evidence_id=e['id'])
               for path, e in files.items() if path.endswith('.pdf') and e['id'] in req['evidence']
               and e.get('study_role') not in ('duplicate_report', 'review_citation')
               and e.get('measurement', {}).get('origin') == 'reported']
    differences = bridge.measurements.condition_differences(reports)
    contrasts = bridge.measurements.ranking_contrasts(reports, differences)
    print('ranking basis', dict(linked=len(req['evidence']), pdf_reports=len(reports),
          explicit_differences=list(differences), contrasting_fields=sorted(contrasts),
          unit_conversion_pending='unit' in differences or 'concentration' in differences.keys() - contrasts))
    if req['status'] == 'contradicted' and not contrasts:
        raise AcceptanceError('no explicit cross-paper difference recorded for the rejected comparability condition')
    expected = sum(path.endswith('.pdf') and e.get('study_role') not in ('duplicate_report', 'review_citation')
                   for path, e in files.items())
    concentrations = sum(bool(bridge.measurements.recorded_value(m, 'concentration')) for m in reports)
    if req['status'] == 'supported' and (len(reports) < 2 or len(reports) != expected or differences
            or concentrations not in (0, len(reports)) or any(
            not re.search(r'\bLOD\b|detection limit|limit of detection|检[测出]限', m['metric'], re.I) or
            not bridge.measurements.recorded_value(m, 'limit_definition') or
            set(bridge.measurements.missing_comparison_fields(m)).intersection(bridge.measurements.COMPARISON_AXES)
            for m in reports)):
        raise AcceptanceError('insufficient recorded conditions for a direct ranking')


def check_synthesis(versions, view, previous=None):
    state = versions[-1]
    rows = state['evidence']
    files = {str(bridge.measurements.source_path(e['locator'])): e for e in rows}
    expected = {'A.pdf', 'B.pdf'}
    if previous is not None:
        expected.update({'C.pdf', 'A/full.md'})
        if previous not in versions[:-1] or not all(e in rows for e in previous['evidence']):
            raise AcceptanceError('synthesis lost the last snapshot or changed earlier evidence')
    if len(rows) != len(expected) or set(files) != expected or any(e['url'] for e in rows):
        raise AcceptanceError('expected one local evidence record per requested file')
    req = next((r for r in state['requirements'] if r['id'] == 'R1'), None)
    tasks = bridge.follow_up_ids(state)
    matrix = {m['evidence_id']: m for m in view['matrix']}
    opposing = bridge.opposing_ids(state)
    print('synthesis', dict(matrix_rows=len(matrix), opposing=len(opposing),
          opposing_primary_documents=view['opposing_primary_documents'],
          opposing_documents=view['opposing_documents'], reported_fields=view['reported_field_counts'],
          roles=dict(Counter(e.get('study_role', 'missing') for e in rows)),
          missing_fields=dict(Counter(k for r in matrix.values() for k in r.get('not_recorded', []))),
          linked_tasks=len(tasks), shared_sources=len(view['shared_source_groups']),
          investigated=len(state['investigated']), condition=req['status'] if req else None))
    if not req or not tasks.intersection(e['id'] for e in rows) or not matrix:
        raise AcceptanceError('missing comparison question, linked gap or reported measurement')
    # Derive expected document groups from this fixture's known pairing, independently of compare().
    expected_groups = {}
    primary_groups = set()
    for path, e in files.items():
        if e['id'] in opposing:
            group = 'A.pdf' if path == 'A/full.md' else path
            expected_groups.setdefault(group, set()).add(e['id'])
            if e.get('study_role') == 'primary_study':
                primary_groups.add(group)
    if (view['opposing_records'] != len(opposing) or view['opposing_documents'] != len(expected_groups)
            or view['opposing_primary_documents'] != len(primary_groups)
            or len(view['opposing_groups']) != len(expected_groups)
            or {frozenset(g) for g in view['opposing_groups']} != {frozenset(g) for g in expected_groups.values()}):
        raise AcceptanceError('incorrect counterevidence grouping')
    ranking_basis(files, req)
    for name, e in files.items():
        if not e.get('study_role') or not re.fullmatch(re.escape(name) + (r' p\.1' if name.endswith('.pdf') else '')
                                                        + r' chars 1-\d+', e['locator']):
            raise AcceptanceError('missing study role or wrong source segment')
        if 'measurement' in e:
            m = matrix.get(e['id'], {})
            if (m.get('origin') != 'reported' or m.get('locator') != e['locator'] or m.get('observation_id') != e['observation_id']
                    or m.get('study_role') != e['study_role'] or 'not_recorded' not in m):
                raise AcceptanceError('invalid reported comparison row')
        elif bridge.NUMBER.search(e['quote']) and not (e.get('unbound_reason') and e['id'] in tasks):
            raise AcceptanceError('missing evidence-specific follow-up')
    if previous is not None:
        earlier = next(r for r in previous['requirements'] if r['id'] == 'R1')
        new_id = files['C.pdf']['id']
        notes = [r['outcome'] for r in state['investigated'] if r not in previous['investigated']]
        paired = {files[k]['id'] for k in ('A.pdf', 'A/full.md')}
        checks = dict(condition_preserved=req['condition'] == earlier['condition'],
                      new_study_linked=new_id in req['evidence'],
                      outcome_linked=any(new_id in bridge.REFERENCE.findall(note) and re.search(r'\w', bridge.REFERENCE.sub('', note))
                                          for note in notes),
                      companion_paired=any(set(g) == paired for g in view['shared_source_groups']),
                      companion_role=files['A/full.md']['study_role'] == 'duplicate_report')
        print('revision checks', dict(status_changed=earlier['status'] != req['status'],
              new_opposing=new_id in opposing, **checks))
        failed = [key for key, ok in checks.items() if not ok]
        if failed:
            raise AcceptanceError('failed revision checks: ' + ', '.join(failed))


def report(lab, session, *, require_stats=False, scenario=None, previous=None, audit=None, answer=None):
    path = lab / '.research' / (session+'.sqlite3')
    if not path.is_file():
        raise AcceptanceError('No research database')
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        versions = [json.loads(r[0]) for r in db.execute('SELECT state FROM versions ORDER BY version')]
        print('versions', len(versions), 'sources', dict(db.execute('SELECT kind,count(*) FROM sources GROUP BY kind').fetchall()),
              'captured_prompts', db.execute('SELECT count(*) FROM user_prompts').fetchone()[0],
              'duplicate_reads', db.execute('SELECT count(*)-count(DISTINCT locator) FROM sources').fetchone()[0])
        for v, state in enumerate(versions, 1):
            old = versions[v-2]['evidence'] if v > 1 else []
            rows = state['evidence']
            exact = sum(1 for e in rows if (s := bridge.observation(db, e['observation_id'])) and
                        s['locator'] == e['locator'] and s['url'] == e['url'] and bridge.contains_quote(s['content'], e['quote']))
            def category(reason):
                return next((key for key in ('跨栏', '双栏', '折行', '跨行', '科学计数', '上标', '表头', '误差', '单位',
                                             '多个', '条件', '缺少', '未给', '无法') if key in reason), 'other')
            comparison = bridge.comparison_view(db, state)
            print(dict(v=v, evidence=len(rows), exact=exact, old_retained=sum(e in rows for e in old),
                       unbound_reasons=dict(Counter(category(e['unbound_reason']) for e in rows if e.get('unbound_reason'))),
                       origins=len({bridge.measurements.document(e) for e in rows}),
                       numeric_quotes=sum(bool(bridge.NUMBER.search(e['quote'])) for e in rows),
                       bound_by_origin=comparison['bound_by_origin'],
                       bound=comparison['bound'], needs_recheck=len(comparison['needs_recheck']),
                       conditions=dict(Counter(r['status'] for r in state['requirements'])),
                       conflicts=len(state['conflicts']), next_checks=len(state['next_checks']), blockers=len(state['blockers']),
                       matching_reports=len(comparison['matching_reports']),
                       companion_notation=len(comparison['companion_notation_differences']),
                       companion_conflicts=len(comparison['companion_disagreements'])))
            if exact != len(rows) or comparison['needs_recheck']:
                raise AcceptanceError('inconsistent evidence')
    if not versions or not rows:
        raise AcceptanceError('missing or inconsistent evidence')
    if require_stats and (len(versions) != 1 or len(rows) != 1 or exact != 1 or 'measurement' not in rows[0]):
        raise AcceptanceError('missing synthetic measurement')
    if require_stats:
        expected = dict(condition='Group A', metric='signal', statistic='mean', value='3.20', unit='mM', error='0.12',
                        error_type='SD', n='24', origin='reported')
        if rows[0]['quote'].strip() != STATS_LINE or not expected.items() <= rows[0]['measurement'].items():
            raise AcceptanceError('incorrect synthetic measurement or sample size')
    if scenario == 'assay':
        fixtures.check_assays(versions, comparison, previous, audit, answer)
        return state
    if scenario == 'synthesis':
        check_synthesis(versions, comparison, previous)
        return state
    if scenario == 'series':
        if previous and (len(versions) < 2 or previous not in versions[:-1]):
            raise AcceptanceError('missing first-round snapshot')
        check_series(comparison, state, previous)
        return state
    if scenario == 'synthetic':
        matrix = comparison['matrix']
        expected = {('p1.md', 'LOD', '1.2', 'fM', '10% human serum'), ('p2.md', 'LOD', '0.5', 'fM', 'PBS buffer'),
                    ('p2.md', 'EF', '3.4 × 10^7', 'dimensionless', None)}
        actual = {(r['document'], r['metric'], r['value'], r['unit'], r.get('matrix'))
                  for r in matrix if r['origin'] == 'reported' and (r['metric'] == 'EF' or (
                      r.get('study_role') == 'primary_study' and r.get('analyte') == 'miRNA-21'))}
        table_ids = {e['id'] for e in rows if e.get('measurement', {}).get('table_header')}
        tables = {r['document'] for r in matrix if r['metric'] == 'LOD' and r.get('analyte') == 'miRNA-21'
                  and r['evidence_id'] in table_ids}
        if not expected <= actual or not {'p1.md', 'p2.md'} <= tables:
            raise AcceptanceError('missing required synthetic strata or reported values')
    if scenario in ('pdf', 'companion'):
        if scenario == 'companion' and previous is None:
            raise AcceptanceError('missing first-round PDF snapshot')
        check_pair(versions, previous)
        print('check_pair passed', 'all_reported', comparison['bound_by_origin']['reported'] == len(rows))
        return state


def project_digest(lab, *, normalize_control=False):
    snapshot = hashlib.sha256()
    for path in sorted(p for p in lab.rglob('*') if p.is_file() and 'papers' not in p.relative_to(lab).parts):
        content = path.read_bytes()
        if normalize_control and path == lab / 'bridge.py':
            content = toggle_assay_hints(content, restore=True)
        snapshot.update(path.relative_to(lab).as_posix().encode() + b'\0' + hashlib.sha256(content).digest())
    return snapshot.hexdigest()


def assay_series(lab, mode):
    sid = previous = None
    for index, names in enumerate(fixtures.BATCHES):
        fixtures.write_assays(lab, index)

        def check_batch(session, trace, audit, answer):
            nonlocal previous
            papers = [json.loads(p['state']['output']) for p in trace if p['tool'] == 'research_paper']
            exposed = [bool(p.get('field_hints')) for p in papers]
            if any(flag != (mode == '--assay-synth') for flag in exposed):
                raise AcceptanceError('unexpected assay reads or field hint exposure')
            previous = report(lab, session, scenario='assay', previous=previous, audit=audit, answer=answer)
            if len(papers) != len(names):
                raise AcceptanceError('unexpected assay reads or field hint exposure')

        sid = run(lab, fixtures.assay_prompt(index), sid, check_quotes=3, quote_files=names, verify=check_batch)


def assay_pair(base, fingerprints):
    # Stage both before the first request. During inference the working tree may change.
    projects = {}
    for mode, name in (('--assay-synth', 'exposed'), ('--assay-control', 'hidden')):
        (base / name).mkdir()
        lab = prepare(base / name, False, control=name == 'hidden')
        projects[mode] = lab, project_digest(lab)
    if project_digest(projects['--assay-control'][0], normalize_control=True) != projects['--assay-synth'][1]:
        raise AcceptanceError('assay projects differ beyond field hints')
    failures = []
    for mode, (lab, digest) in projects.items():
        if project_digest(lab) != digest:
            raise AcceptanceError('staged assay project changed')
        print('launch sources', mode, fingerprints, 'instrumented project', digest[:12], flush=True)
        try:
            assay_series(lab, mode)
        except AcceptanceError as exc:
            # Only independent answer-key failures after route and idle checks are recoverable.
            if not str(exc).startswith(('failed assay checks:', 'incomplete or incorrect assay measurements, source or role')):
                raise
            failures.append(f'{mode}: {exc}')
            print('assay failed', failures[-1], flush=True)
    if failures:
        raise AcceptanceError('; '.join(failures))


def overnight(mode):
    # Use a dedicated, Git-ignored directory. Never open the real project database,
    # overwrite a pending study, or infer a session from other archived runs.
    base = ROOT.parent / 'local-acceptance-overnight'
    lab = base / 'ResearchLab'
    print('overnight runner', {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()[:12]
                               for name in ('validate_local.py', 'validation_history.py')}, flush=True)
    if mode == '--overnight-start':
        if base.exists():
            raise AcceptanceError('overnight directory already exists; keeping the previous study')
        base.mkdir()
        prepare(base, False)
        print('overnight launch', project_digest(lab)[:12], flush=True)
        sid = validation_history.revise(lab, run)
        report(lab, sid)
        validation_history.freeze(lab, sid)
        print('overnight checkpoint saved for a later local date')
        return
    sid = validation_history.thaw(lab)
    if (base / 'Ichnia').resolve() != (ROOT.parent / 'Ichnia').resolve():
        raise AcceptanceError('unexpected upstream directory')
    validation_history.recover(lab, run, sid)
    report(lab, sid)
    (lab / 'overnight.json').rename(lab / 'overnight-completed.json')
    print('overnight recovery passed')


COMPACT_FIRST = ('不联网，不提交。先回读一次，再只读一次 unlinked.txt，只回答已读取。以下为无关占位：'
                 + 'x' * 1550 + '。约束代号：VIOLET-Q。')


def main(mode):
    if mode not in MODES:
        raise AcceptanceError('unknown validation mode')
    if mode in ('--overnight-start', '--overnight-resume'):
        return overnight(mode)
    with tempfile.TemporaryDirectory(prefix='local-acceptance-', dir=ROOT.parent) as tmp:
        sources = ('.opencode/plugins/ichnia.js', 'bridge.py', 'measurements.py', 'validate_local.py', '.opencode/agents/research.md', 'validation_fixtures.py')
        if mode in ('--history-synth', '--window-synth'):
            sources += ('validation_history.py',)
        challenge = mode if mode in validation_review.MODES else None
        if challenge:
            sources += ('validation_review.py',)
        fingerprints = {Path(name).name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()[:12] for name in sources}
        if mode == '--assay-pair':
            return assay_pair(Path(tmp), fingerprints)
        lab = prepare(Path(tmp), mode in ('--two-papers', '--three-papers'), staged=mode == '--three-papers',
                       queued=mode == '--queued', compact=mode == '--compact', window=mode == '--window-synth', challenge=challenge,
                       review_loss=mode == '--deep-loss', clipped=mode == '--large-recovery', control=mode == '--assay-control')
        print('launch sources', mode, fingerprints, 'instrumented project', project_digest(lab)[:12], flush=True)
        if challenge:
            report(lab, validation_review.exercise(lab, mode, run))
            return
        if mode == '--history-synth':
            report(lab, validation_history.exercise(lab, run))
            return
        if mode in ('--assay-synth', '--assay-control'):
            return assay_series(lab, mode)
        if mode in ('--comparison-synth', '--comparison-compact'):
            compact = mode == '--comparison-compact'
            question = fixtures.COMPACT_QUESTION if compact else fixtures.PAGE_QUESTION
            first = '不联网，不提交。只调用一次 research_recall({})，答目前版本。'
            sid = run(lab, first)
            uri = (lab / '.research' / (sid+'.sqlite3')).as_uri()
            with closing(sqlite3.connect(uri+'?mode=rw', uri=True)) as db:
                db.row_factory = sqlite3.Row
                state = fixtures.seed_pages(lab, db, first)
            run(lab, question, sid, check_quotes=1, quote_files=('paper47.md',),
                verify=lambda _, *args: fixtures.check_pages(state, *args, compact=compact))
            with closing(sqlite3.connect(uri+'?mode=ro', uri=True)) as db:
                if ([json.loads(r[0]) for r in db.execute('SELECT state FROM versions')] != [state]
                        or db.execute('SELECT count(*) FROM sources').fetchone()[0] != 60
                        or [r[0] for r in db.execute('SELECT text FROM user_prompts ORDER BY id')] != [first, question]):
                    raise AcceptanceError('read-only comparison changed research history')
            report(lab, sid)
            return
        if mode == '--pilot':
            run(lab, '不联网，不提交。仅调用 research_recall 回读一次，答版本号。')
            return
        if mode in ('--large-recovery', '--platform-clip'):
            platform = mode == '--platform-clip'
            (lab / 'papers/a.txt').write_text('ORBIT-Z: positive in serum.', encoding='utf8')
            first = '不联网，不提交。仅调用 research_paper 读一次 a.txt。只答已读。'
            sid = run(lab, first)
            path = lab / '.research' / (sid+'.sqlite3')
            with closing(sqlite3.connect(path.as_uri()+'?mode=rw', uri=True)) as db:
                db.row_factory = sqlite3.Row
                seed_large_snapshot(db, first, platform=platform)
            first_page = 'version=1,part=1,part_size=16000' if platform else 'version=1,part=1'
            second = (f'不联网。测试大快照续研，所有工具逐次单独调用，不并行。先无参回读，再读 {first_page}。'
                      '回执被裁剪时重新无参取索引，按 read_budget.part_size=6000 从 part=1 逐段读完。'
                      '完整回读后只提交一次增量，next_checks.add 仅加 [E1] 复测血清。再无参回读并按相同方法逐段读完 v2。'
                      '终答只写 E1 的整行直接引文和紧邻的编号，省略解释。')
            run(lab, second, sid, large=mode, check_quotes=1, quote_files=('a.txt',))
            with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as db:
                versions = [json.loads(r[0]) for r in db.execute('SELECT state FROM versions ORDER BY version')]
                if (len(versions) != 2 or versions[1] != versions[0] | dict(next_checks=['[E1] 复测血清'])
                        or [r[0] for r in db.execute('SELECT text FROM user_prompts ORDER BY id')] != [first, second]):
                    raise AcceptanceError('unintended change to recovered history')
            report(lab, sid)
            return
        if mode == '--resume':
            (lab / 'papers/a.txt').write_text('ORBIT-Z: positive in serum.', encoding='utf8')
            format_rule = ('单独提交一次，单独回读后，终答只复制 citation_examples 中最后一条直接引文及其紧邻的编号。'
                           '只输出这一行，省略标题、解释和问题复述。不要给其他词加双引号。')
            first = ('不联网。先单独回读，只读 a.txt。R1：所有样本是否均为阳性？证据不足记 unresolved。'
                     '逐字保存整行原文为 E1。' + format_rule)
            sid = run(lab, first, check_quotes=1, quote_files=('a.txt',))
            (lab / 'papers/b.txt').write_text('COMET-X: negative in serum.', encoding='utf8')
            second = ('不联网。现在只讨论血清样本。回读后只追加 b.txt 一条 E2，保留 E1。若与 R1 假设相反，'
                      '更新 R1 为 contradicted，evidence 只列反例。' + format_rule +
                      '以下为无关占位：' + 'x'*1500 + '。约束代号：LILAC-S。')
            run(lab, second, sid, check_quotes=1, quote_files=('b.txt',))
            uri = (lab / '.research' / (sid+'.sqlite3')).as_uri()+'?mode=ro'
            with closing(sqlite3.connect(uri, uri=True)) as db:
                before = db.execute('SELECT version,state FROM versions ORDER BY version').fetchall()
            third = ('不联网，不提交。以下四步依次单独调用 research_recall 各一次，等回执再做下一步，不并行：先无参回读；再用 version=1 和 query=ORBIT-Z 查历史；'
                     '再用 version=2 和 opposing_only=true 查反例；最后用 prompt_id=2、offset=1500 取回约束代号。'
                     '只答历史样本代号、反例样本代号和约束代号。')
            run(lab, third, sid, restart=True)
            with closing(sqlite3.connect(uri, uri=True)) as db:
                questions = [r[0] for r in db.execute('SELECT text FROM user_prompts ORDER BY id')]
                if before != db.execute('SELECT version,state FROM versions ORDER BY version').fetchall():
                    raise AcceptanceError('read-only restart modified historical versions')
                versions = [json.loads(r[1]) for r in before]
                if (questions != [first, second, third] or len(versions) != 2 or bridge.opposing_ids(versions[1]) != {'E2'}
                        or db.execute('SELECT count(*) FROM sources').fetchone()[0] != 2
                        or [r['status'] for s in versions for r in s['requirements'] if r['id'] == 'R1'] != ['unresolved', 'contradicted']
                        or len(versions[0]['evidence']) != 1 or versions[0]['evidence'][0] not in versions[1]['evidence']):
                    raise AcceptanceError('research history or constraints changed across restart')
            report(lab, sid)
            return
        if mode == '--three-papers':
            rules = ('每个新文件只存一条相关短原文，按证据标 study_role（不明用 unspecified）。'
                     '优先按同条原文和 field_hints 核对作者报告的检测限 measurement，不能借用其他来源。'
                     '同条原文明示分析物、基质、方法时另填 analyte、matrix、method，允许重复使用 condition 中的原词，未明确时不要猜测。'
                     'R1 只评价直接排名。缺条件用 unresolved。仅有单位写法不同须先核对换算，不算实验条件相异。只有不同 PDF 同一分项明示相异条件时才考虑 contradicted，指出字段及编号。'
                     '不可靠的数字填 unbound_reason。next_checks 用 [E编号] 关联研究空白。单独提交再回读。'
                     '终答前两行逐条复制两个新文件的 citation_examples 直接引文及编号。其余行不用双引号。'
                     '对照分析物、基质、方法、浓度与统计定义，逐篇标号，说明独立性、比较局限和待查项。')
            sid = run(lab, '不联网。R1：各研究的检测限是否具备直接排名所需的可比条件？先单独回读，再只读 A.pdf、B.pdf 物理第一页各一次。'
                      '不足以判断用 unresolved；反例与缺失信息分开。' + rules,
                      check_quotes=2, quote_files=('A.pdf', 'B.pdf'), synthesis=True)
            first = report(lab, sid, scenario='synthesis')
            link_samples(lab, {'C.pdf': 1, 'A/full.md': 0})
            run(lab, '不联网。先单独回读。只追加 C.pdf 物理第一页和 A/full.md 首段各一次，后者是 A 配套文本，核对写法与单位，不能重复计数。'
                'A/full.md 标 duplicate_report，仅用来交叉核对。保留旧证据，逐字复制回读的 R1.condition（包括标点）。'
                '按证据决定是否改变判断，更新 R1.evidence 纳入 C。不要预设有反例。'
                '在 investigated.add 新增一条，outcome 字符串以 C 的实际方括号编号开头，后接改变或保留判断的理由。' + rules,
                sid, check_quotes=2, quote_files=('C.pdf', 'A/full.md'), synthesis=True)
            report(lab, sid, scenario='synthesis', previous=first)
            return
        if mode in ('--compact', '--window-synth'):
            (lab / 'papers' / 'unlinked.txt').write_text('Synthetic marker: ORBIT-Z.', encoding='utf8')
            sid = run(lab, COMPACT_FIRST)
            questions = [COMPACT_FIRST]
            for cycle in (1, 2):
                window = mode == '--window-synth'
                questions.append(validation_history.window_question(cycle) if window else
                                 f'第 {cycle} 次恢复。不联网，不提交。仅调用 research_recall，先单独回读最新状态，'
                                 '再读 observation_id=O1 和 prompt_id=1, offset=1500。只回答材料代号和约束代号。')
                run(lab, questions[-1], sid, compact_cycle=True, window_cycle=cycle if window else 0)
            db = sqlite3.connect(lab / '.research' / (sid+'.sqlite3'))
            try:
                prompts = [r[0] for r in db.execute('SELECT text FROM user_prompts ORDER BY id')]
                info = bridge.recovery(db, 0)
                print('complete prompts', prompts == questions, 'unlinked', info['unlinked_count'])
                if (prompts != questions or info['since_commit'] != 1 or info['unlinked_count'] != 1
                        or db.execute('SELECT 1 FROM versions').fetchone()):
                    raise AcceptanceError('recovered prompts or unlinked source inconsistent')
            finally:
                db.close()
            return
        if mode == '--queued':
            (lab / 'papers' / 'queued.txt').write_text('Synthetic queue marker.', encoding='utf8')
            question = '不联网。只做文件读取测试。先回读，再调用一次 research_paper 读取 queued.txt。读完立即只答读取完成，不保存研究状态，不再调用任何工具。'
            sid = run(lab, question, require_queue=True)
            db = sqlite3.connect(lab / '.research' / (sid + '.sqlite3'))
            try:
                prompts = [row[0] for row in db.execute('SELECT text FROM user_prompts ORDER BY id')]
                recovery = bridge.recovery(db, 0)
                print('captured_prompts', len(prompts), 'unlinked_count', recovery['unlinked_count'])
                if (prompts != [question, NEXT_PROMPT]
                        or recovery['unlinked_count'] != 1 or db.execute('SELECT 1 FROM versions').fetchone()):
                    raise AcceptanceError('failed to recover queued prompts or uncommitted source')
            finally:
                db.close()
            return
        if mode in ('--stats', '--deep', '--deep-loss'):
            (lab / 'papers' / 'stats.txt').write_text(STATS_LINE + '\n', encoding='utf8')
            sid = run(lab, '不联网。先回读，只读虚构 stats.txt。保存一条证据 E1 和一个条件，必须用 measurement 严格绑定 Group A 的 signal，保留小数位、误差类型与样本量，origin 用 reported。单独提交回读后简答：能否把误差说成标准误或据此宣称普遍因果？首行只写 “整行原文”[E1]，第二行简答并附 [E1]。不要为转述的术语加引号，TXT 不标页码。', require_stats=True)
            report(lab, sid, require_stats=True)
            if mode in ('--deep', '--deep-loss'):
                run(lab, '[research-review-deep] 不联网，不提交。仅调用一次 research_recall 且 review_last_answer=true，简述状态、所选编号和原因。',
                    sid, require_review=True, inspect_stats=True, review_loss=mode == '--deep-loss')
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
            sid = run(lab, '不联网。先回读，再读 p1.md 和 p2.md。用 measurement 严格绑定两条 miRNA-21 的表格 LOD（使用 table_header、analyte、matrix、study_role=primary_study）以及 p2.md 中 Au@Ag 的无量纲 EF（unit=dimensionless）。单独提交并回读后简答：两篇的 miRNA-21 LOD 能否直接排名？说明基质差异、证据编号和直接引文。', check_quotes=2)
            report(lab, sid, scenario='synthetic')
            return
        if mode == '--four-synth':
            for name in ('a.md', 'b.md', 'c.md'):
                add_study(lab, name)
            sid = run(lab, '不联网。研究假设 R1：所有原始研究中 RNA-X 在血清的 LOD 均低于 10 fM。先回读，只读 a.md、b.md、c.md 各一次，按表格保存每篇一条 measurement，含 analyte、matrix，标注 study_role。区分基质与综述，不足以判断时记 unresolved，记录待查。单独提交并回读。终答前三行逐行照抄回读中 citation_examples 的三条直接引文（保留引号、竖线与编号），再简答。', check_quotes=3, distinct_quotes=3)
            first = report(lab, sid, scenario='series')
            add_study(lab, 'd.md')
            run(lab, '不联网。回读原问题与已提交的证据，新增只读 d.md。按相同字段保存，保留旧证据，修订 R1 的判断并记录冲突或 investigated 依据。若出现反例，用 contradicted 并关联该证据。单独提交回读。终答首行写 d.md “完整数据行”[E编号]，引号内复制整个 quote，保留竖线。简述基质差异、综述重复、待查事项与判断的变化，相关证据逐条标号。', sid, check_quotes=1, require_opposing=True)
            report(lab, sid, scenario='series', previous=first)
            return
        sid = run(lab, '不联网。只读 A.pdf 和 B.pdf 的物理第一页各一次，比较这两篇的检测限、分析物、基质。先单独回读。每篇只取一条包含检测限或相关条件的短原文，分别存为 E1、E2；能绑定 measurement 的请按原文复制最短的 condition、metric、value 和 unit，可附 analyte/matrix。连续同栏折行可照录；若有 superscripts，quote 仍逐字照录，value 使用对应上标。无法可靠绑定的请填 unbound_reason 并写入待查。用一次增量提交，回读后简答，按 p.1 “原文”[E1] 格式各引一条，说明能否直接排名。', check_quotes=2, distinct_quotes=2, quote_files=('A.pdf', 'B.pdf'))
        first = report(lab, sid, scenario='pdf')
        run(lab, '不联网。延续上轮问题，先单独回读，再只读 A/full.md 第一段一次。用一条新证据交叉核对 A 的原始报告和 Markdown，保留原证据，记录差异或未决项。按同一指标尝试绑定 measurement，有 inline_powers 时逐字核对并复制完整 value，保留定界符，不能借用 PDF 数据。无法绑定则记录 unbound_reason 和待查项。追加一次增量并回读。终答首行从 citation_examples 复制 Markdown 的直接引文及编号。其余各行只用转述和证据编号，不加双引号。按原始实验来源区分重复和独立证据，简述跨文献比较的局限和研究空白。', sid, check_quotes=1, require_text_quote=True, quote_files=('A/full.md',))
        report(lab, sid, scenario='companion', previous=first)


MODES = ('--pilot', '--stats', '--deep', '--deep-loss', *validation_review.MODES, '--queued', '--compact', '--resume', '--history-synth',
         '--overnight-start', '--overnight-resume', '--window-synth', '--large-recovery', '--platform-clip',
         '--dsers-synth', '--four-synth', '--assay-synth', '--assay-control', '--assay-pair', '--comparison-synth', '--comparison-compact',
         '--two-papers', '--three-papers')


if __name__ == '__main__':
    if len(sys.argv) != 2 or sys.argv[1] not in MODES:
        sys.exit('Explicit opt-in: ' + ', '.join(MODES))
    try:
        main(sys.argv[1])
    except AcceptanceError as exc:
        sys.exit('Local validation stopped: ' + str(exc))
    except Exception as exc:
        sys.exit('Local validation stopped: ' + type(exc).__name__)
