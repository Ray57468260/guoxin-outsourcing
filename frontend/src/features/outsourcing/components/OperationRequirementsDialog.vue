<script setup>
import { computed, reactive, ref, watch } from 'vue'
import api, { apiErrorMessage } from '../../../api/client'
import { useOutsourcing } from '../composables/useOutsourcing'
import { useUi } from '../../../composables/useUi'
import SolutionTreatmentRequirements from './SolutionTreatmentRequirements.vue'

const props = defineProps({ operation: { type: Object, default: null } })
const emit = defineEmits(['close'])
const { load } = useOutsourcing()
const { notify } = useUi()
const busy = ref(false)
const form = reactive({})
const isSolutionTreatment = computed(() => props.operation?.process === 'annealing')

watch(() => props.operation, value => {
  const requirements = value?.requirements || {}
  Object.assign(form, {
    input_spec: '', output_spec: '', quantity: '', quantity_unit: '根', equipment: '', surface_requirement: '',
    heating_temperature_c: '', hold_minutes: '', cooling_method: '',
  }, requirements, {
    input_section_shape: requirements.input_section_shape ?? '',
    output_section_shape: requirements.output_section_shape ?? '',
  })
}, { immediate: true })

async function save() {
  busy.value = true
  const requirements = { ...form }
  if (isSolutionTreatment.value) {
    Object.assign(requirements, { input_section_shape: '', output_section_shape: '', input_spec: '', output_spec: '' })
  }
  try {
    await api.post(`/outsourcing/operations/${props.operation.id}/requirements/`, requirements)
    await load()
    notify('工序要求已保存。', 'success')
    emit('close')
    return true
  } catch (error) {
    notify(apiErrorMessage(error, '工序要求保存失败。'), 'error')
    return false
  } finally {
    busy.value = false
  }
}

defineExpose({ save })
</script>

<template>
  <div v-if="operation" class="inline-requirements-panel" role="region" :aria-label="isSolutionTreatment ? '固溶工序要求' : '工序规格与数量要求'">
    <el-form label-position="top" :disabled="busy" class="inline-req-form" @submit.prevent="save">
      <div class="inline-req-grid">
        <template v-if="!isSolutionTreatment">
          <el-form-item label="输入截面形状">
            <el-select v-model="form.input_section_shape" aria-label="输入截面形状" clearable>
              <el-option label="实心矩形（宽×厚）" value="rectangle" />
              <el-option label="实心圆形（直径）" value="round" />
            </el-select>
          </el-form-item>
          <el-form-item label="输入规格（mm）">
            <el-input v-model="form.input_spec" aria-label="输入规格" placeholder="矩形如42.5×35.5；圆形如Φ30" maxlength="80" />
          </el-form-item>
          <el-form-item label="目标输出截面形状">
            <el-select v-model="form.output_section_shape" aria-label="目标输出截面形状" clearable>
              <el-option label="实心矩形（宽×厚）" value="rectangle" />
              <el-option label="实心圆形（直径）" value="round" />
            </el-select>
          </el-form-item>
          <el-form-item label="目标输出规格（mm）">
            <el-input v-model="form.output_spec" aria-label="目标输出规格" placeholder="矩形如30×36；圆形如Φ25" maxlength="80" />
          </el-form-item>
        </template>
        <SolutionTreatmentRequirements v-else :form="form" />
        <div class="quantity">
          <el-form-item label="数量要求">
            <el-input v-model="form.quantity" aria-label="数量要求" placeholder="未配置可留空" maxlength="30" />
          </el-form-item>
          <el-form-item label="单位">
            <el-select v-model="form.quantity_unit" aria-label="数量单位">
              <el-option v-for="unit in ['根', '件', '支', '米', 'kg']" :key="unit" :value="unit" :label="unit" />
            </el-select>
          </el-form-item>
        </div>
        <el-form-item label="加工设备">
          <el-input v-model="form.equipment" aria-label="加工设备" maxlength="120" />
        </el-form-item>
        <el-form-item label="表面质量要求" class="inline-req-span-full">
          <el-input v-model="form.surface_requirement" aria-label="表面质量要求" maxlength="200" />
        </el-form-item>
      </div>
      <div class="inline-req-actions">
        <el-button :disabled="busy" @click="emit('close')">收起</el-button>
        <el-button type="primary" :loading="busy" @click="save">保存工序要求</el-button>
      </div>
    </el-form>
  </div>
</template>

<style scoped>
.inline-requirements-panel {
  margin-top: 6px;
  padding: 12px 14px;
  border-top: 1px dashed #cbd5e1;
  border-radius: 6px;
  background: #ffffff;
}

.inline-req-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 14px;
}

.inline-req-grid :deep(.el-form-item) {
  margin-bottom: 10px;
}

.inline-req-span-full {
  grid-column: 1 / -1;
}

.el-select {
  width: 100%;
}

.quantity {
  display: grid;
  grid-template-columns: 2fr 1fr;
  gap: 10px;
}

.inline-req-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 4px;
}

@media (max-width: 600px) {
  .inline-req-grid {
    grid-template-columns: 1fr;
  }
}
</style>
