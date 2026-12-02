<script setup>
import { ref, toRef } from 'vue'
import { Check, Document, Loading, Plus, UploadFilled } from '@element-plus/icons-vue'
import AiIcon from '../../../components/common/AiIcon.vue'
import { usePdfImport } from '../composables/usePdfImport'
import { formatSize } from '../../../utils'
import { useOutsourcing } from '../composables/useOutsourcing'
import { useUi } from '../../../composables/useUi'
import SolutionTreatmentRequirements from './SolutionTreatmentRequirements.vue'

const props = defineProps({ open: Boolean })
const emit = defineEmits(['close', 'created'])
const { state } = useOutsourcing()
const { notify } = useUi()
const fileInput = ref(null)
const dragging = ref(false)
const { qualityFile, job, result, draft, busy, saving, errorText, originalUrl,
  progress, progressText, selectFile: uploadFile, recognize, confirm } = usePdfImport(toRef(props, 'open'))
const productionFields = [
  ['code', '生产订单号'], ['customer', '客户'], ['product', '产品'],
  ['material', '材质'], ['batch', '生产批次'],
]

async function chooseFile(event) {
  const file = event.target.files[0]
  event.target.value = ''
  await selectFile(file)
}

async function dropFile(event) {
  dragging.value = false
  if (event.dataTransfer.files.length !== 1) {
    notify('请一次上传一份PDF质量文件。', 'warning')
    return
  }
  await selectFile(event.dataTransfer.files[0])
}

async function selectFile(file) {
  if (!file || busy.value || saving.value) return
  if (!file.name.toLowerCase().endsWith('.pdf') || file.size > 50 * 1024 * 1024) {
    notify('请上传不超过50MB的PDF质量文件。', 'warning')
    return
  }
  dragging.value = false
  await uploadFile(file)
}

function addMaterial() {
  draft.value.materials.push({ code: '', furnace: '', initial_weight: null, current_weight: null, produced_date: null })
}

function addOperation() {
  draft.value.operations.push({ process: '', factory: '', requirements: {}, records: [] })
}

function addRecord(operation) {
  operation.records.push({ material_code: '', date: '', input_weight: null, output_weight: null, operator: '', pages: [], note: '', values: {} })
}

function updatePages(record, value) {
  record.pages = value.split(/[,，\s]+/).filter(Boolean).map(Number)
}

async function save() {
  const data = await confirm()
  if (data) {
    notify(data.detail, 'success')
    emit('created', data)
  } else {
    notify(errorText.value, 'error')
  }
}
</script>

