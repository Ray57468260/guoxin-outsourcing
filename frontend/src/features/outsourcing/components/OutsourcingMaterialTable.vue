<script setup>
import { computed, ref, watch } from 'vue'
import { Box, Camera, CircleCheckFilled, Document, EditPen, OfficeBuilding, Postcard, Van } from '@element-plus/icons-vue'
import { statusLabel, statusTone, timeLabel, useOutsourcing } from '../composables/useOutsourcing'
import { processingDateLabel } from '../utils/outsourcingDates'
import BatchPhotoCodeDialog from './BatchPhotoCodeDialog.vue'
import OutsourcingDetailEditDialog from './OutsourcingDetailEditDialog.vue'
import { useAuth } from '../../../composables/useAuth'

const props = defineProps({ items: { type: Array, default: () => [] }, sequence: { type: Number, default: 0 }, allowAssignment: Boolean, showOrder: Boolean })
const emit = defineEmits(['assign'])
const { mass, weightUnit, load } = useOutsourcing()
const { isAdmin, canWrite } = useAuth()
const photoMaterial = ref(null)
const editingStep = ref({ ingotId: '', sequence: 0 })
const selected = ref([])
const scope = ref('all')
const page = ref(1)
const table = ref(null)
const stage = item => item.completed_steps >= props.sequence ? 'completed' : item.completed_steps === props.sequence - 1 ? 'ready' : 'future'
const stageLabel = item => ({ completed: '已完成', ready: '待执行', future: '前序未完' })[stage(item)]
const filtered = computed(() => props.items.filter(item => !props.sequence || scope.value === 'all' || stage(item) === scope.value))
const visible = computed(() => filtered.value.slice((page.value - 1) * 10, page.value * 10))
const canAssign = item => item.status !== 'completed' && (!props.sequence || stage(item) === 'ready')

function buildRowMeta(row) {
  const seen = new Set()
  const photos = []
  for (const entry of row.records || []) {
    if (props.sequence && entry.sequence !== props.sequence) continue
    for (const url of Object.values(entry.photos || {})) {
      if (!seen.has(url)) {
        seen.add(url)
        photos.push(url)
      }
    }
  }
  for (const capture of row.pending_photos || []) {
    if (props.sequence && capture.operation?.sequence && capture.operation.sequence !== props.sequence) continue
    for (const url of Object.values(capture.photos || {})) {
      if (!seen.has(url)) {
        seen.add(url)
        photos.push(url)
      }
    }
  }
  const recordPhotos = (row.records || []).reduce((sum, entry) => sum + Object.keys(entry.photos || {}).length, 0)
  const pendingPhotos = (row.pending_photos || []).reduce((sum, entry) => sum + Object.keys(entry.photos || {}).length, 0)
  const rec = props.sequence ? (row.records || []).find(entry => entry.sequence === props.sequence) : null
  return {
    photos,
    thumbPhotos: photos.slice(0, 4),
    morePhotoCount: Math.max(0, photos.length - 4),
    record: rec,
    recordSub: rec ? `${rec.factory} · ${timeLabel(rec.performed_at)}` : '',
    dateLabel: processingDateLabel(row),
    evidence: {
      records: row.records?.length || 0,
      photos: recordPhotos + pendingPhotos,
      hasDoc: Boolean(row.quality_document),
    },
  }
}

const rowMetaMap = computed(() => {
  const map = new Map()
  for (const row of visible.value) {
    map.set(row.id, buildRowMeta(row))
  }
  return map
})

const EMPTY_ROW_META = {
  photos: [], thumbPhotos: [], morePhotoCount: 0, record: null,
  recordSub: '', dateLabel: '—', evidence: { records: 0, photos: 0, hasDoc: false },
}
const metaOf = row => rowMetaMap.value.get(row.id) || EMPTY_ROW_META

function openEdit(row, seq = 0) {
  const targetSeq = seq || props.sequence || Math.min((row.completed_steps || 0) + 1, row.steps?.length || 1)
  editingStep.value = { ingotId: row.id, sequence: targetSeq }
}

async function savedEdit() {
  editingStep.value = { ingotId: '', sequence: 0 }
  await load()
}

watch(() => [props.items, scope.value, page.value], () => { selected.value = []; table.value?.clearSelection() })
watch(() => [props.items, scope.value], () => { page.value = 1 })
</script>

