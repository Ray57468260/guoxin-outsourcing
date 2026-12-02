<script setup>
import { computed, ref } from 'vue'
import { Box, EditPen } from '@element-plus/icons-vue'
import { useAuth } from '../../../composables/useAuth'
import { useOutsourcing } from '../composables/useOutsourcing'
import { processingDateLabel } from '../utils/outsourcingDates'
import { groupMaterialsByOrder } from '../utils/outsourcingExecution'
import { taskMaterialDetail } from '../utils/outsourcingTaskDetails'
import OutsourcingMaterialTable from './OutsourcingMaterialTable.vue'
import OutsourcingTaskDetail from './OutsourcingTaskDetail.vue'
import OutsourcingDetailEditDialog from './OutsourcingDetailEditDialog.vue'

const props = defineProps({
  tasks: { type: Array, default: () => [] },
  showBatch: Boolean,
  allowAssignment: Boolean,
})
const emit = defineEmits(['assign'])
const { isAdmin } = useAuth()
const { ingots, mass, weightUnit, load } = useOutsourcing()
const expanded = defineModel('expanded', { type: Array, default: () => [] })
const editingTask = ref({ ingotId: '', sequence: 0 })

const expandedSet = computed(() => new Set(expanded.value))
const materialsByOrder = computed(() => groupMaterialsByOrder(ingots.value))

function buildTaskMeta(task, items) {
  const details = items.map(item => taskMaterialDetail(item, task))
  const seen = new Set()
  const photos = []
  for (const detail of details) {
    for (const photo of detail.photos) {
      if (!seen.has(photo.url)) {
        seen.add(photo.url)
        photos.push(photo)
      }
    }
  }
  const statusText = task.status === 'completed'
    ? '已完成'
    : task.status === 'processing'
      ? '部分完成'
      : task.ready_count
        ? '待执行'
        : '未到达'
  const statusTagType = task.status === 'completed'
    ? 'success'
    : task.status === 'processing'
      ? 'primary'
      : 'info'
  return {
    items,
    details,
    photos,
    thumbPhotos: photos.slice(0, 4),
    morePhotoCount: Math.max(0, photos.length - 4),
    previewUrls: photos.map(item => item.url),
    cleanLabel: (task.label || '').replace(/^第\s*\d+\s*道\s*·\s*/, ''),
    statusText,
    statusTagType,
    dateLabel: processingDateLabel(task),
  }
}

const taskMetaMap = computed(() => {
  const map = new Map()
  const groups = materialsByOrder.value
  for (const task of props.tasks) {
    map.set(task.id, buildTaskMeta(task, groups.get(task.order_id) || []))
  }
  return map
})

const EMPTY_META = {
  items: [], details: [], photos: [], thumbPhotos: [], morePhotoCount: 0,
  previewUrls: [], cleanLabel: '', statusText: '未到达', statusTagType: 'info', dateLabel: '—',
}
const metaOf = task => taskMetaMap.value.get(task.id) || EMPTY_META

function rowClassName({ row }) {
  return expandedSet.value.has(row.id) ? 'is-expanded-parent' : ''
}

function toggleTask(task) {
  const next = expandedSet.value.has(task.id)
    ? expanded.value.filter(id => id !== task.id)
    : [...expanded.value, task.id]
  expanded.value = next
}

function openTaskEdit(task) {
  const list = metaOf(task).items
  if (!list.length) return
  if (list.length > 1 && !expandedSet.value.has(task.id)) {
    expanded.value = [...expanded.value, task.id]
  }
  editingTask.value = { ingotId: list[0].id, sequence: task.sequence }
}

async function savedEdit() {
  editingTask.value = { ingotId: '', sequence: 0 }
  await load()
}
</script>

