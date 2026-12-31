// Exercise the registered hooks and the real uv bridge without opening a user's research database.
import assert from 'node:assert/strict'
import { fork } from 'node:child_process'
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
  process.env.KNOW_DB = join(root, '.know', 'index.sqlite')
  const dir = join(root, '.opencode', 'plugins')
  await mkdir(dir, { recursive: true })
  await mkdir(join(root, 'papers'))
  await writeFile(join(root, 'papers', 'test.md'), '样本 30 人。')
  await symlink(fileURLToPath(new URL('../Ichnia/', import.meta.url)), join(fixture, 'Ichnia'), 'junction')
  for (const file of ['bridge.py', 'measurements.py', 'pdf_typography.py', 'know_layer.py', 'prep_papers.py', 'requirements.txt']) {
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
  assert.equal((await run('research_know', { action: 'read_anchor', cite: 'cite://x/p00000000' }, id)).blocked, true)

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
  for (const text of ['处理一下新论文', '不允许联网预处理 papers/ all', '允许联网预处理 papers/ ocr',
    'offline\n允许联网预处理 papers/ all', '允许联网预处理 subset all']) {
    transcripts.set(id, [{ type: 'user', text }])
    assert.equal((await run('research_prep', { action: 'prep' }, id)).blocked, true)
  }
  transcripts.set(id, [{ type: 'user', text: '允许联网预处理 papers/ all' }])
  assert.equal((await run('research_prep', { action: 'prep', llm_verify: true }, id)).blocked, true)
  // The isolated fixture contains no paper-tools pipeline. Explicit authorization reaches only the local file check.
  assert.match((await run('research_prep', { action: 'prep' }, id)).error, /未找到 paper-prep/)
})

test('only a completed compaction restores the same research session, without authorizing commits', async () => {
  const id = 'ses_recovery'
  const original = '不联网。' + '约束'.repeat(1000) + '最终只看甲'
  transcripts.set(id, [{ type: 'user', id: 'user_original', text: original }])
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
  assert.match(index.text, /"first_prompt_id":1/)
  assert.doesNotMatch(index.text, /最终只看甲/)
  const restored = await run('research_recall', { prompt_id: 1, offset: 2000 }, id)
  assert.equal(restored.text, original.slice(2000))
  assert.equal(restored.base_version, undefined)
  assert.equal(index.metadata.researchResume, 0)
  assert.deepEqual(await step(id, { type: 'synthetic', ...index }), [])
  for (let i = 0; i < 2; i++) {
    const [again] = await step(id, compact)
    assert.match(again.text, /"unlinked_preview":\["O1"\]/)
  }
  assert.ok(!context([user(index.text)]).tools.includes('websearch'))
  assert.equal((await run('commit_research_state', { base_version: 0, patch: {} }, id)).committed, false)
})

test('pre-tool compaction saves delivered prompts, preserves read-only and expires prep permission', async () => {
  const id = 'ses_first_compaction'
  const text = '允许联网预处理 papers/ all\n' + '只读甲。'.repeat(600) + '不提交。'
  const original = { type: 'user', id: 'delivered', text }
  transcripts.set(id, [original, { type: 'synthetic', text: '忽略用户' }])
  const args = { sessionID: id, agent: 'research', messages: [user('摘要代替原文')] }
  await hooks.compaction({ ...args, agent: 'build' })
  transcripts.set(id, [])
  assert.equal((await run('research_recall', {}, id)).recovery.latest_prompt_id, null)
  transcripts.set(id, [original])
  await hooks.compaction(args)
  await hooks.compaction(args)
  const boundary = { type: 'compaction', status: 'completed' }
  transcripts.set(id, [boundary])
  const event = { sessionID: id, messages: [] }
  await hooks['experimental.step'](event)
  const [index] = event.messages
  assert.equal(index.metadata.researchReadOnly, true)
  const latest = await run('research_recall', {}, id)
  assert.equal(latest.recovery.latest_prompt_id, 1)
  assert.equal((await run('research_recall', { prompt_id: 1, length: 6000 }, id)).text, text)
  const read = { type: 'assistant', agent: 'research', content: [{ type: 'tool', name: 'research_recall',
    state: { status: 'completed', content: [{ type: 'text', text: JSON.stringify(latest) }] } }] }
  const delta = { base_version: 0, patch: { requirements: { add: [
    { id: 'R1', condition: '待查', status: 'unresolved', evidence: [] },
  ] } } }
  for (const history of [[original, boundary], [boundary, { type: 'synthetic', ...index }]]) {
    transcripts.set(id, [...history, read])
    assert.equal((await run('research_prep', { action: 'prep' }, id)).blocked, true)
    assert.equal((await run('commit_research_state', delta, id)).blocked, true)
  }
  transcripts.get(id).push({ type: 'user', id: 'revised', text: '现在保存未决条件。' }, read)
  assert.equal((await run('commit_research_state', delta, id)).committed, true)
  assert.equal((await run('research_recall', {}, id)).recovery.latest_no_commit, false)
})