<template>
  <div class="os-material-detail">
    <div v-if="sequence || allowAssignment" class="os-card-head">
      <span class="console-panel-title">
        <el-icon><Box /></el-icon>
        <span>材料明细</span>
        <span class="results-count-badge">{{ (filtered.length) }} 项</span>
      </span>
      <el-radio-group v-if="sequence" v-model="scope" aria-label="工序材料范围">
        <el-radio-button value="all">全部</el-radio-button>
        <el-radio-button value="ready">待加工</el-radio-button>
        <el-radio-button value="completed">已完成</el-radio-button>
      </el-radio-group>
      <div v-if="allowAssignment" class="table-actions">
        <span v-if="selected.length" class="os-muted">已选 {{ (selected.length) }} 项</span>
        <el-button type="primary" :icon="Van" :disabled="!selected.length" @click="emit('assign', selected)">
          批量分派工厂
        </el-button>
      </div>
    </div>

    <el-table ref="table" :data="visible" row-key="id" class="table-mini" size="small" stripe @selection-change="selected = $event">
      <el-table-column v-if="allowAssignment" type="selection" :selectable="canAssign" width="42" fixed="left" />
      <el-table-column label="材料编号" min-width="180">
        <template #default="{ row }">
          <div class="os-material-cell">
            <div>
              <strong>{{ row.code }}</strong>
              <div v-if="showOrder && row.furnace && row.furnace !== row.code" class="os-table-sub">炉号 {{ row.furnace }}</div>
            </div>
          </div>
        </template>
      </el-table-column>
      <el-table-column v-if="showOrder" label="批次 / 规格" min-width="175">
        <template #default="{ row }">
          <div>{{ row.order_code }}</div>
          <div class="os-table-sub">{{ row.material }} · {{ row.product }}</div>
        </template>
      </el-table-column>
      <el-table-column label="工序进度" min-width="255">
        <template #default="{ row }">
          <div v-if="row.step_labels?.length" class="os-step-chain">
            <template v-for="(stepName, idx) in row.step_labels" :key="idx">
              <span
                :class="[
                  'os-step-node',
                  idx < row.completed_steps ? 'is-done' : idx === row.completed_steps ? 'is-active' : 'is-todo',
                  { 'is-clickable': isAdmin },
                ]"
                @click.stop="isAdmin && openEdit(row, idx + 1)"
              >
                <i class="os-step-dot" />
                <span>{{ stepName }}</span>
              </span>
              <span v-if="idx < row.step_labels.length - 1" class="os-step-arrow">→</span>
            </template>
          </div>
          <div v-else>
            <el-tag v-if="sequence" :type="stage(row) === 'completed' ? 'success' : 'info'">{{ stageLabel(row) }}</el-tag>
            <el-tag v-else :type="statusTone(row.status)">{{ statusLabel(row.status) }}</el-tag>
          </div>
        </template>
      </el-table-column>
      <el-table-column label="过程配图" min-width="210">
        <template #default="{ row }">
          <div v-if="metaOf(row).thumbPhotos.length" class="os-step-photos" @click.stop>
            <el-image
              v-for="(url, index) in metaOf(row).thumbPhotos"
              :key="url"
              :src="url"
              :alt="`${row.code}配图${index + 1}`"
              :preview-src-list="metaOf(row).photos"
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
      <el-table-column v-if="!sequence" label="加工日期" min-width="150">
        <template #default="{ row }">{{ metaOf(row).dateLabel }}</template>
      </el-table-column>
      <el-table-column label="受托工厂" min-width="175">
        <template #default="{ row }">
          <div class="os-factory-cell">
            <span class="os-factory-badge">
              <el-icon><OfficeBuilding /></el-icon>
              <span>{{ row.factory || '待分派' }}</span>
            </span>
            <el-button
              v-if="allowAssignment && canAssign(row)"
              size="small"
              type="primary"
              plain
              :icon="Van"
              @click.stop="emit('assign', [row])"
            >
              分派
            </el-button>
          </div>
        </template>
      </el-table-column>
      <el-table-column :label="`当前重量（${weightUnit}）`" min-width="115">
        <template #default="{ row }">{{ mass(row.current_weight) }}</template>
      </el-table-column>
      <el-table-column v-if="sequence" :label="`本道投入 / 产出（${weightUnit}）`" min-width="165">
        <template #default="{ row }">
          <template v-if="metaOf(row).record">
            {{ mass(metaOf(row).record.input_weight) }} / {{ mass(metaOf(row).record.output_weight) }}
            <div class="os-table-sub">{{ metaOf(row).recordSub }}</div>
          </template>
          <span v-else>—</span>
        </template>
      </el-table-column>
      <el-table-column :label="`损耗（${weightUnit}）`" min-width="105">
        <template #default="{ row }">{{ mass(row.loss) }}</template>
      </el-table-column>
      <el-table-column label="履历归档" min-width="145">
        <template #default="{ row }">
          <div class="os-evidence-pills">
            <span class="os-evidence-pill" :class="{ 'has-data': metaOf(row).evidence.photos > 0 }">
              <el-icon><Camera /></el-icon>
              {{ metaOf(row).evidence.photos }}
            </span>
            <span class="os-evidence-pill" :class="{ 'has-data': metaOf(row).evidence.records > 0 }">
              <el-icon><CircleCheckFilled /></el-icon>
              {{ metaOf(row).evidence.records }} 道
            </span>
            <span v-if="metaOf(row).evidence.hasDoc" class="os-evidence-pill is-pdf" title="含质量控制文件 PDF">
              <el-icon><Document /></el-icon>
              PDF
            </span>
          </div>
        </template>
      </el-table-column>
      <el-table-column v-if="canWrite || isAdmin" label="操作" width="180" fixed="right">
        <template #default="{ row }">
          <div class="table-actions" @click.stop>
            <el-button v-if="isAdmin" class="os-inline-edit-btn" :icon="EditPen" @click.stop="openEdit(row)">
              修改
            </el-button>
            <el-button v-if="canWrite" class="os-material-qr-btn" :icon="Postcard" @click.stop="photoMaterial = row">
              二维码
            </el-button>
          </div>
        </template>
      </el-table-column>
    </el-table>

    <BatchPhotoCodeDialog
      v-if="photoMaterial"
      :batch="{ code: photoMaterial.order_code, production_order_code: photoMaterial.production_order_code }"
      :materials="[photoMaterial]"
      @close="photoMaterial = null"
    />
    <OutsourcingDetailEditDialog
      v-if="editingStep.ingotId"
      :ingot-id="editingStep.ingotId"
      :sequence="editingStep.sequence"
      @close="editingStep = { ingotId: '', sequence: 0 }"
      @saved="savedEdit"
    />
    <div v-if="filtered.length > 10" class="table-pager">
      <TablePagination v-model:current-page="page" :total="filtered.length" :page-size="10" layout="total, prev, pager, next" />
    </div>
  </div>