<template>
  <el-dialog
    :model-value="open"
    title="上传PDF录入"
    :width="draft ? 'min(1100px, 96vw)' : 'min(720px, 94vw)'"
    top="6vh"
    class="pdf-import-dialog"
    :close-on-click-modal="false"
    :close-on-press-escape="!saving && (!busy || !!job)"
    :show-close="!saving && (!busy || !!job)"
    @close="emit('close')"
  >
    <template #header="{ titleId }">
      <div class="pdf-dialog-heading">
        <span class="pdf-heading-icon"><el-icon><Document /></el-icon></span>
        <div>
          <h2 :id="titleId">上传 PDF 录入</h2>
        </div>
      </div>
    </template>

    <ol class="pdf-import-steps" aria-label="PDF录入步骤">
      <li :class="{ active: !qualityFile, complete: qualityFile }" :aria-current="!qualityFile ? 'step' : undefined">
        <span><el-icon v-if="qualityFile"><Check /></el-icon><template v-else>1</template></span>上传文件
      </li>
      <li :class="{ active: qualityFile && !draft, complete: draft }" :aria-current="qualityFile && !draft ? 'step' : undefined">
        <span><el-icon v-if="draft"><Check /></el-icon><template v-else>2</template></span>AI 识别
      </li>
      <li :class="{ active: draft }" :aria-current="draft ? 'step' : undefined"><span>3</span>核对录入</li>
    </ol>

    <input ref="fileInput" class="pdf-file-input" type="file" accept="application/pdf,.pdf" aria-label="识别质量PDF" :disabled="busy || saving" @change="chooseFile" />
    <div
      v-if="!qualityFile"
      class="pdf-dropzone"
      :class="{ 'is-dragging': dragging }"
      @dragover.prevent="dragging = true"
      @dragleave.prevent="dragging = false"
      @drop.prevent="dropFile"
    >
      <span class="pdf-upload-icon"><el-icon><UploadFilled /></el-icon></span>
      <h3>{{ dragging ? '松开以开始识别' : '拖入或选择质量控制文件 PDF' }}</h3>
      <p>单个文件不超过 50 MB</p>
      <el-button class="ai-btn" :icon="AiIcon" @click="fileInput.click()">选择 PDF 并识别</el-button>
    </div>

    <div v-else class="pdf-file-card">
      <span class="pdf-file-badge">PDF</span>
      <div class="pdf-file-info">
        <strong :title="qualityFile.name">{{ qualityFile.name }}</strong>
        <span>{{ formatSize(qualityFile.size) }}<template v-if="result"> · {{ result.page_count }} 页</template></span>
      </div>
      <div class="table-actions pdf-file-actions">
        <el-link class="table-link" underline="hover" :href="originalUrl" target="_blank" rel="noopener">查看原件</el-link>
        <el-button v-if="!busy" :disabled="saving" @click="fileInput.click()">更换文件</el-button>
        <el-button v-if="!busy && !draft" class="ai-btn" :icon="AiIcon" :disabled="saving" @click="recognize">{{ job?.state === 'failed' ? '重试识别' : '继续查看' }}</el-button>
      </div>
    </div>

    <div v-if="busy" class="pdf-recognizing" role="status" aria-live="polite">
      <span class="ai-pulse-dot" />
      <el-icon class="is-loading"><Loading /></el-icon>
      <div class="pdf-progress-content">
        <strong>{{ progressText }}</strong>
        <el-progress v-if="job" :percentage="progress" :stroke-width="6" :show-text="false" />
        <p v-if="job">已读取 {{ job.completed_pages }} / {{ job.page_count }} 页 · 可关闭窗口，稍后继续查看</p>
        <p v-else>原件上传后将在后台识别，请稍候…</p>
      </div>
    </div>
    <el-alert v-if="errorText" class="pdf-error" :title="errorText" type="error" :closable="false" show-icon />

    <el-form v-if="draft" label-position="top" :disabled="saving" class="pdf-review-form" @submit.prevent="save">
      <div class="pdf-review-summary">
        <span><el-icon><Check /></el-icon>识别完成</span>
        <span>{{ draft.materials.length }} 项材料 · {{ draft.operations.length }} 道工序</span>
      </div>
      <el-alert v-if="draft.warnings.length" title="以下内容需要核对" type="warning" :closable="false" show-icon>
        <ul class="pdf-warning-list"><li v-for="(warning, index) in draft.warnings" :key="index">{{ warning }}</li></ul>
      </el-alert>
      <section class="pdf-review-section">
        <div class="pdf-section-heading"><h3>订单与委外批次</h3></div>
        <div class="pdf-field-grid">
          <el-form-item v-for="[key, label] in productionFields" :key="key" :label="label" :required="key !== 'customer'">
            <el-input v-model="draft.production[key]" :aria-label="`PDF${label}`" />
          </el-form-item>
          <el-form-item label="委外批次号" required><el-input v-model="draft.batch_code" aria-label="PDF委外批次号" /></el-form-item>
          <el-form-item label="订单计划重量（kg）" required><el-input v-model="draft.production.quantity" aria-label="PDF计划重量" placeholder="仅填写订单计划重量" /></el-form-item>
          <el-form-item label="计划完成日期" required><el-date-picker v-model="draft.production.due_date" aria-label="PDF计划完成日期" value-format="YYYY-MM-DD" /></el-form-item>
        </div>
      </section>

      <section class="pdf-review-section">
        <div class="pdf-section-heading">
          <h3>材料 <span class="pdf-count">{{ draft.materials.length }}</span></h3>
          <el-button :icon="Plus" :disabled="draft.materials.length >= 200" @click="addMaterial">补充材料</el-button>
        </div>
        <el-table :data="draft.materials" size="small" border>
          <el-table-column label="材料编号" min-width="155"><template #default="{ row, $index }"><el-input v-model="row.code" :aria-label="`PDF材料${$index + 1}编号`" /></template></el-table-column>
          <el-table-column label="炉号" min-width="145"><template #default="{ row, $index }"><el-input v-model="row.furnace" :aria-label="`PDF材料${$index + 1}炉号`" /></template></el-table-column>
          <el-table-column label="出厂重量（kg，可缺省）" min-width="150"><template #default="{ row, $index }"><el-input v-model="row.initial_weight" :aria-label="`PDF材料${$index + 1}出厂重量`" placeholder="原件未提供则留空" /></template></el-table-column>
          <el-table-column label="当前实际重量（kg）" min-width="150"><template #default="{ row, $index }"><el-input v-model="row.current_weight" :aria-label="`PDF材料${$index + 1}当前重量`" /></template></el-table-column>
          <el-table-column label="生产日期（选填）" min-width="155"><template #default="{ row, $index }"><el-date-picker v-model="row.produced_date" :aria-label="`PDF材料${$index + 1}生产日期`" value-format="YYYY-MM-DD" /></template></el-table-column>
          <el-table-column label="操作" width="70"><template #default="{ $index }"><el-button @click="draft.materials.splice($index, 1)">移除</el-button></template></el-table-column>
        </el-table>
      </section>

      <section class="pdf-review-section">
        <div class="pdf-section-heading">
          <h3>工艺路线与加工记录 <span class="pdf-count">{{ draft.operations.length }}</span></h3>
          <el-button :icon="Plus" :disabled="draft.operations.length >= 50" @click="addOperation">补充工序</el-button>
        </div>
        <section v-for="(operation, index) in draft.operations" :key="index" class="pdf-operation">
          <div class="pdf-operation-heading">
            <strong class="pdf-operation-number">{{ String(index + 1).padStart(2, '0') }}</strong>
            <el-select v-model="operation.process" :aria-label="`PDF第${index + 1}道工序`" placeholder="核对工序">
              <el-option v-for="(label, key) in state.data?.processes || {}" :key="key" :label="label" :value="key" />
            </el-select>
            <el-input v-model="operation.factory" :aria-label="`PDF第${index + 1}道加工厂`" placeholder="原件加工厂（首道或已有记录时必填）" />
            <el-button @click="draft.operations.splice(index, 1)">移除工序</el-button>
          </div>
          <div class="pdf-field-grid">
            <SolutionTreatmentRequirements v-if="operation.process === 'annealing'" :form="operation.requirements" />
            <template v-else>
              <el-form-item label="加工前规格"><el-input v-model="operation.requirements.input_spec" /></el-form-item>
              <el-form-item label="加工后规格要求"><el-input v-model="operation.requirements.output_spec" /></el-form-item>
            </template>
          </div>
          <div v-for="(record, recordIndex) in operation.records" :key="recordIndex" class="pdf-record">
            <div class="pdf-record-heading"><strong>加工记录 {{ recordIndex + 1 }}</strong><el-button @click="operation.records.splice(recordIndex, 1)">移除履历</el-button></div>
            <div class="pdf-field-grid">
              <el-form-item label="对应材料" required>
                <el-select v-model="record.material_code" :aria-label="`第${index + 1}道记录${recordIndex + 1}材料`" placeholder="核对对应材料">
                  <el-option v-for="material in draft.materials" :key="material.code" :label="material.code || '未填写编号'" :value="material.code" />
                </el-select>
              </el-form-item>
              <el-form-item label="实际加工日期" required><el-date-picker v-model="record.date" value-format="YYYY-MM-DD" :aria-label="`第${index + 1}道记录${recordIndex + 1}日期`" /></el-form-item>
              <el-form-item label="原件页码（逗号分隔）" required>
                <el-input :model-value="record.pages.join(',')" :aria-label="`第${index + 1}道记录${recordIndex + 1}页码`" @update:model-value="updatePages(record, $event)" />
                <el-link v-if="record.pages.length" class="table-link" underline="hover" :href="`${originalUrl}#page=${record.pages[0]}`" target="_blank" rel="noopener">对照原页</el-link>
              </el-form-item>
              <el-form-item label="原件操作人"><el-input v-model="record.operator" placeholder="无签名则留空" /></el-form-item>
              <el-form-item label="投入重量（kg，可缺省）"><el-input v-model="record.input_weight" /></el-form-item>
              <el-form-item label="产出重量（kg，可缺省）"><el-input v-model="record.output_weight" /></el-form-item>
              <el-form-item v-for="(_value, key) in record.values" :key="key" :label="result?.field_labels?.[key] || key">
                <el-input v-model="record.values[key]" :aria-label="`第${index + 1}道${key}`" />
              </el-form-item>
            </div>
            <el-form-item label="原件记录摘要"><el-input v-model="record.note" type="textarea" :rows="2" maxlength="500" /></el-form-item>
          </div>
          <el-button :icon="Plus" @click="addRecord(operation)">补充原件加工记录</el-button>
      </section>
      </section>

      <section v-if="draft.quality_results.length" class="pdf-review-section">
        <div class="pdf-section-heading"><h3>原件检验结果</h3></div>
        <el-table :data="draft.quality_results" size="small" border>
          <el-table-column label="项目" min-width="150"><template #default="{ row }"><el-input v-model="row.label" /></template></el-table-column>
          <el-table-column label="结果" min-width="260"><template #default="{ row }"><el-input v-model="row.value" /></template></el-table-column>
          <el-table-column label="原件页码" width="110"><template #default="{ row }"><el-input v-model="row.page" /></template></el-table-column>
        </el-table>
      </section>
    </el-form>
    <template #footer>
      <div class="pdf-dialog-footer">
        <span />
        <div class="table-actions">
          <el-button :disabled="saving || (busy && !job)" @click="emit('close')">{{ busy ? '稍后查看' : '关闭' }}</el-button>
          <el-button v-if="draft" type="primary" :loading="saving" :disabled="busy" @click="save">确认录入</el-button>
        </div>
      </div>
    </template>
  </el-dialog>