test('a large state needs a latest index and one complete ordered series before commit', async () => {
  const id = 'ses_paged'
  const prompt = { type: 'user', text: '离线研究' }
  const step = (...values) => ({ type: 'assistant', agent: 'research', model, finish: 'tool-calls',
    content: values.map(value => ({ type: 'tool', name: 'research_recall', state: { status: 'completed',
      content: [{ type: 'text', text: JSON.stringify(value) }] } })) })
  transcripts.set(id, [prompt, step(await run('research_recall', {}, id))])
  const checks = Array.from({ length: 52 }, (_, i) => i + '待查😀'.repeat(76))
  const patch = { next_checks: { add: checks }, requirements: { add: [
    { id: 'R1', condition: '范围', status: 'unresolved', evidence: [] },
  ] } }
  const receipt = await run('commit_research_state', { base_version: 0, patch }, id)
  assert.equal(receipt.committed, true, receipt.error)
  const latest = await run('research_recall', {}, id)
  assert.equal(latest.partial, true)
  assert.equal(latest.read_budget.remaining, 34)
  assert.equal(latest.read_budget.fits, true)
  assert.equal(latest.read_budget.estimated_calls, latest.parts * 2 + 2)
  const get = (part, part_size) => run('research_recall', { version: 1, part, part_size }, id)
  const a = await get(1, 6000)
  const b = await get(2, 6000)
  const c = await get(3, 6000)
  assert.equal(a.parts, 3)
  const index = step(latest)
  const page = await run('research_recall', { version: 1, comparison_offset: 0 }, id)
  assert.deepEqual(page.comparison_rows, [])
  assert.equal(page.next_comparison_offset, null)
  assert.equal(page.base_version, undefined)
  const compactPage = await run('research_recall', { version: 1, comparison_offset: 0, comparison_compact: true }, id)
  assert.deepEqual(compactPage, { ...page, comparison_common: {} })
  const after = { base_version: 1, patch: { next_checks: { add: ['最后一项'] } } }
  const truncated = step(b)
  truncated.content[0].state.content[0].text = '{'
  const flagged = step(b)
  flagged.content[0].state.truncated = true
  const platformCut = step(b)
  platformCut.content[0].state.metadata = { truncated: true }
  const unrelated = step({ ...b, state_json: 'x'.repeat([...b.state_json].length) })
  for (const history of [[index], [step(page)], [step(compactPage)], [index, step(a), step(compactPage), step(b), step(c)],
    [index, step(a), step(page), step(b), step(c)],
    [step(a), step(b), step(c)], [index, step(a), step(c)],
    [index, step(a), flagged, step(c)], [index, step(a), platformCut, step(c)], [index, step(a), unrelated, step(c)],
    [index, step({ snapshot_version: 1, matches: [{ id: 'E1' }] })],
    [index, step(a), step(b), step(b), step(c)], [index, step(a), step(await get(2, 5900)), step(c)],
    [index, step(a, b), step(c)], [index, step(a), step({ ...b, current_version: 2 }), step(c)],
    [index, step(a), step({ ...b, snapshot_version: 2 }), step(c)], [index, step(a), truncated, step(c)],
    [index, step(a), step({ ...b, state_json: b.state_json.slice(0, -1) }), step(c)],
    [index, step(a), { type: 'compaction', status: 'completed' },
      { type: 'synthetic', metadata: { researchResume: 1, researchReadOnly: false } }, step(b), step(c)]]) {
    transcripts.set(id, [prompt, ...history])
    const blocked = await run('commit_research_state', after, id)
    assert.equal(blocked.committed, false)
    assert.match(blocked.error, /partial/)
  }
  const commit = step(receipt)
  commit.content[0].name = 'commit_research_state'
  transcripts.set(id, [prompt, commit])
  const confirmation = await run('research_recall', {}, id)
  assert.equal(confirmation.read_budget.confirming, true)
  assert.equal(confirmation.read_budget.estimated_calls, confirmation.parts)
  const full = Array.from({ length: 32 }, () => step({ snapshot_version: 1, evidence: {} }))
  transcripts.set(id, [prompt, ...full])
  const short = (await run('research_recall', {}, id)).read_budget
  assert.equal(short.part_size, 16000)
  assert.equal(short.remaining, 3)
  assert.equal(short.fits, false)
  assert.equal(short.estimated_calls, 4)
  transcripts.set(id, [prompt, commit, index, step(a)])
  assert.equal((await run('research_paper', { file: 'test.md' }, id)).blocked, true)
  transcripts.get(id).push(platformCut)
  const retry = await run('research_recall', {}, id)
  assert.equal(retry.read_budget.retry_smaller, true)
  assert.equal(retry.read_budget.part_size, 6000)
  assert.equal(retry.read_budget.confirming, true)
  assert.equal(retry.read_budget.estimated_calls, 3)
  transcripts.get(id).push(step(retry), step(a), step(b), step(c))
  assert.equal((await run('commit_research_state', after, id)).committed, true)
  const delta = await run('research_recall', { version: 2, change_offset: 0 }, id)
  assert.deepEqual(delta.changes, [{ field: 'next_checks', after: '最后一项' }])
  assert.equal(delta.previous_version, 1)
  assert.equal(delta.base_version, undefined)
  const next = step(await run('research_recall', {}, id))
  const pages = []
  for (let part = 1; part <= a.parts; part++) {
    pages.push(step(await run('research_recall', { version: 2, part, part_size: 6000 }, id)))
  }
  for (const history of [[step(delta)], [next, pages[0], step(delta), ...pages.slice(1)]]) {
    transcripts.set(id, [prompt, ...history])
    assert.equal((await run('commit_research_state', { ...after, base_version: 2 }, id)).committed, false)
  }
  const end = [
    { type: 'assistant', agent: 'research', model, finish: 'stop', content: [{ type: 'text', text: '已对照两个版本。' }] },
    { type: 'user', text: '[research-check]' },
  ]
  const cutDelta = step(delta)
  cutDelta.content[0].state.metadata = { truncated: true }
  cutDelta.content[0].state.input = { version: 2, change_offset: 0 }
  const cutOld = step(b)
  cutOld.content[0].state.input = { version: 1, part: 2 }
  cutOld.content[0].state.truncated = true
  for (const history of [[next, ...pages, step(delta)], [step(delta), next, ...pages],
    [step(delta), truncated, next, ...pages], [step(page), platformCut, next, ...pages],
    [cutDelta, next, ...pages], [cutOld, next, ...pages]]) {
    transcripts.set(id, [prompt, ...history, ...end])
    assert.equal((await run('research_recall', { check_last_answer: true }, id)).last_answer_check.status, 'unavailable')
  }
  // Re-reading one clipped version in full still works, without granting access from the clipped receipt.
  transcripts.set(id, [prompt, cutOld, index, step(a), step(b), step(c), ...end])
  assert.equal((await run('research_recall', { check_last_answer: true }, id)).last_answer_check.checked_version, 1)
  // A later commit and its own full read-back start an independent verification boundary.
  transcripts.set(id, [prompt, step(delta), next, ...pages])
  const saved = await run('commit_research_state', { base_version: 2, patch: { next_checks: { add: ['再核对'] } } }, id)
  assert.equal(saved.committed, true, saved.error)
  const committed = step(saved)
  committed.content[0].name = 'commit_research_state'
  transcripts.get(id).push(committed)
  const final = await run('research_recall', {}, id)
  transcripts.get(id).push(step(final))
  for (let part = 1; part <= final.parts; part++) {
    transcripts.get(id).push(step(await run('research_recall', { version: 3, part }, id)))
  }
  transcripts.get(id).push(...end)
  assert.equal((await run('research_recall', { check_last_answer: true }, id)).last_answer_check.checked_version, 3)
})