</template>

<style scoped>
.os-material-detail > .os-card-head {
  margin-bottom: 12px;
  padding-bottom: 8px;
  border-bottom: 1px solid #99f6e4;
}

.os-material-cell {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  text-align: left;
}

.os-material-main-line {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.os-inline-actions {
  display: inline-flex;
  align-items: center;
  gap: 4px;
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

.os-material-qr-btn {
  border-color: #99f6e4 !important;
  background: #f0fdfa !important;
  color: #0f766e !important;
  font-weight: 600;
}
.os-material-qr-btn:hover {
  border-color: #0d9488 !important;
  background: #ccfbf1 !important;
  color: #115e59 !important;
}

.os-step-chain {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
  justify-content: center;
}

.os-step-node {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11.5px;
  line-height: 1.4;
  border: 1px solid #e2e8f0;
  background: #f8fafc;
  color: #64748b;
}

.os-step-node.is-clickable {
  cursor: pointer;
}
.os-step-node.is-clickable:hover {
  border-color: #2563eb;
}

.os-step-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
}

.os-step-node.is-done {
  background: #f0fdf4;
  border-color: #bbf7d0;
  color: #15803d;
}

.os-step-node.is-active {
  background: #eff6ff;
  border-color: #93c5fd;
  color: #1d4ed8;
  font-weight: 600;
}

.os-step-arrow {
  color: #cbd5e1;
  font-size: 11px;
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
}

.os-step-photo-more {
  padding: 2px 6px;
  border-radius: 999px;
  background: #f1f5f9;
  color: #475569;
  font-size: 11px;
  font-weight: 600;
}

.os-factory-cell {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-wrap: wrap;
  gap: 6px;
}

.os-factory-badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: #334155;
  font-size: 12.5px;
}

.os-factory-badge .el-icon {
  color: #64748b;
}

.os-evidence-pills {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-wrap: wrap;
  gap: 5px;
}

.os-evidence-pill {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 8px;
  border-radius: 999px;
  border: 1px solid #e2e8f0;
  background: #f8fafc;
  color: #94a3b8;
  font-size: 11.5px;
  transition: all 0.15s ease;
}

.os-evidence-pill.has-data {
  border-color: #bfdbfe;
  background: #eff6ff;
  color: #2563eb;
  font-weight: 600;
}

.os-evidence-pill.is-pdf {
  border-color: #bbf7d0;
  background: #f0fdf4;
  color: #15803d;
  font-weight: 600;
}
</style>