<template>
  <div>
    <el-table
      :data="tasks"
      row-key="id"
      :expand-row-keys="expanded"
      :row-class-name="rowClassName"
      class="table-mini task-table os-process-table"
      size="small"
      stripe
      @row-click="toggleTask"
      @expand-change="(_row, rows) => expanded = rows.map(row => row.id)"
    >
      <el-table-column type="expand" width="40">
        <template #default="{ row }">
          <div v-if="expandedSet.has(row.id)" class="os-execution-detail">
            <OutsourcingMaterialTable
              v-if="allowAssignment"
              :items="metaOf(row).items"
              :sequence="row.sequence"
              :allow-assignment="allowAssignment"
              @assign="emit('assign', $event)"
            />
            <OutsourcingTaskDetail :task="row" :items="metaOf(row).items" :details="metaOf(row).details" />
          </div>
        </template>
      </el-table-column>

      <el-table-column v-if="showBatch" prop="order_code" label="委外批次" min-width="155" />

      <el-table-column v-if="showBatch" label="生产订单" min-width="150">
        <template #default="{ row }">
          {{ row.production_order_code || '未关联' }}
        </template>
      </el-table-column>

      <el-table-column label="工序" min-width="200" align="left" header-align="left">
        <template #default="{ row }">
          <div class="os-process-cell" :class="{ 'is-open': expandedSet.has(row.id) }">
            <span class="os-step-seq-badge">第 {{ row.sequence }} 道</span>
            <strong class="os-process-name" :aria-expanded="expandedSet.has(row.id)" @click.stop="toggleTask(row)">
              {{ metaOf(row).cleanLabel }}
            </strong>
            <el-tag :type="metaOf(row).statusTagType">
              {{ metaOf(row).statusText }}
            </el-tag>
          </div>
        </template>
      </el-table-column>

      <el-table-column prop="factory" label="加工厂" min-width="150" />
      <el-table-column label="加工日期" min-width="125">
        <template #default="{ row }">{{ metaOf(row).dateLabel }}</template>
      </el-table-column>

      <el-table-column label="过程配图" min-width="220">
        <template #default="{ row }">
          <div v-if="metaOf(row).thumbPhotos.length" class="os-step-photos" @click.stop>
            <el-image
              v-for="(photo, index) in metaOf(row).thumbPhotos"
              :key="photo.url"
              :src="photo.url"
              :alt="`${row.label}配图${index + 1}`"
              :preview-src-list="metaOf(row).previewUrls"
              :initial-index="index"
              preview-teleported
              fit="cover"
              lazy
              class="os-step-thumb"
            />
            <span v-if="metaOf(row).morePhotoCount" class="os-step-photo-more">
              +{{ metaOf(row).morePhotoCount }}
            </span>
          </div>
          <span v-else class="os-table-sub">暂无配图</span>
        </template>
      </el-table-column>

      <el-table-column :label="`待加工（${weightUnit}）`" min-width="135">
        <template #default="{ row }">
          <div class="cell-title">{{ mass(row.ready_weight) }}</div>
          <div class="os-table-sub">
            待加工 {{ (row.ready_count) }} · 未达 {{ (row.not_arrived_count) }}
          </div>
        </template>
      </el-table-column>

      <el-table-column :label="`投入 / 产出（${weightUnit}）`" min-width="150">
        <template #default="{ row }">
          {{ mass(row.input_weight) }} / {{ mass(row.output_weight) }}
        </template>
      </el-table-column>

      <el-table-column :label="`损耗（${weightUnit}）`" min-width="105">
        <template #default="{ row }">
          <span :class="{ 'os-warning': row.loss_rate > 5 }">
            {{ mass(row.loss) }}
          </span>
          <div class="os-table-sub">
            {{ row.completed && row.loss_rate != null ? `${(row.loss_rate)}%` : '—' }}
          </div>
        </template>
      </el-table-column>

      <el-table-column label="收得率" width="85">
        <template #default="{ row }">
          {{ row.yield_rate === null ? '—' : `${(row.yield_rate)}%` }}
        </template>
      </el-table-column>

      <el-table-column label="工序进度" width="115">
        <template #default="{ row }">
          {{ row.completion_rate == null ? '—' : `${(row.completion_rate)}%` }}
          <el-progress v-if="row.completion_rate != null" :percentage="row.completion_rate" color="#7c3aed" :show-text="false" :stroke-width="5" />
          <div class="os-table-sub">
            {{ (row.completed) }} / {{ (row.count) }} 项材料
          </div>
        </template>
      </el-table-column>

      <el-table-column label="操作" width="185" fixed="right">
        <template #default="{ row }">
          <div class="table-actions" @click.stop>
            <el-button
              v-if="isAdmin && metaOf(row).items.length"
              class="os-inline-edit-btn"
              :icon="EditPen"
              @click.stop="openTaskEdit(row)"
            >
              修改
            </el-button>
            <el-button
              class="os-drill-material-btn"
              :class="{ 'is-expanded': expandedSet.has(row.id) }"
              :icon="Box"
              :aria-expanded="expandedSet.has(row.id)"
              @click.stop="toggleTask(row)"
            >
              {{ expandedSet.has(row.id) ? '收起' : `明细 (${row.count})` }}
            </el-button>
          </div>
        </template>
      </el-table-column>
    </el-table>

    <OutsourcingDetailEditDialog
      v-if="editingTask.ingotId"
      :ingot-id="editingTask.ingotId"
      :sequence="editingTask.sequence"
      @close="editingTask = { ingotId: '', sequence: 0 }"
      @saved="savedEdit"
    />
  </div>