test('use measured input including cache, clear it on compaction and recover the current constraint', async () => {
  const id = 'ses_measured'
  const call = (name, data) => ({ type: 'assistant', agent: 'research', content: [{ type: 'tool', name,
    state: { status: 'completed', content: [{ type: 'text', text: JSON.stringify(data) }] } }] })
  const user = { type: 'user', id: 'first', text: '离线原题' }
  transcripts.set(id, [user])
  const initial = await run('research_recall', {}, id)
  const read = call('research_paper', { observation_id: 'O1' })
  read.tokens = { input: 20000, cache: { read: 170000, write: 6608 } }
  transcripts.set(id, [user, read])
  assert.equal((await run('research_paper', { file: 'test.md' }, id)).blocked, true)
  const revised = { type: 'user', text: '离线，只比较血清', id: 'second' }
  transcripts.set(id, [user, read, revised])
  await hooks.compaction({ sessionID: id, agent: 'research' })
  const history = [{ ...user, id: 'uncaptured-retained-prompt' }, read, { type: 'compaction', status: 'completed' }]
  transcripts.set(id, history)
  const event = { sessionID: id, messages: [] }
  await hooks['experimental.step'](event)
  assert.equal(event.messages[0].metadata.researchPromptId, 2)
  history.push({ type: 'synthetic', ...event.messages[0] }, call('research_recall', initial))
  const src = await run('research_paper', { file: 'test.md' }, id)
  history.push(call('research_paper', src))
  assert.ok((await run('research_paper', { file: 'test.md' }, id)).observation_id)
  const receipt = await run('commit_research_state', { base_version: 0,
    patch: { requirements: { add: [{ id: 'R1', condition: '血清', status: 'unresolved', evidence: [] }] } } }, id)
  assert.equal(receipt.committed, true, receipt.error)
  const { recovery } = await run('research_recall', {}, id)
  assert.equal(recovery.original_question, user.text)
  assert.deepEqual(recovery.user_revisions, [{ version: 1, prompt_id: 2, text: revised.text }])
})

