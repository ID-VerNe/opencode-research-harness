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
  for (const file of ['bridge.py', 'measurements.py', 'know_layer.py', 'prep_papers.py', 'requirements.txt']) {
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

function context(messages, agent = 'research', system = []) {
  const event = { agent, messages, system: [...system], tools: { ...tools, websearch: {}, question: {}, skill: {}, shell: {} } }
  hooks.context(event)
  return { tools: Object.keys(event.tools).sort(), system: event.system }
}

const user = text => ({ role: 'user', content: [{ type: 'text', text }] })
const result = (name, value) => ({ role: 'tool', content: [
  { type: 'tool-result', name, result: { type: 'text', value: JSON.stringify(value) } },
] })

test('research tools and system prompt stay static across steps and isolate coding/MCP/global instructions', () => {
  const regular = ['commit_research_state', 'question', 'research_know', 'research_paper', 'research_prep', 'research_recall', 'skill', 'websearch']
  const recalled = result('research_recall', { base_version: 0, state: null, latest_sources: [] })
  const turn = [user('查公开论文'), recalled]
  const rawSystem = [
    { type: 'text', text: 'You are an AI agent running in OpenCode, a coding agent harness.\n# Working in codebases\n- style' },
    { type: 'text', text: '<mcp_instructions>\n  <server name="wincontrol">do gui</server>\n</mcp_instructions>' },
    { type: 'text', text: `Instructions from: C:/Users/dev/.config/opencode/AGENTS.md\ncoding rules\n\nInstructions from: ${join(root, 'AGENTS.md')}\nlab rules` },
    { type: 'text', text: "Today's date: Wed Dec 30 2026" },
  ]
  const step1 = context([turn[0]], 'research', rawSystem)
  const step2 = context(turn, 'research', rawSystem)
  const step3 = context([...turn, result('commit_research_state', { committed: true, base_version: 1 })], 'research', rawSystem)
  assert.deepEqual(step1.tools, regular)
  assert.deepEqual(step2.tools, regular)
  assert.deepEqual(step3.tools, regular)
  // KV cache preservation: system prompt is byte-for-byte identical across steps within the turn.
  assert.deepEqual(step1.system, step2.system)
  assert.deepEqual(step2.system, step3.system)
  const sysText = step1.system.map(p => p.text).join('\n')
  assert.match(sysText, /ResearchLab/)
  assert.doesNotMatch(sysText, /coding agent harness|Working in codebases|<mcp_instructions>|coding rules/)
  assert.match(sysText, /lab rules/)
  assert.match(sysText, /Today's date/)
  assert.deepEqual(context([user('[research-check]'), recalled]).tools, ['question', 'research_recall'])
  assert.ok(!context([user('不联网'), recalled]).tools.includes('websearch'))
  const buildCtx = context(turn, 'build', rawSystem)
  assert.deepEqual(buildCtx.tools, ['question', 'shell', 'skill', 'websearch'])
  assert.equal(buildCtx.system.length, rawSystem.length)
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

test('checkpoint gates at execution time without mutating outgoing tools, system, or prior messages', async () => {
  const id = 'ses_gate'
  const sources = Array.from({ length: 6 }, (_, i) => result('research_paper', {
    observation_id: `O${i + 1}`, content: 'x'.repeat(1500),
  }))
  const messages = [user('查找证据'), ...sources]
  const before = sources[0].content[0].result.value
  const c1 = context(messages)
  assert.ok(c1.tools.includes('research_paper'))
  messages.push(result('commit_research_state', { committed: true, base_version: 1 }))
  messages.push(result('research_recall', { base_version: 1, state: {} }))
  const c2 = context(messages)
  assert.deepEqual(c1.tools, c2.tools)
  assert.equal(sources[0].content[0].result.value, before)

  const assistant = (...content) => ({ type: 'assistant', agent: 'research', model, finish: 'tool-calls', content })
  const call = (name, data) => ({ type: 'tool', name, state: { status: 'completed',
    content: [{ type: 'text', text: JSON.stringify(data) }] } })
  const prompt = { type: 'user', text: '离线研究' }
  const sixReads = Array.from({ length: 6 }, (_, i) => assistant(call('research_paper', { observation_id: `O${i + 1}`, content: 'x'.repeat(2000) })))
  transcripts.set(id, [prompt, ...sixReads])
  const blockedNoRecall = await run('research_paper', { file: 'test.md' }, id)
  assert.equal(blockedNoRecall.blocked, true)
  assert.match(blockedNoRecall.error, /research_recall/)

  const recalled = assistant(call('research_recall', { base_version: 0, state: null }))
  transcripts.set(id, [prompt, ...sixReads, recalled])
  const blockedNeedCommit = await run('research_paper', { file: 'test.md' }, id)
  assert.equal(blockedNeedCommit.blocked, true)
  assert.match(blockedNeedCommit.error, /commit_research_state/)

  // Heavy context (>= 120k chars) with open source also blocks new paper read
  transcripts.set(id, [{ type: 'user', text: 'a'.repeat(120000) }, recalled, sixReads[0]])
  assert.equal((await run('research_paper', { file: 'test.md' }, id)).blocked, true)

  // Unconfirmed commit blocks research_paper until standalone research_recall
  transcripts.set(id, [prompt, recalled, assistant(call('commit_research_state', { committed: true, base_version: 1 }))])
  const needConfirm = await run('research_paper', { file: 'test.md' }, id)
  assert.equal(needConfirm.blocked, true)
  assert.match(needConfirm.error, /v1/)

  // No-commit user prompt blocks commit_research_state
  transcripts.set(id, [{ type: 'user', text: '不提交' }, recalled])
  const blockedNoCommit = await run('commit_research_state', { base_version: 0, patch: {} }, id)
  assert.equal(blockedNoCommit.blocked, true)
  assert.equal(blockedNoCommit.committed, false)

  // 6 rejected commits exhaust budget
  const errCall = assistant(call('commit_research_state', { committed: false, error: 'wrong quote' }))
  transcripts.set(id, [prompt, recalled, ...Array(6).fill(errCall)])
  const exhausted = await run('commit_research_state', { base_version: 0, patch: {} }, id)
  assert.equal(exhausted.blocked, true)
  assert.match(exhausted.error, /预算耗尽/)

  // research_know sync -> search -> read_anchor produces an observation_id usable for commit
  transcripts.set(id, [prompt])
  const synced = await run('research_know', { action: 'sync' }, id)
  assert.equal(synced.synced, true)
  assert.ok(synced.total_papers >= 1)
  const found = await run('research_know', { action: 'search', query: '样本' }, id)
  assert.equal(found.ready, true)
  assert.ok(found.hits.length >= 1)
  const anchored = await run('research_know', { action: 'read_anchor', cite: found.hits[0].cite }, id)
  assert.match(anchored.observation_id, /^O\d+$/)
  assert.match(anchored.content, /样本 30 人/)

  // research_prep: status & sync work offline, while online paper-prep is blocked when prompt says 离线/不联网
  const st = await run('research_prep', { action: 'status' }, id)
  assert.equal(st.folder_stats.markdowns, 1)
  const blockedPrep = await run('research_prep', { action: 'prep' }, id)
  assert.equal(blockedPrep.blocked, true)
  assert.match(blockedPrep.error, /不联网|离线/)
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
