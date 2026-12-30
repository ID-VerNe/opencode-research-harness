// Child of test_plugin.mjs. Load a fresh plugin from the temporary test project.
// Session history is supplied by the parent; the review journal must survive on disk.
import assert from 'node:assert/strict'
import { resolve } from 'node:path'
import { pathToFileURL } from 'node:url'

if (process.send) process.once('message', async ({ history, sessionID, model, mode }) => {
  const plugin = (await import(pathToFileURL(resolve('.opencode/plugins/ichnia.mjs')))).default
  const controller = new AbortController()
  const hooks = {}
  let recall
  let calls = 0
  await plugin.setup({
    session: {
      hook: (name, fn) => { hooks[name] = fn },
      get: () => ({ agent: 'research', model }),
      context: () => history,
      generate: async ({ prompt }) => {
        const event = { sessionID, agent: 'research', model, options: {}, tools: { websearch: {} },
          messages: [{ role: 'user', content: [{ type: 'text', text: prompt }] }] }
        await hooks.generate(event)
        assert.deepEqual(event.tools, {})
        const input = JSON.parse(event.messages[0].content[0].text)
        calls++
        const fixed = '误差为标准差，仅限 Group A，无法推断因果。[E1]'
        if (mode === 'cancel') controller.abort()
        if (mode === 'interrupt' && calls === 2) return { text: fixed }
        if (mode === 'resume' || (mode === 'interrupt' && calls === 3)) {
          assert.equal(input.answer, fixed)
          assert.deepEqual(input.interpretation.error_type_conflicts, [])
          if (mode === 'interrupt') {
            process.send({ reserved: calls })
            process.channel.ref()
            return new Promise(() => {}) // Parent kills only this fixture, mid-request.
          }
        } else {
          assert.deepEqual(input.interpretation.error_type_conflicts, ['E1'])
        }
        // The first verdict deliberately endorses a reversal. It must not win.
        return { text: JSON.stringify({ verdict: 'supported', rationale: 'mock verdict' }) }
      },
    },
    tool: { hook() {}, transform: fn => fn({ add: t => { if (t.name === 'research_recall') recall = t } }) },
    permission: { assert() {} },
  })
  const result = await recall.execute({ review_last_answer: true }, {
    sessionID, agent: 'research', messageID: 'tool', signal: controller.signal,
  })
  const report = JSON.parse(result.content).last_answer_review
  process.send({ calls, report }, () => process.disconnect())
})
