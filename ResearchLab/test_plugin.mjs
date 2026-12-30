// Exercise the registered hooks and the real uv bridge without opening a user's research database.
import assert from 'node:assert/strict'
import { copyFile, mkdir, mkdtemp, rm, symlink, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { after, before, test } from 'node:test'
import { fileURLToPath, pathToFileURL } from 'node:url'

const hooks = {}
const tools = {}
const transcripts = new Map()
const repairs = []
const responses = []
const model = { providerID: 'fixture', id: 'offline', variant: 'fake' }
let generationModel = model
const packets = []
const fixture = await mkdtemp(join(tmpdir(), 'research-plugin-'))
const root = join(fixture, 'ResearchLab')
const sessionID = 'ses_synthetic'

after(() => rm(fixture, { recursive: true, force: true }))
before(async () => {
  const dir = join(root, '.opencode', 'plugins')
  await mkdir(dir, { recursive: true })
  await mkdir(join(root, 'papers'))
  await writeFile(join(root, 'papers', 'test.md'), '样本 30 人。')
  await symlink(fileURLToPath(new URL('../Ichnia/', import.meta.url)), join(fixture, 'Ichnia'), 'junction')
  for (const file of ['bridge.py', 'measurements.py', 'requirements.txt']) {
    await copyFile(new URL(file, import.meta.url), join(root, file))
  }
  const path = join(dir, 'ichnia.mjs')
  await copyFile(new URL('.opencode/plugins/ichnia.js', import.meta.url), path)
  const plugin = (await import(pathToFileURL(path))).default
  const hook = (name, fn) => { hooks[name] = fn }
  await plugin.setup({
    session: { hook, get: ({ sessionID }) => ({ agent: sessionID === 'ses_build' ? 'build' : 'research', model }),
      synthetic: item => repairs.push(item),
      generate: async ({ sessionID, prompt }) => {
        const event = { sessionID, model: generationModel, agent: 'research', options: {}, system: [{ text: 'old' }],
          messages: [user('old'), user(prompt)], tools: { websearch: {} } }
        await hooks.generate(event)
        assert.deepEqual(event.tools, {})
        assert.equal(event.messages.length, 1)
        assert.equal(event.options.maxTokens, 4096)
        const packet = JSON.parse(event.messages[0].content[0].text)
        packets.push(packet)
        if (responses.length) {
          const next = responses.shift()
          if (next instanceof Error) throw next
          assert.ok(!JSON.stringify(packet).includes('irrelevant_history'))
          return { text: next }
        }
        assert.equal(packet.candidates.C0, '“样本 30 人。”[E1]')
        return { text: JSON.stringify({ verdict: 'supported', candidate_id: 'C0', rationale: '匹配' }) }
      },
      context: ({ sessionID }) => transcripts.get(sessionID) ?? [] },
    tool: { hook, transform: fn => fn({ add: t => { tools[t.name] = t } }) },
    permission: { assert: request => assert.equal(request.agent, 'research') },
  })
})

function context(messages, agent = 'research') {
  const event = { agent, messages, system: [], tools: { ...tools, websearch: {}, question: {}, shell: {} } }
  hooks.context(event)
  return { tools: Object.keys(event.tools).sort(), reminders: event.system.filter(p => p.text.includes('请先单独')).length }
}

const user = text => ({ role: 'user', content: [{ type: 'text', text }] })
const result = (name, value) => ({ role: 'tool', content: [
  { type: 'tool-result', name, result: { type: 'text', value: JSON.stringify(value) } },
] })

test('research tools remain visible across reminders, offline requests and checks restrict tools', () => {
  const regular = ['commit_research_state', 'question', 'research_paper', 'research_recall', 'websearch']
  const recalled = result('research_recall', { base_version: 0, state: null, latest_sources: [] })
  const turn = [user('查公开论文'), recalled]
  assert.deepEqual(context([]), { tools: regular, reminders: 1 })
  assert.deepEqual(context([turn[0]]), { tools: regular, reminders: 1 })
  assert.deepEqual(context(turn), { tools: regular, reminders: 0 })
  assert.deepEqual(context([...turn, result('commit_research_state', { committed: true })]).tools, regular)
  assert.equal(context([...turn, user('续研')]).reminders, 1)
  assert.deepEqual(context([user('[research-check]'), recalled]).tools, ['question', 'research_recall'])
  assert.ok(!context([user('不联网'), recalled]).tools.includes('websearch'))
  assert.deepEqual(context(turn, 'build').tools, ['question', 'shell', 'websearch'])
})

async function run(name, args, id = sessionID) {
  const res = await tools[name].execute(args, { agent: 'research', sessionID: id, messageID: 'current' })
  return JSON.parse(res.content)
}

test('only a completed research search saves individually numbered snippets', async () => {
  const event = { tool: 'websearch', agent: 'build', sessionID: 'ses_web', status: 'completed',
    result: { output: ['a', 'b'].map(content => ({ content, url: `https://example.org/${content}` })) } }
  await hooks['execute.after'](event)
  assert.equal(event.result.content, undefined)
  await hooks['execute.after']({ ...event, agent: 'research' })
  const data = JSON.parse(event.result.content)
  assert.deepEqual(data.snippets.map(s => s.observation_id), ['O1', 'O2'])
  assert.equal(data.full_text, false)
  assert.equal((await run('research_recall', {})).latest_sources.length, 0)
  await assert.rejects(tools.research_recall.execute({}, { agent: 'build', sessionID }))
})

test('checkpoint suspends collection and folds only after successful commit plus recall', () => {
  const sources = Array.from({ length: 6 }, (_, i) => result('research_paper', {
    observation_id: `O${i + 1}`, content: 'x'.repeat(1500),
  }))
  const messages = [user('查找证据'), ...sources]
  assert.ok(!context(messages).tools.includes('research_paper'))
  assert.ok(!context(messages).tools.includes('websearch'))
  const first = () => JSON.parse(sources[0].content[0].result.value)
  messages.push(result('commit_research_state', { committed: false }))
  assert.ok(!context(messages).tools.includes('research_paper'))
  messages.push(result('commit_research_state', { committed: true, base_version: 1 }))
  assert.ok(!context(messages).tools.includes('research_paper'))
  assert.equal(first().content.length, 1500)
  messages.push(result('research_recall', { base_version: 1, state: {} }))
  assert.ok(context(messages).tools.includes('research_paper'))
  assert.deepEqual(first().observation_ids, ['O1'])
  assert.equal(first().folded_at, 1)
})

test('checkpoint limits, recovery and failed batch confirmation', () => {
  const recalled = result('research_recall', { base_version: 0, state: null })
  const six = Array.from({ length: 6 }, () => result('research_paper', { observation_id: 'O1', content: 'x'.repeat(2000) }))
  const steps = [user('离线'), ...six]
  assert.deepEqual(context(steps).tools, ['research_recall'])
  steps.push(recalled)
  assert.deepEqual(context(steps).tools, ['commit_research_state'])
  const error = result('commit_research_state', { committed: false, error: 'wrong quote' })
  assert.deepEqual(context([...steps, error]).tools, ['commit_research_state'])
  assert.deepEqual(context([...steps, error, error, error, error]).tools, ['commit_research_state'])
  assert.deepEqual(context([...steps, ...Array(6).fill(error)]).tools, [])
  assert.deepEqual(context([user('研究'), ...Array(36).fill(recalled)]).tools, [])
  assert.ok(!context([user('不提交'), ...six]).tools.includes('commit_research_state'))
  steps.push(result('commit_research_state', { committed: true, base_version: 1 }))
  const latest = result('research_recall', { base_version: 1, state: {} })
  steps.push({ role: 'tool', content: [...latest.content, ...recalled.content] })
  assert.deepEqual(context(steps).tools, ['research_recall'])
  assert.match(six[0].content[0].result.value, /xxxx/)
  assert.ok(context([...steps, latest]).tools.includes('research_paper'))
  assert.match(six[0].content[0].result.value, /folded_at/)
  const full = { base_version: 1, state: { note: 'x'.repeat(2000) } }
  const earlier = result('research_recall', full)
  const later = result('research_recall', full)
  const other = result('research_recall', { ...full, base_version: 2 })
  context([earlier, user('续研'), later, other])
  assert.match(earlier.content[0].result.value, /duplicate_read/)
  assert.match(later.content[0].result.value, /xxxx/)
  assert.match(other.content[0].result.value, /xxxx/)
  // Large total context (>= 120k chars) with an open source triggers checkpoint before compaction.
  const heavy = [user('a'.repeat(120000)), recalled, result('research_paper', { observation_id: 'O2', content: 'short' })]
  assert.deepEqual(context(heavy).tools, ['commit_research_state'])
})

test('only a completed compaction restores the same research session, without authorizing commits', async () => {
  const id = 'ses_recovery'
  await run('research_paper', { file: 'test.md' }, id)
  const compact = { type: 'compaction', status: 'completed' }
  async function step(sessionID, last) {
    transcripts.set(sessionID, [last])
    const event = { sessionID, messages: [] }
    await hooks['experimental.step'](event)
    return event.messages
  }
  assert.deepEqual(await step('ses_build', compact), [])
  assert.deepEqual(await step(id, { ...compact, status: 'failed' }), [])
  const [index] = await step(id, compact)
  assert.match(index.text, /"since_commit":1/)
  assert.equal(index.metadata.researchResume, 0)
  assert.deepEqual(await step(id, { type: 'synthetic', ...index }), [])
  for (let i = 0; i < 2; i++) {
    const [again] = await step(id, compact)
    assert.match(again.text, /"unlinked_preview":\["O1"\]/)
  }
  assert.ok(!context([user(index.text)]).tools.includes('websearch'))
  assert.equal((await run('commit_research_state', { base_version: 0, patch: {} }, id)).committed, false)
})

test('audit checks actual final text and the version read after commit, never a supplied replacement', async () => {
  const src = await run('research_paper', { file: 'test.md' })
  const ev = { id: 'E1', claim: '人数', kind: 'observed', observation_id: src.observation_id,
    url: '', locator: src.locator, quote: src.content }
  const patch = { evidence: { add: [ev] }, requirements: { add: [
    { id: 'R1', condition: '人数', status: 'supported', evidence: ['E1'] },
  ] } }
  const prompt = { type: 'user' }
  const assistant = (finish, ...content) => ({ type: 'assistant', agent: 'research', model, finish, content })
  const call = (name, data) => ({ type: 'tool', name, state: { status: 'completed',
    content: [{ type: 'text', text: JSON.stringify(data) }] } })
  const initial = call('research_recall', await run('research_recall', {}))
  const submit = () => run('commit_research_state', { base_version: 0, patch })
  transcripts.set(sessionID, [assistant('tool-calls', initial), prompt])
  assert.equal((await submit()).committed, false)
  transcripts.set(sessionID, [prompt, assistant('tool-calls', call('research_recall', src))])
  assert.equal((await submit()).committed, false)
  transcripts.set(sessionID, [prompt, assistant('tool-calls', initial, call('research_paper', src))])
  assert.equal((await submit()).committed, false)
  transcripts.set(sessionID, [prompt, assistant('tool-calls', initial)])
  const invalid = { ...patch, evidence: { add: [{ ...ev, locator: 'wrong' }] } }
  const rejected = await run('commit_research_state', { base_version: 0, patch: invalid })
  assert.equal(rejected.committed, false)
  assert.match(rejected.error, /locator/)
  transcripts.set(sessionID, [prompt, assistant('tool-calls', initial),
    assistant('tool-calls', call('commit_research_state', rejected)),
    { ...assistant('tool-calls', call('commit_research_state', {})), id: 'current' }])
  const receipt = await submit()
  assert.equal(receipt.committed, true)
  assert.match(receipt.next, /research_recall/)
  const state = await run('research_recall', {})
  const commit = call('commit_research_state', receipt)
  const recall = call('research_recall', state)
  const answer = assistant('stop', { type: 'text', text: '“样本 31 人。”[E1]' })
  const check = async messages => {
    transcripts.set(sessionID, [...messages, prompt])
    const data = await run('research_recall', { check_last_answer: true })
    return data.last_answer_check
  }
  assert.equal((await check([])).status, 'unavailable')
  assert.equal((await check([prompt, assistant('tool-calls', commit, recall), answer])).status, 'unavailable')
  const sameVersion = call('research_recall', { snapshot_version: 1, state: {} })
  assert.equal((await check([prompt, assistant('tool-calls', commit),
    assistant('tool-calls', sameVersion), answer])).status, 'unavailable')
  const steps = [prompt, assistant('tool-calls', commit), assistant('tool-calls', recall)]
  const historical = call('research_recall', { snapshot_version: 2, state: {} })
  assert.equal((await check([...steps, assistant('tool-calls', historical), answer])).status, 'unavailable')
  const report = await check([...steps, answer])
  assert.equal(report.status, 'issues')
  assert.equal(report.checked_version, 1)
  assert.equal((await check([...steps, assistant('stop', { type: 'text', text: '“样本 30 人。”[E1]' })])).status, 'matched')
  const extra = assistant('tool-calls', call('research_paper', src))
  assert.equal((await check([...steps, extra, answer])).status, 'uncommitted')
  const truncated = call('research_paper', src)
  truncated.state.content[0].text = '{"observation_id":'
  assert.equal((await check([...steps, assistant('tool-calls', truncated), answer])).status, 'uncommitted')
  const recovered = call('research_recall', { ...state, recovery: { since_commit: 2 } })
  assert.equal((await check([prompt, assistant('tool-calls', recovered), answer])).status, 'uncommitted')
  const idle = async messages => {
    transcripts.set(sessionID, messages)
    await hooks['experimental.idle']({ sessionID })
    return repairs.length
  }
  assert.equal(await idle([...steps, answer]), 1)
  assert.match(repairs[0].text, /不联网/)
  assert.equal(await idle([...steps, answer, { type: 'synthetic', ...repairs[0] }, answer]), 1)
  assert.equal(await idle([prompt, extra, answer]), 2)
  assert.equal(await idle([{ ...prompt, text: '不提交' }, extra, answer]), 2)
  assert.equal(await idle([...steps, assistant('stop', { type: 'text', text: '“样本 30 人。”[E1]' })]), 2)
  transcripts.set(sessionID, [...steps, answer])
  const queued = { sessionID, first: false, messages: [] }
  await hooks['experimental.step'](queued)
  assert.equal(queued.messages[0].metadata.researchCarry, 'issues')
  assert.equal(repairs.length, 2)
  transcripts.get(sessionID).push({ type: 'synthetic', ...queued.messages[0] })
  await hooks['experimental.step'](queued)
  assert.equal(queued.messages.length, 1)
  assert.equal((await check(transcripts.get(sessionID))).status, 'issues')
  transcripts.set(sessionID, [...steps, assistant('stop', { type: 'text', text: '“样本 30 人。”[E1]' })])
  const review = () => run('research_recall', { review_last_answer: true })
  assert.equal((await review()).last_answer_review.status, 'unavailable')
  transcripts.get(sessionID).push({ type: 'user', id: 'review', text: '[research-review]' })
  const reviewed = (await review()).last_answer_review
  assert.equal(reviewed.verdict, 'supported')
  assert.equal(reviewed.selected_text, '“样本 30 人。”[E1]')
  assert.equal((await review()).last_answer_review.status, 'unavailable')
  assert.equal((await run('research_recall', {})).base_version, 1)

  const deep = async (id, replies) => {
    const command = { type: 'user', id, text: '[research-review-deep]' }
    transcripts.set(sessionID, [...steps, assistant('stop', { type: 'text', text: '“样本 30 人。”[E1]' }), command])
    responses.push(...replies)
    const report = (await review()).last_answer_review
    assert.equal(responses.length, 0)
    assert.equal(report.verification_passed, false)
    return report
  }
  const unsure = '{"verdict":"uncertain","rationale":"仍有缺口"}'
  const passes = '{"verdict":"supported","rationale":"样本内支持"}'
  const all = await deep('all', [unsure, '甲 [E1]', 'bad', '乙 [E1]', unsure, '丙 [E1]',
    '{"candidate_id":"C8","rationale":"越界"}', '{"candidate_id":"C2","rationale":"较完整"}'])
  assert.deepEqual(all.candidates, ['C0', 'C1', 'C2', 'C3'])
  assert.equal(all.selected_text, '乙 [E1]')
  assert.equal(all.last_checked_id, 'C2')
  assert.deepEqual(all.unchecked_candidates, ['C3'])
  assert.equal(all.rounds[1].verdict, 'unparseable')
  assert.equal(all.calls, 8)
  assert.equal(all.fallback, false)
  for (const selection of packets.slice(-2)) {
    assert.equal(selection.evidence[0].quote, src.content)
    assert.equal(selection.requirements[0].id, 'R1')
    assert.equal(selection.flags_for, 'C3')
    assert.deepEqual(selection.unchecked_candidates, ['C3'])
    assert.ok(selection.candidate_audits.C0 && selection.candidate_audits.C3)
    assert.equal(selection.rounds.length, 3)
  }
  assert.equal((await review()).last_answer_review.status, 'unavailable')
  const fallback = await deep('fallback', [unsure, '“31 人”[E1]', unsure, '修订 [E1]', unsure, '', 'bad', 'bad'])
  assert.equal(fallback.fallback, true)
  assert.equal(fallback.rounds[0].revision, 'rejected')
  assert.ok(fallback.rounds[0].reject_reason)
  assert.equal(fallback.rounds[2].reject_reason, 'empty')
  assert.equal(fallback.selected_id, 'C2')
  // Interrupted deep review resumes from persisted round checkpoint with the same command ID
  const interrupted = await deep('resume-id', [unsure, '甲 [E1]', new Error('transient disconnect')])
  assert.equal(interrupted.status, 'unavailable')
  const resumed = await deep('resume-id', [unsure, '乙 [E1]', unsure, '丙 [E1]', '{"candidate_id":"C1","rationale":"保留首轮修订"}'])
  assert.equal(resumed.status, 'reviewed')
  assert.equal(resumed.resumed_from_round, 1)
  assert.deepEqual(resumed.candidates, ['C0', 'C1', 'C2', 'C3'])
  assert.equal(resumed.selected_id, 'C1')
  assert.equal((await deep('early', [passes])).calls, 1)
  const failed = await deep('failed', [new Error('model offline')])
  assert.equal(failed.status, 'unavailable')
  assert.equal(failed.selected_id, undefined)
  for (const field of ['variant', 'id', 'providerID']) {
    const other = { ...model, [field]: 'changed' }
    const previous = { ...assistant('stop', { type: 'text', text: '样本 [E1]' }), model: other }
    transcripts.set(sessionID, [...steps, previous, { type: 'user', id: `changed-${field}`, text: '[research-review]' }])
    const blocked = (await review()).last_answer_review
    assert.equal(blocked.status, 'unavailable')
    assert.equal(blocked.calls, 0)
    generationModel = other
    const refused = await deep(`generate-${field}`, [])
    assert.equal(refused.status, 'unavailable')
    assert.equal(refused.selected_id, undefined)
    generationModel = model
  }
  const original = assistant('stop', { type: 'text', text: '原'.repeat(3900) + '[E1]' })
  transcripts.set(sessionID, [...steps, original, { type: 'user', id: 'large', text: '[research-review-deep]' }])
  responses.push(...['甲', '乙', '丙'].flatMap(s => [unsure, s.repeat(3900) + '[E1]']))
  const large = (await review()).last_answer_review
  assert.equal(large.calls, 6)
  assert.equal(large.status, 'unavailable')
  assert.match(large.reason, /预算/)
  assert.equal(large.selected_id, undefined)
  assert.equal(responses.length, 0)
  assert.equal((await run('research_recall', {})).base_version, 1)
})