</template>

<style scoped>
:global(.pdf-import-dialog) {
  display: flex;
  flex-direction: column;
  max-height: 88vh;
  margin-bottom: 0;
  background: #fff;
}
:global(.pdf-import-dialog .el-dialog__body) { overflow-y: auto; padding: 24px !important; min-height: 0; }
:global(.pdf-import-dialog .el-dialog__header),
:global(.pdf-import-dialog .el-dialog__footer) { flex-shrink: 0; }
.pdf-dialog-heading, .pdf-file-card, .pdf-recognizing,
.pdf-section-heading, .pdf-record-heading, .pdf-dialog-footer {
  display: flex;
  align-items: center;
  gap: 12px;
}
.pdf-dialog-heading h2 { margin: 0; font-size: 18px; font-weight: 600; color: #1e293b; }
.pdf-dialog-heading p { margin: 5px 0 0; color: #64748b; font-size: 12px; font-weight: 400; }
.pdf-heading-icon {
  display: grid;
  place-items: center;
  width: 42px;
  height: 42px;
  border: 1px solid #dbeafe;
  border-radius: 12px;
  background: #eff6ff;
  color: #2563eb;
  font-size: 23px;
}
.pdf-import-steps {
  display: flex;
  justify-content: center;
  gap: 32px;
  margin: 0 0 24px;
  padding: 0;
  list-style: none;
}
.pdf-import-steps li { display: flex; align-items: center; gap: 8px; color: #94a3b8; font-size: 12px; }
.pdf-import-steps li > span {
  display: grid;
  place-items: center;
  width: 24px;
  height: 24px;
  border-radius: 50%;
  background: #f1f5f9;
  font-size: 12px;
}
.pdf-import-steps .active { color: #1d4ed8; font-weight: 600; }
.pdf-import-steps .active > span { color: #fff; background: #2563eb; }
.pdf-import-steps .complete { color: #475569; }
.pdf-import-steps .complete > span { color: #2563eb; background: #eff6ff; }
.pdf-file-input { display: none; }
.pdf-dropzone {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 32px 20px;
  border: 1px dashed #b6c9e4;
  border-radius: 14px;
  background: linear-gradient(180deg, #f7faff, #fcfdff);
  text-align: center;
  transition: border-color .2s, background .2s;
}
.pdf-dropzone.is-dragging { border-color: #2563eb; background: #eff6ff; }
.pdf-upload-icon {
  display: grid;
  place-items: center;
  width: 64px;
  height: 64px;
  margin-bottom: 18px;
  border: 1px solid #dbeafe;
  border-radius: 18px;
  background: #fff;
  box-shadow: 0 5px 15px #2563eb0a;
  color: #3b82f6;
  font-size: 32px;
}
.pdf-dropzone h3 { margin: 0; font-size: 17px; font-weight: 600; color: #1e293b; }
.pdf-dropzone p { margin: 10px 0 22px; color: #64748b; font-size: 12px; line-height: 1.6; }
.pdf-dropzone .el-button { min-height: 36px; padding: 0 22px; }
.pdf-upload-caption { margin-top: 12px; color: #94a3b8; font-size: 12px; }
.pdf-upload-note { margin: 16px 0 0; text-align: center; color: #64748b; font-size: 12px; line-height: 1.6; }
.pdf-file-card { padding: 14px 16px; border: 1px solid #e2e8f0; border-radius: 10px; background: #f8fafc; }
.pdf-file-badge {
  display: grid;
  place-items: center;
  flex-shrink: 0;
  width: 38px;
  height: 46px;
  border: 1px solid #fecaca;
  border-radius: 7px;
  background: #fff1f2;
  color: #dc2626;
  font-size: 11px;
  font-weight: 700;
}
.pdf-file-info { display: flex; flex: 1; min-width: 0; flex-direction: column; gap: 6px; }
.pdf-file-info strong { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: #334155; font-size: 13px; font-weight: 500; }
.pdf-file-info > span { color: #64748b; font-size: 12px; }
.pdf-file-actions { flex-shrink: 0; }
.pdf-recognizing { margin-top: 20px; padding: 22px; border-radius: 10px; background: #eff6ff; color: #2563eb; }
.pdf-recognizing > .el-icon { font-size: 24px; }
.pdf-progress-content { flex: 1; min-width: 0; }
.pdf-progress-content .el-progress { margin-top: 12px; }
.pdf-recognizing strong { font-weight: 500; }
.pdf-recognizing p { margin: 6px 0 0; color: #64748b; font-size: 12px; line-height: 1.6; }
.pdf-error { margin-top: 16px; }
.pdf-review-summary { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 8px; padding: 18px 0; font-size: 12px; color: #64748b; }
.pdf-review-summary > span:first-child { display: flex; align-items: center; gap: 6px; color: #15803d; }
.pdf-warning-list { margin: 5px 0 0; padding-left: 18px; line-height: 1.8; }
.pdf-review-section { margin-top: 24px; padding-top: 20px; border-top: 1px solid #e2e8f0; }
.pdf-section-heading, .pdf-record-heading { justify-content: space-between; flex-wrap: wrap; margin-bottom: 16px; }
.pdf-section-heading h3 { display: flex; align-items: center; gap: 8px; margin: 0; color: #1e293b; font-size: 15px; font-weight: 600; }
.pdf-section-heading > span { color: #64748b; font-size: 12px; }
.pdf-count { padding: 2px 7px; border-radius: 5px; color: #64748b; background: #f1f5f9; font-size: 12px; font-weight: 400; }
.pdf-field-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 0 16px; }
.pdf-operation { border: 1px solid #e2e8f0; border-radius: 10px; padding: 18px; margin-top: 14px; }
.pdf-operation-heading { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: 18px; }
.pdf-operation-number { display: grid; place-items: center; width: 30px; height: 30px; border-radius: 8px; color: #2563eb; background: #eff6ff; font-size: 12px; }
.pdf-operation-heading .el-select { width: 145px; }
.pdf-operation-heading .el-input { flex: 1; min-width: 200px; }
.pdf-record { background: #f8fafc; border-radius: 8px; padding: 16px; margin: 14px 0; }
.pdf-record-heading strong { font-size: 12px; font-weight: 500; color: #475569; }
.pdf-dialog-footer { justify-content: space-between; flex-wrap: wrap; }
.pdf-dialog-footer > span { color: #64748b; font-size: 12px; }
:deep(.el-date-editor.el-input) { width: 100%; }
@media (max-width: 700px) {
  :global(.pdf-import-dialog .el-dialog__body) { padding: 16px !important; }
  .pdf-import-steps { gap: 16px; }
  .pdf-import-steps li { gap: 5px; }
  .pdf-field-grid { grid-template-columns: 1fr; }
  .pdf-file-card { flex-wrap: wrap; }
  .pdf-file-actions { width: 100%; justify-content: flex-end; }
  .pdf-dialog-footer { justify-content: flex-end; }
  .pdf-dialog-footer > span { display: none; }
  .pdf-dialog-heading { padding-right: 20px; }
  .pdf-dialog-heading p { line-height: 1.5; }
}
</style>
