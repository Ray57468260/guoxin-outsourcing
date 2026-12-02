<script setup>
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { Delete, Plus } from '@element-plus/icons-vue'
import api, { apiErrorMessage } from '../../../api/client'
import { useUi } from '../../../composables/useUi'
import { processingEditFieldGroups } from '../utils/outsourcingEditFields'

const props = defineProps({ ingotId: { type: String, default: '' }, sequence: { type: Number, default: 0 } })
const emit = defineEmits(['close', 'saved'])
const { notify } = useUi()
const loading = ref(false)
const saving = ref(false)
const detail = ref(null)
const photos = ref([])
const additions = ref([])
const photoInput = ref(null)
const sections = ref(['primary', 'photos'])
const form = reactive({ factory: '', actual_completed: false, performed_at: '', operator: '', input_weight: '', output_weight: '', note: '', values: {} })
const fieldGroups = computed(() => processingEditFieldGroups(detail.value))
const visiblePhotos = computed(() => photos.value.filter(item => !item.removed))
const previewUrls = computed(() => [
  ...visiblePhotos.value.map(item => item.url),
  ...additions.value.map(item => item.url),
])
const loss = computed(() => form.input_weight !== '' && form.input_weight != null && form.output_weight !== '' && form.output_weight != null
  ? (Number(form.input_weight) - Number(form.output_weight)).toFixed(3) : '未记录')

function clearAdditions() {
  additions.value.forEach(item => URL.revokeObjectURL(item.url))
  additions.value = []
}
onBeforeUnmount(clearAdditions)

watch(() => [props.ingotId, props.sequence], async () => {
  if (!props.ingotId || !props.sequence) return
  loading.value = true
  detail.value = null
  sections.value = ['primary', 'photos']
  clearAdditions()
  try {
    const { data } = await api.get(`/outsourcing/ingots/${props.ingotId}/processes/${props.sequence}/`)
    detail.value = data
    photos.value = data.photos.map(item => ({ ...item }))
    Object.assign(form, { factory: data.factory, actual_completed: data.actual_completed,
      performed_at: data.record?.performed_at || '', operator: data.record?.operator || '',
      input_weight: data.record?.input_weight ?? '', output_weight: data.record?.output_weight ?? '',
      note: data.record?.note || '', values: { ...data.values } })
  } catch (error) {
    notify(apiErrorMessage(error, '加工明细读取失败。'), 'error')
    emit('close')
  } finally { loading.value = false }
}, { immediate: true })

function removePhoto(photo) {
  photo.removed = true
}

function choosePhotos(event) {
  const files = Array.from(event.target.files || [])
  event.target.value = ''
  const allFiles = [...additions.value.map(item => item.file), ...files]
  if (allFiles.length > 8 || allFiles.reduce((total, file) => total + file.size, 0) > 30 * 1024 * 1024
    || allFiles.some(file => !['image/png', 'image/jpeg', 'image/webp'].includes(file.type) || file.size > 10 * 1024 * 1024)) {
    notify('每次最多补充8张图片，单张10MB，总计30MB，支持PNG、JPG、WebP。', 'warning')
    return
  }
  additions.value.push(...files.map(file => ({ file, url: URL.createObjectURL(file) })))
}

function removeAddition(index) {
  URL.revokeObjectURL(additions.value[index].url)
  additions.value.splice(index, 1)
}

async function save() {
  saving.value = true
  try {
    const body = new FormData()
    body.append('payload', JSON.stringify({ ...form, revision: detail.value.revision,
      removed_photo_ids: photos.value.filter(item => item.removed).map(item => item.id) }))
    additions.value.forEach(item => body.append('photos', item.file))
    await api.post(`/outsourcing/ingots/${props.ingotId}/processes/${props.sequence}/`, body)
    notify('加工明细和照片已保存。', 'success')
    emit('saved')
  } catch (error) { notify(apiErrorMessage(error, '加工明细保存失败。'), 'error') }
  finally { saving.value = false }
}
</script>