</template>

<style scoped>
.task-table :deep(.el-table__row) {
  cursor: pointer;
}

/* 已展开父行：深紫左边框 + 浅紫高亮底色，与下方展开详情紧密连成一体 */
.task-table :deep(.el-table__row.is-expanded-parent > td.el-table__cell) {
  background-color: #f5f3ff !important;
  border-top: 2px solid #8b5cf6 !important;
  border-bottom: 1px solid #ddd6fe !important;
}

.task-table :deep(.el-table__row.is-expanded-parent > td.el-table__cell:first-child) {
  border-left: 4px solid #7c3aed !important;
}

/* 展开内容行：紧贴父行下方，左侧同色竖线贯通，底部留出明显间距区分下一道工序 */
.task-table :deep(.el-table__expanded-cell) {
  padding: 0 0 18px 0 !important;
  background-color: #f8fafc !important;
  border-bottom: 1px solid #e2e8f0 !important;
}

.os-execution-detail {
  width: 100%;
  box-sizing: border-box;
  margin: 0 !important;
  padding: 12px 16px 14px 20px !important;
  border: 1px solid #ddd6fe !important;
  border-top: 0 !important;
  border-left: 4px solid #7c3aed !important;
  border-radius: 0 0 10px 10px !important;
  background: #faf8ff !important;
  transform-origin: top center;
  animation: os-expand-reveal 0.22s cubic-bezier(0.16, 1, 0.3, 1);
}

@keyframes os-expand-reveal {
  from {
    opacity: 0;
    transform: translateY(-6px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

.os-process-cell {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.os-step-seq-badge {
  padding: 3px 9px;
  border-radius: 6px;
  background: #ede9fe;
  border: 1px solid #c4b5fd;
  color: #5b21b6;
  font-size: 12.5px;
  font-weight: 700;
}

.os-process-cell.is-open .os-step-seq-badge {
  background: #7c3aed;
  border-color: #7c3aed;
  color: #ffffff;
}

.os-process-name {
  color: #1e1b4b;
  font-size: 15px;
  font-weight: 700;
  letter-spacing: 0.01em;
}

.os-process-name:hover {
  color: #6d28d9;
  text-decoration: underline;
}

.os-inline-edit-btn {
  border-color: #cbd5e1 !important;
  background: #ffffff !important;
  color: #334155 !important;
}
.os-inline-edit-btn:hover {
  border-color: #2563eb !important;
  background: #eff6ff !important;
  color: #1d4ed8 !important;
}

.os-drill-material-btn {
  border-color: #99f6e4 !important;
  background: #f0fdfa !important;
  color: #0f766e !important;
  font-weight: 600;
}
.os-drill-material-btn:hover,
.os-drill-material-btn.is-expanded {
  border-color: #0d9488 !important;
  background: #ccfbf1 !important;
  color: #115e59 !important;
}

.os-step-photos {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-wrap: wrap;
  gap: 6px;
}

.os-step-thumb {
  width: 52px;
  height: 38px;
  border: 1px solid #cbd5e1;
  border-radius: 5px;
  background: #f8fafc;
  cursor: zoom-in;
  transition: transform 0.18s cubic-bezier(0.16, 1, 0.3, 1), border-color 0.18s ease, box-shadow 0.18s ease;
}

.os-step-thumb:hover {
  border-color: #7c3aed;
  transform: translateY(-1.5px) scale(1.06);
  box-shadow: 0 4px 10px rgba(124, 58, 237, 0.16);
}

.os-step-photo-more {
  padding: 2px 6px;
  border-radius: 999px;
  background: #f1f5f9;
  color: #475569;
  font-size: 11px;
  font-weight: 600;
}
</style>
