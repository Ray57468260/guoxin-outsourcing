<script setup>
import { computed, ref } from 'vue'
import { EditPen, Postcard } from '@element-plus/icons-vue'
import { useAuth } from '../../../composables/useAuth'
import { timeLabel, useOutsourcing } from '../composables/useOutsourcing'
import { reportLabel } from '../utils/processReports'
import { actualQuantity, actualSpec, taskMaterialDetail } from '../utils/outsourcingTaskDetails'
import ProcessingPhotoGallery from './ProcessingPhotoGallery.vue'
import ForgingReportDialog from './ForgingReportDialog.vue'
import DrawingReportDialog from './DrawingReportDialog.vue'
import OutsourcingDetailEditDialog from './OutsourcingDetailEditDialog.vue'
import BatchPhotoCodeDialog from './BatchPhotoCodeDialog.vue'

const { isAdmin, canWrite } = useAuth()
const photoMaterial = ref(null)

const props = defineProps({
  task: { type: Object, required: true },
  items: { type: Array, default: () => [] },
  details: { type: Array, default: null },
})
const { mass, weightUnit, load } = useOutsourcing()
const editingIngotId = ref('')
const selectedIngotId = ref('')
const reportPass = ref(0)
const processReportTitle = computed(() => reportLabel(props.task.process))
const processName = computed(() => (props.task.label || '').replace(/^第\s*\d+\s*道\s*·\s*/, ''))
const drawingOperation = computed(() => props.task.process === 'cold-drawing' && reportPass.value
  ? { process_pass: reportPass.value, sequence: props.task.sequence } : null)

const resolvedDetails = computed(() => {
  const list = props.details || props.items.map(item => taskMaterialDetail(item, props.task))
  return list.map(detail => ({
    ...detail,
    performedTimeText: detail.record ? timeLabel(detail.record.performed_at) : '—',
    specText: actualSpec(detail),
    quantityText: `${actualQuantity(detail)} ${detail.record?.actual_values?.quantity_unit || ''}`.trim(),
    captureSummaries: (detail.captures || []).map(capture => ({
      id: capture.id,
      text: `${timeLabel(capture.uploaded_at)} · ${Object.keys(capture.photos || {}).length} 张 · ${
        capture.archived_at
          ? '已归档'
          : capture.recognition_status === 'manual_saved'
            ? '人工补图'
            : capture.recognition_status === 'rejected'
              ? '需重拍'
              : '待识别'
      }`,
    })),
  }))
})

function openReport(detail) {
  selectedIngotId.value = detail.item.id
  reportPass.value = detail.processPass
}

async function saved() {
  editingIngotId.value = ''
  await load()
}
</script>

