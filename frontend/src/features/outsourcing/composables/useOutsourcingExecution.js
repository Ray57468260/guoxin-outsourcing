import { computed, onScopeDispose, reactive, ref, watch } from 'vue'
import { debounce } from '../../../utils.js'
import { filterExecutionRows, groupMaterialsByOrder } from '../utils/outsourcingExecution.js'
import { buildRowsValueHash } from '../utils/outsourcingSignature.js'

const PAGE_SIZE = 10
const initialFilters = () => ({
  search: '', factory: '', status: '', dateField: 'processing', dateRange: [], page: 1,
})

export function useOutsourcingExecution({ state, ingots, selectOrder }) {
  const view = ref('batches')
  const searchInput = ref('')
  const filters = reactive(initialFilters())
  const selectedBatchId = ref('')
  const expandedTaskIds = ref([])
  const tasksCollapsed = ref(false)
  const tasks = computed(() => state.data?.operation_tasks || [])
  const batches = computed(() => state.data?.batches || [])
  const materialsByOrder = computed(() => groupMaterialsByOrder(ingots.value))
  const batchItems = batch => materialsByOrder.value.get(batch.id) || []
  const selectedBatch = computed(() => batches.value.find(batch => batch.id === selectedBatchId.value))
  const scopedTasks = computed(() => selectedBatch.value
    ? tasks.value.filter(task => task.order_id === selectedBatch.value.id)
    : tasks.value)
  const rows = computed(() => filterExecutionRows(
    view.value === 'batches' ? batches.value : scopedTasks.value,
    view.value, filters, materialsByOrder.value,
  ))
  const visible = computed(() => rows.value.slice((filters.page - 1) * PAGE_SIZE, filters.page * PAGE_SIZE))
  const visibleIdsHash = computed(() => buildRowsValueHash(visible.value, ['id']))
  const filterCriteriaHash = computed(() => [
    filters.search,
    filters.factory,
    filters.status,
    filters.dateField,
    (filters.dateRange || []).join('~'),
    state.order,
    view.value,
    selectedBatchId.value,
  ].join('|'))
  const hasActiveFilter = computed(() => Boolean(state.order || searchInput.value || filters.search
    || filters.factory || filters.status || filters.dateRange?.length || selectedBatchId.value))
  const updateSearch = debounce(() => { filters.search = searchInput.value.trim().toLowerCase() })
  onScopeDispose(updateSearch.cancel)

  function showTier(tier) {
    tasksCollapsed.value = false
    filters.page = 1
    if (expandedTaskIds.value.length) expandedTaskIds.value = []
    view.value = tier
  }

  function openBatchDetails(batch) {
    selectedBatchId.value = batch.id
    showTier('tasks')
  }

  function goOrderTier() {
    showTier('batches')
  }

  function goProcessTier() {
    if (!selectedBatch.value && batches.value.length === 1) selectedBatchId.value = batches.value[0].id
    showTier('tasks')
  }

  function toggleTaskTable() {
    if (view.value === 'tasks' && selectedBatch.value) tasksCollapsed.value = !tasksCollapsed.value
  }

  function goMaterialTier() {
    tasksCollapsed.value = false
    if (view.value !== 'tasks') {
      if (!selectedBatch.value && batches.value.length) selectedBatchId.value = batches.value[0].id
      filters.page = 1
      view.value = 'tasks'
    }
    if (!visible.value.length) return
    expandedTaskIds.value = expandedTaskIds.value.length ? [] : [visible.value[0].id]
  }

  function clearBatchScope() {
    selectedBatchId.value = ''
    showTier('batches')
  }

  async function resetFilters() {
    updateSearch.cancel()
    searchInput.value = ''
    Object.assign(filters, initialFilters())
    clearBatchScope()
    if (state.order) await selectOrder('')
  }

  watch(filterCriteriaHash, () => {
    if (filters.page !== 1) filters.page = 1
  })
  watch(() => state.order, clearBatchScope)
  watch(selectedBatch, batch => { if (!batch && selectedBatchId.value) clearBatchScope() })
  watch(visibleIdsHash, () => {
    if (!expandedTaskIds.value.length) return
    const visibleIds = new Set(visible.value.map(item => item.id))
    const next = expandedTaskIds.value.filter(id => visibleIds.has(id))
    if (next.length !== expandedTaskIds.value.length) {
      expandedTaskIds.value = next
    }
  })

  return {
    view, searchInput, filters, selectedBatch, expandedTaskIds, tasksCollapsed, batches, scopedTasks,
    rows, visible, pageSize: PAGE_SIZE, batchItems, hasActiveFilter, updateSearch,
    openBatchDetails, goOrderTier, goProcessTier, goMaterialTier, toggleTaskTable, clearBatchScope, resetFilters,
  }
}
