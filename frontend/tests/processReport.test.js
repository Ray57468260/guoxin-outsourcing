import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createRenderer, nextTick, reactive } from 'vue'
import { useProcessReport } from '../src/features/outsourcing/composables/useProcessReport.js'

// 使用真实 Vue 组件生命周期，覆盖弹窗 v-if 挂载和关闭时的请求行为。
const renderer = createRenderer({
  createElement: () => ({}), createText: () => ({}), createComment: () => ({}),
  insert() {}, remove() {}, setText() {}, setElementText() {}, patchProp() {},
  parentNode: () => null, nextSibling: () => null,
})

function mountReport(t, ingotId = 'A') {
  const requests = []
  const errors = []
  const api = {
    get: (url, config) => new Promise((resolve, reject) => requests.push({ url, config, resolve, reject })),
  }
  const selection = reactive({ ingotId, pass: 1 })
  let report
  const app = renderer.createApp({
    setup() {
      report = useProcessReport({
        selection: () => [selection.ingotId, selection.pass],
        enabled: () => Boolean(selection.ingotId),
        endpoint: () => `/reports/${selection.ingotId}/`,
        params: () => ({ process_pass: selection.pass }),
        label: () => '工艺',
      }, { api, apiErrorMessage: (_, fallback) => fallback, notify: (...args) => errors.push(args) })
      return () => null
    },
  })
  app.mount({})
  t.after(() => app.unmount())
  return { ...report, selection, requests, errors }
}

test('记录表按需挂载时，已有材料和道次也立即加载', async t => {
  const state = mountReport(t)
  assert.equal(state.requests.length, 1)
  assert.equal(state.requests[0].url, '/reports/A/')
  assert.deepEqual(state.requests[0].config.params, { process_pass: 1 })
  assert.equal(state.busy.value, true)
  state.requests[0].resolve({ data: { material_code: 'A', values: { quantity: '34' } } })
  await nextTick()
  assert.equal(state.report.value.values.quantity, '34')
  assert.equal(state.busy.value, false)
})

test('切换材料后，先前请求不能覆盖新记录表', async t => {
  const state = mountReport(t)
  state.selection.ingotId = 'B'
  await nextTick()
  assert.equal(state.requests.length, 2)
  state.requests[1].resolve({ data: { material_code: 'B' } })
  await nextTick()
  state.requests[0].resolve({ data: { material_code: 'A' } })
  await nextTick()
  assert.equal(state.report.value.material_code, 'B')
  assert.equal(state.busy.value, false)
})

test('未选材料不发请求，加载失败提示工艺记录表错误', async t => {
  const state = mountReport(t, '')
  assert.equal(state.requests.length, 0)
  state.selection.ingotId = 'A'
  await nextTick()
  state.requests[0].reject(new Error('offline'))
  await nextTick()
  assert.equal(state.report.value, null)
  assert.equal(state.busy.value, false)
  assert.deepEqual(state.errors, [['工艺记录表加载失败。', 'error']])
})