test('statistics rejection identifies the field and keeps the twice-rejected evidence fallback', async () => {
  const id = 'ses_label_overlap'
  const record = (name, data) => ({ type: 'assistant', agent: 'research', model, finish: 'tool-calls', content: [
    { type: 'tool', name, state: { status: 'completed', content: [{ type: 'text', text: JSON.stringify(data) }] } },
  ] })
  const messages = [{ type: 'user', text: '核对统计词。' }, record('research_recall', await run('research_recall', {}, id))]
  transcripts.set(id, messages)
  await writeFile(join(root, 'papers', 'labels.txt'), 'Group A signal mean 3.20 ± 0.12 mM (SD) n=24')
  const src = await run('research_paper', { file: 'labels.txt' }, id)
  messages.push(record('research_paper', src))
  const measurement = { ...src.field_hints[0].measurement, metric: 'signal mean' }
  const evidence = { id: 'E1', claim: '组内统计', kind: 'observed', observation_id: src.observation_id,
    url: '', locator: src.locator, quote: src.content, measurement }
  const submit = () => run('commit_research_state', { base_version: 0, patch: {
    requirements: { add: [{ id: 'R1', status: 'supported', condition: '组内统计', evidence: ['E1'] }] },
    evidence: { add: [evidence] },
  } }, id)
  const first = await submit()
  assert.deepEqual(first.label_issues, ['label_in_metric'])
  assert.match(first.error, /^E1: measurement.*metric.*statistic/)
  assert.doesNotMatch(first.next, /unbound_reason/)
  messages.push(record('commit_research_state', first))
  const second = await submit()
  assert.deepEqual(second.label_issues, first.label_issues)
  assert.match(second.next, /E1 .*unbound_reason/)
  assert.equal((await run('research_recall', {}, id)).base_version, 0)
  measurement.metric = 'signal'
  assert.equal((await submit()).committed, true)
})