<template>
  <section class="task-detail" :aria-label="task.label + '明细与照片'">
    <el-empty v-if="!resolvedDetails.length" description="暂无材料明细" :image-size="60" />
    <div v-for="detail in resolvedDetails" :key="detail.item.id" class="task-material">
      <div class="task-material-heading">
        <div class="task-material-identity">
          <span class="task-step-pill">
            <span class="task-step-seq">第 {{ task.sequence }} 道</span>
            <strong class="task-step-name">{{ processName }}</strong>
          </span>
          <strong class="task-material-code">{{ detail.item.code }}</strong>
          <span class="task-material-spec">{{ detail.item.material }}<template v-if="detail.item.furnace && detail.item.furnace !== detail.item.code"> · 炉号 {{ detail.item.furnace }}</template></span>
          <el-tag :type="detail.record ? 'success' : 'info'">{{ detail.record ? '已完成' : '待加工' }}</el-tag>
          <div class="table-actions task-inline-actions">
            <el-button v-if="isAdmin" class="os-material-edit-btn" :icon="EditPen" @click="editingIngotId = detail.item.id">
              修改
            </el-button>
            <el-button v-if="canWrite" class="os-material-qr-btn" :icon="Postcard" @click="photoMaterial = detail.item">
              二维码
            </el-button>
          </div>
        </div>
      </div>

      <dl class="task-metrics-grid">
        <div><dt>加工厂</dt><dd>{{ detail.record?.factory || task.factory || '未分派' }}</dd></div>
        <div><dt>加工时间</dt><dd>{{ detail.performedTimeText }}</dd></div>
        <div><dt>操作人</dt><dd>{{ detail.record?.operator || '—' }}</dd></div>
        <div><dt>投入（{{ weightUnit }}）</dt><dd>{{ mass(detail.record?.input_weight) }}</dd></div>
        <div><dt>产出（{{ weightUnit }}）</dt><dd>{{ mass(detail.record?.output_weight) }}</dd></div>
        <div><dt>损耗（{{ weightUnit }}）</dt><dd>{{ mass(detail.record?.loss) }}</dd></div>
        <div><dt>成品规格</dt><dd>{{ detail.specText }}</dd></div>
        <div><dt>实际数量</dt><dd>{{ detail.quantityText }}</dd></div>
        <div v-if="detail.operation?.requirements?.quantity != null">
          <dt>数量要求</dt>
          <dd>{{ detail.operation.requirements.quantity }} {{ detail.operation.requirements.quantity_unit }}</dd>
        </div>
      </dl>

      <p v-if="detail.record?.note" class="os-muted task-note">{{ detail.record.note }}</p>
      <ProcessingPhotoGallery
        v-if="processReportTitle || detail.photos.length"
        :photos="detail.photos"
        :report-label="processReportTitle"
        :show-caption="false"
        @open-report="openReport(detail)"
      />
      <p v-for="capture in detail.captureSummaries" :key="capture.id" class="os-muted task-capture-meta">
        {{ capture.text }}
      </p>
    </div>

    <ForgingReportDialog
      v-if="reportPass && ['forging', 'hot-rolling', 'annealing'].includes(task.process)"
      :process="task.process"
      :ingot-id="selectedIngotId"
      :process-pass="reportPass"
      @close="reportPass = 0"
    />
    <DrawingReportDialog
      v-else-if="reportPass && task.process === 'cold-drawing'"
      :ingot-id="selectedIngotId"
      :operation="drawingOperation"
      :process-pass="reportPass"
      @close="reportPass = 0"
    />
    <OutsourcingDetailEditDialog
      v-if="editingIngotId"
      :ingot-id="editingIngotId"
      :sequence="task.sequence"
      @close="editingIngotId = ''"
      @saved="saved"
    />
    <BatchPhotoCodeDialog
      v-if="photoMaterial"
      :batch="{ code: task.order_code, production_order_code: task.production_order_code }"
      :materials="[photoMaterial]"
      @close="photoMaterial = null"
    />
  </section>
</template>

<style scoped>
.task-detail { text-align: left; }

.task-material {
  margin-top: 8px;
  padding: 14px 16px;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  background: #ffffff;
  box-shadow: 0 1px 4px rgba(15, 23, 42, 0.04);
}
.task-material:first-child {
  margin-top: 0;
}

.task-material-heading {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 12px;
  padding-bottom: 10px;
  border-bottom: 1px solid #f1f5f9;
}

.task-material-identity {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}

.task-step-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 10px 3px 4px;
  border-radius: 7px;
  background: #ede9fe;
  border: 1px solid #c4b5fd;
}

.task-step-seq {
  padding: 2px 7px;
  border-radius: 5px;
  background: #7c3aed;
  color: #ffffff;
  font-size: 12px;
  font-weight: 700;
}

.task-step-name {
  color: #4c1d95;
  font-size: 14.5px;
  font-weight: 700;
}

.task-material-code {
  color: #0f172a;
  font-size: 14px;
  font-weight: 700;
}

.task-inline-actions {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-left: 4px;
}

.task-material-spec {
  color: #64748b;
  font-size: 12px;
}

.task-metrics-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px 16px;
  margin: 0;
  font-size: 12.5px;
}

.task-metrics-grid > div {
  display: flex;
  align-items: baseline;
  gap: 8px;
  min-width: 0;
}

.task-metrics-grid dt {
  flex-shrink: 0;
  color: #64748b;
}

.task-metrics-grid dd {
  margin: 0;
  color: #0f172a;
  font-weight: 500;
  overflow-wrap: anywhere;
}

@media (max-width: 760px) {
  .task-metrics-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

.task-note,
.task-capture-meta {
  margin: 8px 0 0;
  font-size: 12px;
}

.os-material-report-btn {
  border-color: #93c5fd !important;
  background: #eff6ff !important;
  color: #1d4ed8 !important;
  font-weight: 600;
}
.os-material-report-btn:hover {
  border-color: #2563eb !important;
  background: #dbeafe !important;
}

.os-material-qr-btn {
  border-color: #cbd5e1 !important;
  background: #ffffff !important;
  color: #334155 !important;
}
.os-material-qr-btn:hover {
  border-color: #0d9488 !important;
  color: #0f766e !important;
}

.os-material-edit-btn {
  border-color: #cbd5e1 !important;
  background: #ffffff !important;
  color: #334155 !important;
}
.os-material-edit-btn:hover {
  border-color: #2563eb !important;
  background: #eff6ff !important;
  color: #1d4ed8 !important;
}
</style>
