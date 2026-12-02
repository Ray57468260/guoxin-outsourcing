<script setup>
import { computed, ref } from 'vue'
import { ArrowDown, ArrowLeft, Document, Postcard, RefreshLeft, Search } from '@element-plus/icons-vue'
import { useAuth } from '../../../composables/useAuth'
import { useOutsourcing } from '../composables/useOutsourcing'
import { useOutsourcingExecution } from '../composables/useOutsourcingExecution'
import OutsourcingBatchTable from './OutsourcingBatchTable.vue'
import OutsourcingTaskTable from './OutsourcingTaskTable.vue'
import OutsourcingScope from './OutsourcingScope.vue'
import BatchPhotoCodeDialog from './BatchPhotoCodeDialog.vue'

defineProps({ allowAssignment: Boolean })
const emit = defineEmits(['production'])
const { state, ingots, selectOrder } = useOutsourcing()
const { canWrite } = useAuth()
const codeBatch = ref(null)
const {
  view, searchInput, filters, selectedBatch, expandedTaskIds, tasksCollapsed, scopedTasks,
  rows, visible, pageSize, batchItems, hasActiveFilter, updateSearch,
  openBatchDetails, toggleTaskTable, clearBatchScope, resetFilters,
} = useOutsourcingExecution({ state, ingots, selectOrder })
const codeMaterials = computed(() => codeBatch.value ? batchItems(codeBatch.value) : [])

function openProduction(batch) {
  emit('production', { ...batch, items: batchItems(batch) })
}
</script>

<template>
  <div class="os-workspace-filters">
    <OutsourcingScope>
      <template #left>
        <el-input
          v-model="searchInput"
          aria-label="搜索委外批次或工序"
          clearable
          placeholder="搜索批次 / 材料编号 / 生产订单 / 工序…"
          :prefix-icon="Search"
          @input="updateSearch"
        />
      </template>
      <template #filters>
        <div class="os-secondary-filters" aria-label="附加筛选条件">
          <div class="os-filter-field">
            <el-select v-model="filters.factory" aria-label="加工工厂筛选" clearable placeholder="全部受托工厂">
              <el-option v-for="factory in state.data?.factories || []" :key="factory" :label="factory" :value="factory" />
            </el-select>
          </div>
          <div class="os-filter-field">
            <el-select v-model="filters.status" aria-label="加工状态筛选" clearable placeholder="全部状态">
              <el-option label="待执行 / 未开工" value="waiting" />
              <el-option :label="view === 'tasks' ? '部分完成' : '加工中'" value="processing" />
              <el-option label="已完成" value="completed" />
            </el-select>
          </div>
          <div class="os-filter-field">
            <div class="os-date-controls">
              <el-select v-model="filters.dateField" aria-label="时间筛选依据">
                <el-option label="实际加工日期" value="processing" />
                <el-option label="计划交期" value="due_date" />
              </el-select>
              <el-date-picker
                v-model="filters.dateRange"
                type="daterange"
                value-format="YYYY-MM-DD"
                start-placeholder="开始日期"
                end-placeholder="结束日期"
                range-separator="至"
                aria-label="时间范围筛选"
                class="os-date-filter"
              />
            </div>
          </div>
        </div>
      </template>
      <template #extra>
        <el-button :icon="RefreshLeft" :disabled="!hasActiveFilter || state.loading" @click="resetFilters">重置</el-button>
      </template>
    </OutsourcingScope>
  </div>

  <slot name="summary" />

  <el-card v-if="ingots.length" shadow="never" class="os-execution-card" :class="`is-layer-${view}`">
    <Transition name="os-banner-fade">
      <section v-if="view === 'tasks' && selectedBatch" class="os-parent-order-banner" aria-label="当前委外批次与订单" @click="toggleTaskTable">
        <div class="os-parent-order-head">
          <div class="os-parent-order-title">
            <button
              type="button"
              class="os-parent-order-toggle"
              :aria-label="tasksCollapsed ? '展开工序表格' : '收起工序表格'"
              :aria-expanded="!tasksCollapsed"
              @click.stop="toggleTaskTable"
            >
              <el-icon :class="{ 'is-collapsed': tasksCollapsed }"><ArrowDown /></el-icon>
            </button>
            <h3>{{ selectedBatch.code }}</h3>
            <span class="os-parent-order-sub">
              {{ scopedTasks.length }} 道工序 · {{ selectedBatch.completed }}/{{ selectedBatch.count }} 完工
            </span>
            <div class="table-actions" @click.stop>
              <el-button
                class="os-order-action-btn"
                :icon="Document"
                @click="openProduction(selectedBatch)"
              >
                查看订单
              </el-button>
              <el-button v-if="canWrite" :icon="Postcard" @click="codeBatch = selectedBatch">二维码管理</el-button>
              <el-button class="os-back-order-btn" :icon="ArrowLeft" @click="clearBatchScope">全部批次</el-button>
            </div>
          </div>
        </div>
        <dl class="os-table-context-fields">
          <div><dt>生产订单</dt><dd>{{ selectedBatch.production_order_code || '—' }}</dd></div>
          <div><dt>批号</dt><dd>{{ selectedBatch.production_batch || '—' }}</dd></div>
          <div><dt>客户</dt><dd>{{ selectedBatch.customer || '—' }}</dd></div>
          <div><dt>产品</dt><dd>{{ selectedBatch.product || '—' }}</dd></div>
          <div><dt>材质</dt><dd>{{ selectedBatch.material || '—' }}</dd></div>
          <div><dt>交期</dt><dd>{{ selectedBatch.due_date || '—' }}</dd></div>
        </dl>
      </section>
    </Transition>

    <Transition name="os-layer-switch" mode="out-in">
      <OutsourcingBatchTable
        v-if="view === 'batches'"
        key="batches"
        :batches="visible"
        @open="openBatchDetails"
        @production="openProduction"
        @codes="codeBatch = $event"
      />

      <div
        v-else-if="view === 'tasks'"
        key="tasks"
        v-show="!tasksCollapsed"
      >
        <OutsourcingTaskTable
          v-model:expanded="expandedTaskIds"
          :tasks="visible"
          :show-batch="!selectedBatch"
          :allow-assignment="allowAssignment"
        />
      </div>
    </Transition>

    <div v-if="rows.length > pageSize && (view !== 'tasks' || !tasksCollapsed)" class="table-pager">
      <TablePagination v-model:current-page="filters.page" :total="rows.length" :page-size="pageSize" layout="total, prev, pager, next" />
    </div>
  </el-card>
  <BatchPhotoCodeDialog v-if="codeBatch" :batch="codeBatch" :materials="codeMaterials" @close="codeBatch = null" />