<template>
  <el-dialog :model-value="!!ingotId" title="编辑加工明细与照片" width="min(920px, 96vw)" top="4vh" append-to-body :close-on-click-modal="false" :show-close="!saving" @close="emit('close')">
    <div v-loading="loading">
      <el-form v-if="detail" label-position="top" :disabled="saving" class="detail-edit-form" @submit.prevent="save">
        <div class="detail-edit-banner">
          <span class="detail-step-badge">{{ detail.label }}</span>
          <strong class="detail-material-code">{{ detail.material_code }}</strong>
          <span class="detail-meta-divider">·</span>
          <span class="detail-meta-text">委外单 {{ detail.order_code }}</span>
          <span class="detail-meta-divider">·</span>
          <span class="detail-meta-text">加工厂：<strong>{{ detail.factory || '未填写' }}</strong></span>
          <el-checkbox v-if="!detail.actual_completed" v-model="form.actual_completed" class="detail-complete-check">
            补录实际加工（保存后完成本次加工）
          </el-checkbox>
        </div>

        <template v-if="form.actual_completed">
          <div class="detail-edit-grid">
            <el-form-item label="实际加工时间" required>
              <el-input v-model="form.performed_at" aria-label="编辑加工时间" placeholder="如：2026-09-21" />
            </el-form-item>
            <el-form-item label="操作人员">
              <el-input v-model="form.operator" aria-label="编辑操作人员" maxlength="80" placeholder="未记录可留空" />
            </el-form-item>
            <el-form-item label="投入重量（kg）">
              <el-input v-model="form.input_weight" aria-label="编辑投入重量" placeholder="未记录可留空" />
            </el-form-item>
            <el-form-item label="产出重量（kg）" :required="!detail.actual_completed">
              <el-input v-model="form.output_weight" aria-label="编辑产出重量" :placeholder="detail.actual_completed ? '未记录可留空' : '补录加工时填写'" />
            </el-form-item>
            <el-form-item label="损耗（kg，自动计算）">
              <div class="detail-readonly-box">{{ loss }}</div>
            </el-form-item>
          </div>
          <el-form-item label="加工备注">
            <el-input v-model="form.note" aria-label="编辑加工备注" type="textarea" :rows="2" maxlength="500" placeholder="未记录可留空" />
          </el-form-item>
        </template>

        <el-collapse v-model="sections" class="detail-edit-collapse">
          <template v-if="form.actual_completed">
            <el-collapse-item v-for="group in fieldGroups" :key="group.key" :title="group.title" :name="group.key">
              <div v-if="sections.includes(group.key)" class="detail-edit-grid">
                <el-form-item v-for="field in group.fields" :key="field.key" :label="field.label">
                  <el-select v-if="field.options" v-model="form.values[field.key]" :aria-label="`编辑${field.label}`" clearable placeholder="未记录">
                    <el-option v-for="option in field.options" :key="option.value" :label="option.label" :value="option.value" />
                  </el-select>
                  <el-input v-else v-model="form.values[field.key]" :aria-label="`编辑${field.label}`" placeholder="未记录可留空" />
                </el-form-item>
              </div>
            </el-collapse-item>
          </template>

          <el-collapse-item name="photos">
            <template #title>
              <div class="detail-collapse-head">
                <span>加工照片</span>
                <span class="detail-photo-count">{{ visiblePhotos.length + additions.length }} 张</span>
              </div>
            </template>

            <div class="detail-edit-photos">
              <div v-for="(photo, index) in visiblePhotos" :key="photo.id" class="detail-photo-card">
                <el-image
                  :src="photo.url"
                  fit="contain"
                  :preview-src-list="previewUrls"
                  :initial-index="index"
                  preview-teleported
                  :alt="photo.label"
                />
                <div class="detail-photo-foot">
                  <span class="detail-photo-tag">{{ photo.label }}</span>
                  <el-button size="small" type="danger" plain :icon="Delete" @click="removePhoto(photo)">移除</el-button>
                </div>
              </div>

              <div v-for="(photo, index) in additions" :key="photo.url" class="detail-photo-card is-addition">
                <el-image
                  :src="photo.url"
                  fit="contain"
                  :preview-src-list="previewUrls"
                  :initial-index="visiblePhotos.length + index"
                  preview-teleported
                  :alt="photo.file.name"
                />
                <div class="detail-photo-foot">
                  <span class="detail-photo-tag is-new">待补充图片</span>
                  <el-button size="small" type="danger" plain :icon="Delete" @click="removeAddition(index)">移除</el-button>
                </div>
              </div>

              <button
                v-if="additions.length < 8"
                type="button"
                class="detail-photo-upload-tile"
                :disabled="saving"
                @click="photoInput?.click()"
              >
                <el-icon class="upload-tile-icon"><Plus /></el-icon>
                <strong>补充照片</strong>
                <small>支持多选 · 最多 8 张</small>
              </button>
            </div>

            <input
              ref="photoInput"
              type="file"
              aria-label="补充加工照片"
              accept="image/png,image/jpeg,image/webp"
              multiple
              class="hidden-file-input"
              :disabled="saving"
              @change="choosePhotos"
            />
          </el-collapse-item>
        </el-collapse>
      </el-form>
    </div>
    <template #footer>
      <el-button :disabled="saving" @click="emit('close')">取消</el-button>
      <el-button type="primary" :loading="saving" :disabled="loading || !detail" @click="save">保存修改</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.detail-edit-banner {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 10px;
  margin-bottom: 16px;
  padding: 10px 14px;
  border: 1px solid #ddd6fe;
  border-left: 4px solid #7c3aed;
  border-radius: 8px;
  background: #faf8ff;
  font-size: 13px;
}

