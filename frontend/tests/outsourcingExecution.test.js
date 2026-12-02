import { test } from 'node:test'
import assert from 'node:assert/strict'
import { computed, effectScope, nextTick, reactive } from 'vue'
import { useOutsourcingExecution } from '../src/features/outsourcing/composables/useOutsourcingExecution.js'
import { batchStatus, filterExecutionRows, groupMaterialsByOrder } from '../src/features/outsourcing/utils/outsourcingExecution.js'
import { buildRowsValueHash } from '../src/features/outsourcing/utils/outsourcingSignature.js'

const batch = (id, extra = {}) => ({ id, order_code: id, count: 2, completed: 0, processing_weight: 0, ...extra })
const task = (id, orderId, extra = {}) => ({ id, order_id: orderId, sequence: 1, ready_factories: [], status: 'waiting', ...extra })
const filters = extra => ({ search: '', factory: '', status: '', dateField: 'processing', dateRange: [], ...extra })

function workspace(t, batches, tasks = []) {
  const state = reactive({ order: '', data: { batches, operation_tasks: tasks, ingots: [] } })
  const selectedOrders = []
  const scope = effectScope()
  const execution = scope.run(() => useOutsourcingExecution({
    state,
    ingots: computed(() => state.data.ingots),
    selectOrder: async id => { selectedOrders.push(id); state.order = id },
  }))
  t.after(() => scope.stop())
  return { state, execution, selectedOrders, scope }
}

test('批次状态保留部分完工、在制重量和全部完工的优先级', () => {
  assert.equal(batchStatus(batch('A')), 'waiting')
  assert.equal(batchStatus(batch('A', { processing_weight: '1.5' })), 'processing')
  assert.equal(batchStatus(batch('A', { completed: 1 })), 'processing')
  assert.equal(batchStatus(batch('A', { completed: 2, processing_weight: 10 })), 'completed')
})

test('工厂筛选覆盖当前分派、待执行工厂和本道履历，隔离其他批次与其他工序', () => {
  const rows = [
    task('assigned', 'A', { factory: 'F' }),
    task('ready', 'A', { ready_factories: [{ name: 'F' }] }),
    task('recorded', 'B'),
    task('other-sequence', 'B', { sequence: 2 }),
    task('other-order', 'C'),
  ]
  const materials = [{ order_id: 'B', records: [{ sequence: 1, factory: 'F' }] }]
  assert.deepEqual(filterExecutionRows(rows, 'tasks', filters({ factory: 'F' }), groupMaterialsByOrder(materials))
    .map(row => row.id), ['assigned', 'ready', 'recorded'])
  assert.deepEqual(filterExecutionRows([batch('B'), batch('C')], 'batches', filters({ factory: 'F' }),
    groupMaterialsByOrder([{ order_id: 'B', factory: 'F' }])).map(row => row.id), ['B'])
})

test('搜索、状态与实际加工日期同时生效，不把日期跨度内的空档算作加工日', () => {
  const row = task('T', 'A', {
    production_order_code: 'GX-001', status: 'completed', processing_dates: ['2026-10-01', '2026-10-10'],
  })
  const selected = filters({ search: 'gx-001', status: 'completed', dateRange: ['2026-10-10', '2026-10-10'] })
  assert.equal(filterExecutionRows([row], 'tasks', selected, new Map()).length, 1)
  assert.equal(filterExecutionRows([row], 'tasks', { ...selected, dateRange: ['2026-10-02', '2026-10-09'] }, new Map()).length, 0)
  assert.equal(filterExecutionRows([row], 'tasks', { ...selected, status: 'waiting' }, new Map()).length, 0)
})

test('订单下钻与返回保留批次上下文，清除范围才回到全部批次', async t => {
  const { execution: ui } = workspace(t, [batch('A'), batch('B')], [task('TA', 'A'), task('TB', 'B')])
  ui.openBatchDetails(batch('B'))
  await nextTick()
  assert.equal(ui.view.value, 'tasks')
  assert.deepEqual(ui.visible.value.map(row => row.id), ['TB'])
  ui.goOrderTier()
  assert.equal(ui.selectedBatch.value.id, 'B')
  ui.goProcessTier()
  assert.deepEqual(ui.visible.value.map(row => row.id), ['TB'])
  ui.clearBatchScope()
  assert.equal(ui.view.value, 'batches')
  assert.equal(ui.selectedBatch.value, undefined)
})

test('从订单后续页直接进入材料层，会先切回当前批次工序的第一页', async t => {
  const batches = Array.from({ length: 11 }, (_, index) => batch(`B${index}`))
  const { execution: ui } = workspace(t, batches, [task('T0', 'B0')])
  ui.filters.page = 2
  ui.goMaterialTier()
  await nextTick()
  assert.equal(ui.filters.page, 1)
  assert.deepEqual([...ui.expandedTaskIds.value], ['T0'])
  ui.goMaterialTier()
  assert.deepEqual([...ui.expandedTaskIds.value], [])
})

