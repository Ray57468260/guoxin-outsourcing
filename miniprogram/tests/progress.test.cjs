const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
function harness(api) {
  let page
  const wx = { showModal(options) { wx.modal = options }, showToast() {}, navigateBack() { wx.back = true } }
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../pages/progress/progress.js'), 'utf8'), {
    Page(value) { page = value }, wx, require: name => name.includes('reviewForm') ? require('../utils/reviewForm') : api,
  })
  page.data = JSON.parse(JSON.stringify(page.data))
  page.setData = updates => Object.entries(updates).forEach(([key, value]) => {
    const parts = key.replace(/\[(\d+)\]/g, '.$1').split('.'); const last = parts.pop()
    let target = page.data; parts.forEach(part => { target = target[part] }); target[last] = value
  })
  page.url = '/outsourcing/ingots/test/progress/'
  return { page, wx }
}
const state = { version: 3, completed_steps: 2, initial_weight: '100', current_weight: '80', history: [],
  route: [1, 2, 3].map(sequence => ({ sequence, label: '第' + sequence + '道', output_weight: String(100 - sequence * 10) })) }

test('回撤有明确确认和重量回填，网络重试沿用同一编号', async () => {
  const calls = []
  const { page, wx } = harness({ request: async (_, options) => {
    if (!options) return state
    calls.push(options.data)
    if (calls.length === 1) throw new Error('网络超时')
    return { ...state, completed_steps: 0 }
  } })
  await page.load()
  page.targetChange({ detail: { value: '0' } })
  assert.equal(page.data.weight, '100')
  page.save(); assert.equal(wx.modal, undefined)
  page.input({ currentTarget: { dataset: { key: 'reason' } }, detail: { value: '调试回撤' } })
  page.save(); assert.match(wx.modal.content, /从 2 回撤到 0/)
  assert.equal(calls.length, 0)
  wx.modal.success({ confirm: true }); await new Promise(resolve => setImmediate(resolve))
  assert.match(page.data.error, /网络超时/)
  page.save(); wx.modal.success({ confirm: true }); await new Promise(resolve => setImmediate(resolve))
  assert.equal(calls[0].request_id, calls[1].request_id)
  assert.equal(calls[0].version, 3)
  assert.equal(calls[0].completed_steps, 0)
  assert.equal(wx.back, true)
})

test('向前调整只生成路线内待补录行，日期重量必填且提交不含时间', async () => {
  let sent
  const { page, wx } = harness({ request: async (_, options) => { if (options) { sent = options.data; return {} } return state } })
  await page.load()
  page.targetChange({ detail: { value: '3' } })
  assert.equal(page.data.rows.length, 1)
  assert.equal(page.data.rows[0].sequence, 3)
  page.input({ currentTarget: { dataset: { key: 'reason' } }, detail: { value: '补录调试' } })
  page.save(); assert.equal(wx.modal, undefined)
  page.rowInput({ currentTarget: { dataset: { index: 0, key: 'performed_at' } }, detail: { value: '2026-11-04' } })
  page.rowInput({ currentTarget: { dataset: { index: 0, key: 'output_weight' } }, detail: { value: '70' } })
  page.save(); wx.modal.success({ confirm: true }); await new Promise(resolve => setImmediate(resolve))
  assert.equal(sent.steps[0].performed_at, '2026-11-04')
  assert.equal(sent.steps[0].output_weight, '70')
})