.detail-step-badge {
  padding: 2px 9px;
  border-radius: 5px;
  background: #7c3aed;
  color: #ffffff;
  font-size: 12px;
  font-weight: 700;
}

.detail-material-code {
  color: #0f172a;
  font-size: 14px;
  font-weight: 700;
}

.detail-meta-divider {
  color: #cbd5e1;
}

.detail-meta-text {
  color: #475569;
  font-size: 12.5px;
}

.detail-meta-text strong {
  color: #1e293b;
}

.detail-complete-check {
  margin-left: auto;
}

.detail-edit-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 0 16px;
}

.detail-readonly-box {
  display: flex;
  align-items: center;
  width: 100%;
  min-height: 32px;
  padding: 0 11px;
  box-sizing: border-box;
  border-radius: 8px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  color: #475569;
  font-size: 13px;
}

.detail-edit-collapse {
  margin-top: 6px;
  border-top: 1px solid #e2e8f0;
}

.detail-collapse-head {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-weight: 600;
  color: #1e293b;
}

.detail-photo-count {
  padding: 1px 8px;
  border-radius: 999px;
  background: #f1f5f9;
  color: #475569;
  font-size: 11.5px;
  font-weight: 600;
}

.detail-edit-photos {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(185px, 1fr));
  gap: 14px;
  margin: 8px 0 4px;
}

.detail-photo-card {
  display: flex;
  flex-direction: column;
  padding: 8px;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  background: #ffffff;
  transition: border-color 0.16s ease, box-shadow 0.16s ease;
}

.detail-photo-card:hover {
  border-color: #cbd5e1;
  box-shadow: 0 4px 12px rgba(15, 23, 42, 0.06);
}

.detail-photo-card.is-addition {
  border-color: #93c5fd;
  background: #f8fbff;
}

.detail-photo-card .el-image {
  width: 100%;
  height: 136px;
  background: #f8fafc;
  border: 1px solid #f1f5f9;
  border-radius: 6px;
  cursor: zoom-in;
}

.detail-photo-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 8px;
  padding: 0 2px;
}

.detail-photo-tag {
  color: #475569;
  font-size: 12px;
  font-weight: 500;
}

.detail-photo-tag.is-new {
  color: #2563eb;
}

.detail-photo-upload-tile {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 186px;
  padding: 16px;
  border: 1.5px dashed #93c5fd;
  border-radius: 10px;
  background: linear-gradient(180deg, #f8fbff 0%, #eff6ff 100%);
  color: #1d4ed8;
  font: inherit;
  cursor: pointer;
  transition: all 0.18s ease;
}

.detail-photo-upload-tile:hover:not(:disabled) {
  border-color: #2563eb;
  background: #dbeafe;
  transform: translateY(-1px);
}

.upload-tile-icon {
  font-size: 24px;
  color: #2563eb;
}

.detail-photo-upload-tile strong {
  font-size: 13px;
  font-weight: 600;
}

.detail-photo-upload-tile small {
  color: #64748b;
  font-size: 11.5px;
}

.hidden-file-input {
  display: none;
}

@media (max-width: 700px) {
  .detail-edit-grid {
    grid-template-columns: 1fr;
  }
}
</style>