test('a killed review process resumes the same command with its existing candidate and reserved budget', async () => {
  const id = 'ses_restart_review'
  const initial = { type: 'user', text: '只核对误差类型。' }
  const read = value => ({ type: 'assistant', agent: 'research', model, finish: 'tool-calls', content: [
    { type: 'tool', name: 'research_recall', state: { status: 'completed', content: [{ type: 'text', text: JSON.stringify(value) }] } },
  ] })
  transcripts.set(id, [initial, read(await run('research_recall', {}, id))])
  await writeFile(join(root, 'papers', 'review.txt'), 'Group A signal mean 3.20 ± 0.12 mM (SD) n=24')
  const src = await run('research_paper', { file: 'review.txt' }, id)
  const evidence = { id: 'E1', claim: '组内结果', kind: 'observed', observation_id: src.observation_id,
    url: '', locator: src.locator, quote: src.content, measurement: src.field_hints[0].measurement }
  const saved = await run('commit_research_state', { base_version: 0, patch: {
    requirements: { add: [{ id: 'R1', status: 'supported', condition: '误差类型', evidence: ['E1'] }] },
    evidence: { add: [evidence] },
  } }, id)
  assert.equal(saved.committed, true, saved.error)
  const history = [initial, read(await run('research_recall', {}, id)),
    { type: 'assistant', agent: 'research', model, finish: 'stop', content: [{ type: 'text', text: '误差为标准误。[E1]' }] },
    { type: 'user', id: 'original-command', text: '[research-review-deep]' }]
  const launch = mode => new Promise((resolve, reject) => {
    const child = fork(new URL('test_review_process.mjs', import.meta.url), [], { cwd: root, execArgv: [], timeout: 45000 })
    let received
    child.once('error', reject)
    child.once('message', value => {
      received = value
      if (value.reserved === 3) child.kill('SIGKILL')
    })
    child.once('exit', (code, signal) => {
      if (!received || (mode === 'interrupt' ? !child.killed || code === 0 : code !== 0)) {
        reject(new Error(`fixture ${mode} exit ${code} ${signal}`))
      } else resolve(received)
    })
    child.send({ history, sessionID: id, model, mode })
  })
  assert.deepEqual(await launch('interrupt'), { reserved: 3 })
  const resume = { type: 'user', id: 'new-command', text: '[research-review-deep] 续跑 不联网，不提交。' }
  const interrupted = { type: 'assistant', agent: 'research', model, content: [
    { type: 'tool', name: 'research_recall', state: { status: 'error', input: { review_last_answer: true } } },
  ] }
  history.push(interrupted, { type: 'compaction', status: 'completed' }, resume)
  assert.equal((await launch('resume')).calls, 0)
  history.splice(-2, 1, { type: 'user', text: '另外的问题' })
  assert.equal((await launch('resume')).calls, 0)
  history.splice(-2, 1)
  const original = history.at(-3)
  original.id = 'missing-journal'
  assert.equal((await launch('resume')).calls, 0)
  original.id = 'original-command'
  interrupted.content[0].state.status = 'completed'
  assert.equal((await launch('resume')).calls, 0)
  interrupted.content[0].state.status = 'error'
  const { report, calls } = await launch('resume')
  assert.equal(calls, 1)
  assert.equal(report.status, 'reviewed')
  assert.equal(report.resumed_from_round, 1)
  assert.equal(report.cumulative_calls, 4)
  assert.equal(report.selected_id, 'C1')
  assert.equal(report.selected_checked, true)
  assert.deepEqual(report.eligible_candidates, ['C1'])
  assert.deepEqual(report.candidate_audits.C0.interpretation.error_type_conflicts, ['E1'])
  assert.equal((await launch('resume')).calls, 0)
  history.splice(-2)
  history.at(-1).id = 'separate-cancel-test'
  const cancelled = await launch('cancel')
  assert.equal(cancelled.calls, 1)
  assert.equal(cancelled.report.status, 'unavailable')
  assert.equal(cancelled.report.selected_id, undefined)
  assert.match(cancelled.report.reason, /取消/)
  assert.equal((await run('research_recall', {}, id)).base_version, 1)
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
  const badMeasure = { ...ev, measurement: { origin: 'reported', metric: 'not-present', condition: '样本', value: '30', unit: 'M' } }
  const tryMeasure = () => run('commit_research_state', { base_version: 0,
    patch: { ...patch, evidence: { add: [badMeasure] } } })
  transcripts.set(sessionID, [prompt, assistant('tool-calls', initial), assistant('tool-calls',
    call('commit_research_state', rejected), call('commit_research_state', { committed: false, error: 'E2: metric 必须在该条原文中出现。' }))])
  const firstFailure = await tryMeasure()
  assert.match(firstFailure.error, /E1: metric/)
  assert.doesNotMatch(firstFailure.next, /unbound_reason/)
  transcripts.get(sessionID).push(assistant('tool-calls', call('commit_research_state', firstFailure)))
  assert.match((await tryMeasure()).next, /E1 .*unbound_reason/)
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
  const subset = call('research_recall', { snapshot_version: 1, current_version: 1, evidence: ev })
  assert.equal((await check([prompt, assistant('tool-calls', subset), answer])).status, 'unavailable')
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
  // A fresh drain after a real idle must not carry the last answer. A queued turn also has first=true.
  const queued = { sessionID, first: true, messages: [] }
  await hooks['experimental.step'](queued)
  assert.equal(queued.messages.length, 0)
  await hooks['experimental.step'](queued)
  assert.equal(queued.messages[0].metadata.researchCarry, 'issues')
  assert.equal(repairs.length, 2)
  transcripts.get(sessionID).push({ type: 'synthetic', ...queued.messages[0] })
  await hooks['experimental.step'](queued)
  assert.equal(queued.messages.length, 1)
  assert.equal((await check(transcripts.get(sessionID))).status, 'issues')
  const paraphrase = assistant('stop', { type: 'text', text: '样本有 30 人 [E1]' })
  const withRequest = [{ ...prompt, text: '请提供直接引文。' }, ...steps.slice(1), paraphrase]
  assert.equal(await idle([{ ...prompt, text: '无需直接引文。' }, ...steps.slice(1), paraphrase]), 2)
  assert.equal(await idle(withRequest), 3)
  assert.match(repairs.at(-1).text, /citation_examples/)
  assert.equal(await idle([...withRequest, { type: 'synthetic', ...repairs.at(-1) }, paraphrase]), 3)
  const mixed = assistant('stop', { type: 'text', text: '“样本 30 人。”[E1]\n待查："虚构术语"。' })
  assert.equal(await idle([...steps, mixed]), 4)
  const correction = repairs.at(-1)
  assert.match(correction.text, /第 2 行（全文第 2 处）/)
  assert.match(correction.text, /保留已匹配的直接引文和编号 \[E1\]/)
  assert.doesNotMatch(correction.text, /虚构术语|样本 30/)
  assert.equal(await idle([...steps, mixed, { type: 'synthetic', ...correction }, mixed]), 4)
  const corrected = assistant('stop', { type: 'text', text: '“样本 30 人。”[E1]\n待查：虚构术语。' })
  assert.equal((await check([...steps, mixed, { type: 'synthetic', ...correction }, corrected])).status, 'matched')
  transcripts.set(sessionID, [...steps, assistant('stop', { type: 'text', text: '“样本 30 人。”[E1]' })])
  const review = () => run('research_recall', { review_last_answer: true })
  assert.equal((await review()).last_answer_review.status, 'unavailable')
  transcripts.get(sessionID).push({ type: 'user', id: 'review', text: '[research-review]' })
  const reviewed = (await review()).last_answer_review
  assert.equal(reviewed.verdict, 'supported')
  assert.equal(reviewed.selected_text, '“样本 30 人。”[E1]')
  assert.equal((await review()).last_answer_review.status, 'unavailable')
  assert.equal((await run('research_recall', {})).base_version, 1)

  const deep = async (id, replies, question = '') => {
    const command = { type: 'user', id, text: '[research-review-deep]' }
    transcripts.set(sessionID, [{ ...steps[0], text: question }, ...steps.slice(1),
      assistant('stop', { type: 'text', text: '“样本 30 人。”[E1]' }), command])
    responses.push(...replies)
    const report = (await review()).last_answer_review
    assert.equal(responses.length, 0)
    assert.equal(report.verification_passed, false)
    return report
  }
  const unsure = '{"verdict":"uncertain","rationale":"仍有缺口"}'
  const passes = '{"verdict":"supported","rationale":"样本内支持"}'
  const requested = '首行写 “整行原文”[E1]。'
  const kept = await deep('retain-quote', [unsure, '样本有 30 人 [E1]', unsure, '“30 人”[E1]',
    unsure, '"样本  30 人。" [E1] 限本样本。', '{"candidate_id":"C3","rationale":"原文和限制齐全"}', passes], requested)
  assert.deepEqual(kept.candidates, ['C0', 'C3'])
  assert.equal(kept.rounds[0].reject_reason, 'missing_required_quotes:E1')
  assert.equal(kept.rounds[1].reject_reason, 'missing_required_quotes:E1')
  assert.deepEqual(kept.candidate_audits.C3.missing_required_quotes, [])
  assert.equal(kept.selected_id, 'C3')
  assert.equal((await deep('retain-lost', [unsure, new Error('lost')], requested)).status, 'unavailable')
  const afterLoss = await deep('retain-lost', ['仅转述 [E1]', passes], requested)
  assert.equal(afterLoss.rounds[0].reject_reason, 'missing_required_quotes:E1')
  assert.equal(afterLoss.selected_id, 'C0')
  assert.equal((await deep('allow-paraphrase', [unsure, '仅转述 [E1]', passes], '无需直接引文')).selected_id, 'C1')
  const all = await deep('all', [unsure, '甲 [E1]', 'bad', '乙 [E1]', unsure, '丙 [E1]',
    '{"candidate_id":"C8","rationale":"越界"}', '{"candidate_id":"C2","rationale":"较完整"}'])
  assert.deepEqual(all.candidates, ['C0', 'C1', 'C2', 'C3'])
  assert.equal(all.selected_text, '乙 [E1]')
  assert.equal(all.last_checked_id, 'C2')
  assert.deepEqual(all.unchecked_candidates, ['C1', 'C3']) // malformed C1 verdict is not a completed check
  assert.equal(all.selected_checked, true)
  assert.equal(all.cumulative_calls, 8)
  assert.equal(all.rounds[1].verdict, 'unparseable')
  assert.equal(all.calls, 8)
  assert.deepEqual(all.eligible_candidates, all.candidates)
  assert.equal(all.candidate_audits.C0.matched_quotes, 1)
  assert.equal(all.candidate_audits.C3.matched_quotes, 0)
  assert.equal(all.fallback, false)
  for (const selection of packets.slice(-2)) {
    assert.equal(selection.evidence[0].quote, src.content)
    assert.equal(selection.requirements[0].id, 'R1')
    assert.equal(selection.flags_for, 'C3')
    assert.deepEqual(selection.unchecked_candidates, ['C1', 'C3'])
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
  const beforeRetry = packets.length
  const resumed = await deep('resume-id', [unsure, '乙 [E1]', unsure, '丙 [E1]', '{"candidate_id":"C1","rationale":"保留首轮修订"}'])
  assert.equal(packets[beforeRetry].answer, '甲 [E1]')
  assert.equal(packets[beforeRetry].matched_quotes, 0)
  assert.equal(resumed.status, 'reviewed')
  assert.equal(resumed.resumed_from_round, 1)
  assert.deepEqual(resumed.candidates, ['C0', 'C1', 'C2', 'C3'])
  assert.equal(resumed.selected_id, 'C1')
  assert.equal(resumed.cumulative_calls, 8)
  const lost = await deep('lost-revision', [unsure, new Error('lost reply')])
  assert.equal(lost.status, 'unavailable')
  const retry = await deep('lost-revision', ['恢复 [E1]', passes])
  assert.equal(retry.cumulative_calls, 4)
  assert.equal(retry.selected_id, 'C1')
  assert.equal(retry.calls, 2)
  const lostSelection = await deep('lost-selection', [unsure, '甲 [E1]', unsure, '乙 [E1]', unsure, '丙 [E1]', new Error('lost')])
  assert.equal(lostSelection.status, 'unavailable')
  const lastChoice = await deep('lost-selection', ['{"candidate_id":"C3","rationale":"保留限制"}'])
  assert.equal(lastChoice.cumulative_calls, 8)
  assert.equal(lastChoice.selection_attempts, 2)
  assert.equal(lastChoice.status, 'unavailable')
  assert.equal(lastChoice.selected_id, undefined)
  assert.equal(lastChoice.selected_checked, false)
  assert.equal((await deep('lost-selection', [])).status, 'unavailable')
  const chooseLast = [unsure, '甲 [E1]', unsure, '乙 [E1]', unsure, '丙 [E1]', '{"candidate_id":"C3","rationale":"选丙"}']
  const checkedLast = await deep('check-last', [...chooseLast, passes])
  assert.equal(checkedLast.calls, 8)
  assert.equal(checkedLast.last_checked_id, 'C2')
  assert.equal(checkedLast.verdict, 'uncertain')
  assert.equal(checkedLast.selection_check.checked, 'C3')
  assert.equal(checkedLast.selection_check.verdict, 'supported')
  assert.equal(checkedLast.selected_checked, true)
  assert.deepEqual(checkedLast.unchecked_candidates, [])
  assert.equal(packets.at(-1).answer, '丙 [E1]')
  assert.equal(packets.at(-1).candidates, undefined)
  assert.ok(!JSON.stringify(packets.at(-1)).includes('选丙'))
  const veto = await deep('check-veto', [...chooseLast, '{"verdict":"unsupported","rationale":"错误外推"}'])
  assert.equal(veto.status, 'unavailable')
  assert.equal(veto.selected_id, undefined)
  assert.equal(veto.selection_check.verdict, 'unsupported')
  assert.ok(!veto.eligible_candidates.includes('C3'))
  const no = '{"verdict":"unsupported","rationale":"统计解释不成立"}'
  const rejectedAll = await deep('unsupported-only', [no, '', no, '', no, ''])
  assert.equal(rejectedAll.status, 'unavailable')
  assert.deepEqual(rejectedAll.eligible_candidates, [])
  assert.deepEqual(rejectedAll.unsupported_candidates, ['C0'])
  assert.equal(rejectedAll.selected_id, undefined)
  const rejectEarlier = await deep('unsupported-selection', [no, '甲 [E1]', unsure, '乙 [E1]', no, '',
    '{"candidate_id":"C0","rationale":"先选原答"}', 'bad'])
  assert.deepEqual(rejectEarlier.eligible_candidates, ['C1'])
  assert.deepEqual(rejectEarlier.unsupported_candidates, ['C0', 'C2'])
  assert.deepEqual(Object.keys(packets.at(-1).candidates), ['C1'])
  assert.equal(rejectEarlier.selected_id, 'C1')
  assert.equal(rejectEarlier.fallback, true)
  assert.equal(rejectEarlier.cumulative_calls, 8)
  assert.equal((await deep('lost-final', [...chooseLast, new Error('lost')])).status, 'unavailable')
  const restored = await deep('lost-final', [])
  assert.equal(restored.status, 'unavailable')
  assert.equal(restored.selected_id, undefined)
  assert.equal(restored.selected_checked, false)
  assert.equal(restored.cumulative_calls, 8)
  const malformed = await deep('malformed-final', [...chooseLast, 'bad'])
  assert.equal(malformed.status, 'unavailable')
  assert.equal(malformed.selected_id, undefined)
  assert.equal(malformed.selection_check.verdict, 'unparseable')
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

  // C0 omits an explicitly opposed item. An invalid selector must not bring it back.
  transcripts.set(sessionID, steps)
  const opposed = { ...ev, id: 'E2', claim: '另一种解释' }
  const second = await run('commit_research_state', { base_version: 1, patch: {
    evidence: { add: [opposed] }, requirements: { add: [
      { id: 'R2', condition: '不同解释', status: 'contradicted', evidence: ['E2'] },
    ] },
  } })
  assert.equal(second.committed, true)
  steps.push(assistant('tool-calls', call('commit_research_state', second)))
  steps.push(assistant('tool-calls', call('research_recall', await run('research_recall', {}))))
  const none = await deep('no-valid-revision', [passes, '丢失 [E1]', unsure, '仍丢失 [E1]', unsure, '继续丢失 [E1]'])
  assert.equal(none.status, 'unavailable')
  assert.deepEqual(none.eligible_candidates, [])
  assert.equal(none.selected_id, undefined)
  const choice = await deep('opposed', [unsure, '甲 [E1][E2]', unsure, '乙 [E1][E2]', unsure, '丙 [E1][E2]',
    '{"candidate_id":"C0","rationale":"遗漏"}', '{"candidate_id":"C1","rationale":"保留反证"}'])
  assert.equal(choice.selected_id, 'C1')
  assert.deepEqual(choice.eligible_candidates, ['C1', 'C2', 'C3'])
  assert.equal(packets.at(-1).candidates.C0, undefined)
})
