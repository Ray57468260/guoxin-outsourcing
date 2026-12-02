<script setup>
import { ref, watch } from 'vue'
import AiIcon from '../../../components/common/AiIcon.vue'
import api, { apiErrorMessage } from '../../../api/client'
import { useUi } from '../../../composables/useUi'
const props = defineProps({ reviewId: { type: Number, default: 0 } })
const emit = defineEmits(['close', 'saved'])
const { notify } = useUi()
const detail = ref(null)
const busy = ref(false)
const checked = ref(false)
const errorText = ref('')
async function fetchReview(recognize = false) {
  busy.value = true
  errorText.value = ''
  try {
    const url = `/outsourcing/photo-reviews/${props.reviewId}/`
    const { data } = recognize ? await api.post(url, { action: 'recognize' }) : await api.get(url)
    detail.value = data
    checked.value = false
  } catch (error) { errorText.value = apiErrorMessage(error, '加工上报读取或识别失败。'); notify(errorText.value, 'error') }
  finally { busy.value = false }
}
watch(() => props.reviewId, async id => {
  detail.value = null
  if (!id) return
  await fetchReview()
  if (detail.value?.upload_group && !detail.value.confirmed && detail.value.is_current_step && !detail.value.confirm_block_reason.includes('未传齐') && detail.value.photos.some(photo => !photo.recognized)) await fetchReview(true)
})
async function confirm() {
  busy.value = true
  try {
    const row = detail.value
    await api.post(`/outsourcing/photo-reviews/${props.reviewId}/`, { action: 'confirm', confirm: true,
      revision: row.revision, values: Object.fromEntries(row.fields.map(field => [field.key, field.value])),
      performed_at: row.performed_at, input_weight: row.input_weight, output_weight: row.output_weight, target_quantity: row.target_quantity })
    notify('本次加工已入账，数量及跟踪表已更新。', 'success')
    emit('saved')
  } catch (error) { notify(apiErrorMessage(error, '加工记录入账失败。'), 'error') }
  finally { busy.value = false }
}
</script>
<template>
  <el-dialog :model-value="!!reviewId" title="审核本次加工上报" width="min(960px, 96vw)" :close-on-click-modal="false" @close="emit('close')">
    <div v-loading="busy">
      <el-alert v-if="errorText" :title="errorText" type="error" :closable="false" />
      <template v-if="detail">
        <p>{{ detail.order_code }} · {{ detail.material_code }} · {{ detail.label }}</p>
        <p v-if="detail.batch_progress">本工序累计 {{ detail.batch_progress.completed_quantity }} / {{ detail.batch_progress.target_quantity ?? '待核对' }} 根。下方仅登记本次加工数量。</p>
        <el-alert v-for="warning in detail.warnings" :key="warning" :title="warning" type="warning" :closable="false" />
        <div class="review-photos"><el-image v-for="photo in detail.photos.flatMap(item => item.urls)" :key="photo" :src="photo" :preview-src-list="detail.photos.flatMap(item => item.urls)" preview-teleported fit="contain" alt="本次加工原图" /></div>
        <el-form label-position="top" :disabled="busy || detail.confirmed || !detail.is_current_step" @input="checked = false">
          <div class="review-fields">
            <el-form-item v-for="field in detail.fields" :key="field.key" :label="field.key === 'quantity' ? '本次实际数量（不得填累计量）' : field.label">
              <el-input v-model="field.value" :aria-label="field.label" placeholder="未识别请核对原图" />
            </el-form-item>
            <el-form-item v-if="detail.upload_group && !detail.batch_progress.target_quantity" label="本材料工序总根数"><el-input v-model="detail.target_quantity" aria-label="工序总根数" /></el-form-item>
            <el-form-item label="本批投入重量（kg）"><el-input v-model="detail.input_weight" placeholder="未记录留空" /></el-form-item>
            <el-form-item label="本批产出重量（kg）"><el-input v-model="detail.output_weight" placeholder="未记录留空" /></el-form-item>
            <el-form-item label="实际加工日期"><el-input v-model="detail.performed_at" aria-label="实际加工日期" placeholder="YYYY-MM-DD" /></el-form-item>
          </div>
        </el-form>
        <el-alert v-if="detail.confirm_block_reason" :title="detail.confirm_block_reason" type="warning" :closable="false" />
        <el-checkbox v-model="checked" :disabled="!detail.can_confirm || busy">已核对本次数量、参数及原图，确认不与其他上报重复</el-checkbox>
      </template>
    </div>
    <template #footer>
      <el-button @click="emit('close')">关闭</el-button>
      <el-button class="ai-btn" :icon="AiIcon" :disabled="busy || !detail || detail.confirmed" @click="fetchReview(true)">识别本次照片</el-button>
      <el-button type="primary" :loading="busy" :disabled="!checked || !detail?.can_confirm" @click="confirm">确认本次加工</el-button>
    </template>
  </el-dialog>
</template>
<style scoped>
.review-fields { display: grid; grid-template-columns: repeat(3, 1fr); gap: 0 16px; }
.review-photos .el-image { width: 180px; height: 140px; margin: 8px; }
@media(max-width: 700px) { .review-fields { grid-template-columns: 1fr; } }
</style>
