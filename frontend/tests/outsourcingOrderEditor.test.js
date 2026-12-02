import { test } from 'node:test'
import assert from 'node:assert/strict'
import { effectScope, nextTick, reactive, toRaw } from 'vue'
import { useOutsourcingOrderEditor } from '../src/features/outsourcing/composables/useOutsourcingOrderEditor.js'

const production = { id: 'P', operations: [{ id: 'OP', sequence: 1, process: 'hot-rolling', requirements: { output_spec: '150×150' } }] }
const assignments = [
  { sequence: 1, process: 'hot-rolling', factory: 'F1' },
  { sequence: 2, process: 'hot-rolling', factory: 'F2' },
]
const plainRows = rows => toRaw(rows).map(row => ({ ...toRaw(row) }))

function editor(t, order, productionOrders = [], get = async () => ({ data: assignments.map(row => ({ ...row })) })) {
  const props = reactive({ open: true, order })
  const state = reactive({ data: { production_orders: productionOrders, processes: { 'hot-rolling': '热轧' } } })
  const requests = []
  const errors = []
  const scope = effectScope()
  const ui = scope.run(() => useOutsourcingOrderEditor({ props, state,
    api: { get: url => { requests.push(url); return get(url) } }, onError: error => errors.push(error),
  }))
  t.after(() => scope.stop())
  return { ui, props, state, requests, errors }
}

test('弹窗按需挂载且已经打开时，立即读取已关联订单及加工厂', async t => {
  const { ui, requests } = editor(t, { id: 'B', production_order_id: 'P' }, [production])
  assert.equal(ui.selectedId.value, 'P')
  assert.equal(ui.linked.value, true)
  assert.deepEqual(requests, ['/outsourcing/orders/B/process-factories/'])
  await nextTick()
  assert.deepEqual(plainRows(ui.factoryRows.value), assignments)
  assert.deepEqual({ ...toRaw(ui.operations.value[0].requirements) }, production.operations[0].requirements)
  assert.equal(ui.factoryLoading.value, false)
})

test('不关联生产订单且订单列表为空时，仍能读取和修改各道工序加工厂', async t => {
  const { ui } = editor(t, { id: 'B', production_order_id: null })
  await nextTick()
  assert.equal(ui.selectedId.value, '')
  assert.equal(ui.linked.value, false)
  assert.equal(ui.selected.value, undefined)
  assert.deepEqual(ui.operations.value.map(operation => operation.label), ['第 1 道 · 热轧', '第 2 道 · 热轧'])
  ui.factoryRows.value[1].factory = 'F3'
  assert.deepEqual(ui.operations.value.map(operation => operation.factory), ['F1', 'F3'])
  assert.equal(ui.operations.value[0].configuration, undefined)
})

test('未关联的委外批次不默认选其他生产订单，选择关联候选也不改变当前工序', async t => {
  const { ui } = editor(t, { id: 'B' }, [{ id: 'OTHER', operations: [{ sequence: 1, process: 'forging' }] }])
  await nextTick()
  assert.equal(ui.selectedId.value, '')
  ui.selectedId.value = 'OTHER'
  assert.deepEqual(ui.operations.value.map(operation => operation.process), ['hot-rolling', 'hot-rolling'])
  assert.deepEqual(plainRows(ui.factoryRows.value), assignments)
})

test('切换批次后，旧请求不能覆盖当前批次加工厂', async t => {
  const pending = new Map()
  const { ui, props, errors } = editor(t, { id: 'A' }, [], url => new Promise(resolve => pending.set(url, resolve)))
  props.order = { id: 'B' }
  await nextTick()
  pending.get('/outsourcing/orders/B/process-factories/')({ data: assignments })
  await nextTick()
  pending.get('/outsourcing/orders/A/process-factories/')({ data: [{ sequence: 1, factory: 'OLD' }] })
  await nextTick()
  assert.deepEqual(plainRows(ui.factoryRows.value), assignments)
  assert.deepEqual(errors, [])
})