</template>

<style scoped>
.os-workspace-filters :deep(.os-scope-bar) {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
}
.os-workspace-filters :deep(.os-scope-left) {
  display: grid;
  grid-template-columns: minmax(220px, 0.9fr) minmax(240px, 1.1fr);
}
.os-workspace-filters :deep(.os-scope-card) { background: #fff; }
.os-workspace-filters :deep(.os-order-select-label .el-icon) { display: none; }
.os-workspace-filters :deep(.os-order-select .el-select) { width: 100%; min-width: 0; }
.os-workspace-filters :deep(.os-date-filter) { width: 100%; min-width: 0; box-sizing: border-box; }
.os-secondary-filters {
  display: grid;
  grid-template-columns: minmax(150px, 1fr) minmax(130px, 0.7fr) minmax(380px, 2fr);
  gap: 12px;
  padding: 10px 18px 12px;
  border-top: 1px solid #edf1f5;
  background: #fafbfc;
}
.os-filter-field { min-width: 0; }
.os-date-controls { display: grid; grid-template-columns: 130px minmax(0, 1fr); gap: 8px; }
@media (max-width: 1100px) {
  .os-workspace-filters :deep(.os-scope-bar) { grid-template-columns: minmax(0, 1fr); }
  .os-secondary-filters { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .os-filter-field:last-child { grid-column: 1 / -1; }
}
@media (max-width: 680px) {
  .os-workspace-filters :deep(.os-scope-bar),
  .os-workspace-filters :deep(.os-scope-left),
  .os-secondary-filters,
  .os-date-controls { grid-template-columns: minmax(0, 1fr); }
}

.os-execution-card.is-layer-batches {
  border-top: 2px solid #2563eb !important;
}
.os-execution-card.is-layer-tasks {
  border-top: 2px solid #7c3aed !important;
}

:deep(.os-order-action-btn) {
  border-color: #93c5fd !important;
  background: #eff6ff !important;
  color: #1d4ed8 !important;
  font-weight: 600;
}
:deep(.os-order-action-btn:hover) {
  border-color: #2563eb !important;
  background: #dbeafe !important;
  color: #1e40af !important;
}
.os-parent-order-banner {
  cursor: pointer;
  margin-bottom: 12px;
  padding: 10px 14px;
  border: 1px solid #dbeafe;
  border-left: 3px solid #2563eb;
  border-radius: 8px;
  background: #f8fbff;
}

.os-parent-order-banner:hover {
  border-color: #93c5fd;
}

.os-parent-order-toggle {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  padding: 4px;
  border: 0;
  border-radius: 50%;
  background: transparent;
  color: #64748b;
  cursor: pointer;
}
.os-parent-order-toggle:focus-visible {
  outline: 2px solid #2563eb;
  outline-offset: 2px;
}
.os-parent-order-toggle .el-icon {
  transition: transform 0.16s ease;
}
.os-parent-order-toggle .is-collapsed {
  transform: rotate(-90deg);
}

.os-parent-order-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 8px;
}

.os-parent-order-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 10px;
}

.os-parent-order-title h3 {
  margin: 0;
  color: #1e3a8a;
  font-size: 14.5px;
  font-weight: 700;
}

.os-parent-order-sub {
  color: #64748b;
  font-size: 12px;
}

.os-back-order-btn {
  margin-left: 4px;
  border-color: #cbd5e1 !important;
  color: #334155 !important;
}

.os-table-context-fields {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 8px;
  margin: 0;
  font-size: 12px;
}
.os-table-context-fields > div {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 9px;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
  background: #ffffff;
  min-width: 0;
}
.os-table-context-fields dt { flex-shrink: 0; color: #64748b; }
.os-table-context-fields dd { margin: 0; color: #0f172a; font-weight: 600; overflow-wrap: anywhere; }

.os-layer-switch-enter-active,
.os-layer-switch-leave-active {
  transition: opacity 0.18s cubic-bezier(0.16, 1, 0.3, 1), transform 0.18s cubic-bezier(0.16, 1, 0.3, 1);
}
.os-layer-switch-enter-from {
  opacity: 0;
  transform: translateY(6px);
}
.os-layer-switch-leave-to {
  opacity: 0;
  transform: translateY(-4px);
}

.os-banner-fade-enter-active,
.os-banner-fade-leave-active {
  transition: opacity 0.2s ease, transform 0.2s cubic-bezier(0.16, 1, 0.3, 1);
}
.os-banner-fade-enter-from,
.os-banner-fade-leave-to {
  opacity: 0;
  transform: translateY(-6px);
}
</style>