test('点击订单信息收起工序表格，保留页码和材料展开状态；切换批次重新展开', async t => {
  const tasks = Array.from({ length: 11 }, (_, index) => task(`T${index}`, 'A'))
  const { execution: ui } = workspace(t, [batch('A'), batch('B')], tasks)
  ui.openBatchDetails(batch('A'))
  await nextTick()
  ui.filters.page = 2
  await nextTick()
  ui.expandedTaskIds.value = ['T10']
  const expanded = ui.expandedTaskIds.value
  ui.toggleTaskTable()
  await nextTick()
  assert.equal(ui.tasksCollapsed.value, true)
  assert.equal(ui.filters.page, 2)
  assert.equal(ui.expandedTaskIds.value, expanded)
  ui.toggleTaskTable()
  assert.equal(ui.tasksCollapsed.value, false)
  assert.deepEqual(ui.visible.value.map(row => row.id), ['T10'])
  ui.toggleTaskTable()
  ui.openBatchDetails(batch('B'))
  assert.equal(ui.tasksCollapsed.value, false)
  ui.clearBatchScope()
  ui.toggleTaskTable()
  assert.equal(ui.tasksCollapsed.value, false)
})

test('翻页和筛选会清除不在当前页的展开项，不遗留材料层高亮', async t => {
  const tasks = Array.from({ length: 11 }, (_, index) => task(`T${index}`, 'A'))
  const { execution: ui } = workspace(t, [batch('A')], tasks)
  ui.goProcessTier()
  await nextTick()
  ui.expandedTaskIds.value = ['T0']
  ui.filters.page = 2
  await nextTick()
  assert.deepEqual([...ui.expandedTaskIds.value], [])
  ui.expandedTaskIds.value = ['T10']
  ui.filters.status = 'completed'
  await nextTick()
  assert.equal(ui.filters.page, 1)
  assert.deepEqual([...ui.expandedTaskIds.value], [])
})

test('切换委外单或刷新后批次消失，清理下钻上下文', async t => {
  const { execution: ui, state } = workspace(t, [batch('A')], [task('T', 'A')])
  ui.openBatchDetails(batch('A'))
  await nextTick()
  state.order = 'A'
  await nextTick()
  assert.equal(ui.selectedBatch.value, undefined)
  ui.openBatchDetails(batch('A'))
  await nextTick()
  state.data = { batches: [], operation_tasks: [], ingots: [] }
  await nextTick()
  assert.equal(ui.view.value, 'batches')
  assert.equal(ui.selectedBatch.value, undefined)
})

test('搜索防抖在重置和离开页面后取消，不再回写筛选状态', async t => {
  const { execution: ui, state, selectedOrders, scope } = workspace(t, [batch('A')])
  state.order = 'A'
  ui.searchInput.value = '  GX-001  '
  ui.updateSearch()
  assert.equal(ui.hasActiveFilter.value, true)
  await ui.resetFilters()
  await new Promise(resolve => setTimeout(resolve, 350))
  assert.equal(ui.filters.search, '')
  assert.deepEqual(selectedOrders, [''])
  ui.searchInput.value = 'GX-002'
  ui.updateSearch()
  scope.stop()
  await new Promise(resolve => setTimeout(resolve, 350))
  assert.equal(ui.filters.search, '')
})

test('按依赖字段计算行签名，刷新同类数据不重置页码也不替换已展开引用', async t => {
  const rowsA = [{ id: 'T1', status: 'waiting', note: 'a' }, { id: 'T2', status: 'completed', note: 'b' }]
  const rowsB = [{ id: 'T1', status: 'waiting', note: 'changed' }, { id: 'T2', status: 'completed', note: 'changed' }]
  assert.equal(buildRowsValueHash(rowsA, ['id', 'status']), buildRowsValueHash(rowsB, ['id', 'status']))
  assert.notEqual(buildRowsValueHash(rowsA, ['id', 'note']), buildRowsValueHash(rowsB, ['id', 'note']))

  const tasks = Array.from({ length: 12 }, (_, index) => task(`T${index}`, 'A'))
  const { execution: ui, state } = workspace(t, [batch('A')], tasks)
  ui.openBatchDetails(batch('A'))
  await nextTick()
  ui.filters.page = 2
  await nextTick()
  ui.expandedTaskIds.value = ['T10']
  const beforeExpanded = ui.expandedTaskIds.value
  state.data = { batches: [batch('A')], operation_tasks: tasks.map(item => ({ ...item, completed: 1 })), ingots: [] }
  await nextTick()
  assert.equal(ui.filters.page, 2)
  assert.equal(ui.expandedTaskIds.value, beforeExpanded)
})
