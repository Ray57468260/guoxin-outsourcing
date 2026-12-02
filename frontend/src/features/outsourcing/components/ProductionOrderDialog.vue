<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { Document, EditPen, Plus, SetUp } from '@element-plus/icons-vue'
import api, { apiErrorMessage } from '../../../api/client'
import { useOutsourcing, sensitiveWeightLabel as weightLabel } from '../composables/useOutsourcing'
import { useUi } from '../../../composables/useUi'
import { useAuth } from '../../../composables/useAuth'
import OperationRequirementsDialog from './OperationRequirementsDialog.vue'
import { useOutsourcingOrderEditor } from '../composables/useOutsourcingOrderEditor'

const props = defineProps({ open: Boolean, order: { type: Object, default: null } })
const emit = defineEmits(['close'])
const { state, load } = useOutsourcing()
const { notify } = useUi()
const { canWrite } = useAuth()
const requirementsOperation = ref(null)
const requirementsPanelRef = ref(null)
const editing = ref(false)
const creating = ref(false)
const busy = ref(false)
const form = reactive({ code: '', customer: '', product: '', material: '', batch: '', quantity: undefined, due_date: '', processes: [] })
const { selectedId, selected, linked, factoryRows, factoryLoading, operations } = useOutsourcingOrderEditor({
  props, state, api, onError: error => notify(apiErrorMessage(error, '加工厂信息读取失败。'), 'error'),
})
const savedFactoryRows = ref([])

watch(() => [props.open, props.order?.id], ([open]) => {
  if (!open) return
  creating.value = false
  requirementsOperation.value = null
  // 打开订单弹窗默认处于查看模式；仅当该委外单尚未关联生产订单且用户可写时才开放关联选择。
  editing.value = false
}, { immediate: true })

function factoryLabel(sequence) {
  const row = factoryRows.value[sequence - 1]
  if (!row) return '未分派'
  return row.factory || '未填写'
}

function toggleRequirements(operation) {
  if (!operation.configuration) return
  if (requirementsOperation.value?.id === operation.configuration.id) {
    requirementsOperation.value = null
  } else {
    requirementsOperation.value = operation.configuration
  }
}

function startEdit() {
  savedFactoryRows.value = factoryRows.value.map(row => ({ ...row }))
  editing.value = true
}

function cancelEdit() {
  if (savedFactoryRows.value.length) {
    factoryRows.value = savedFactoryRows.value.map(row => ({ ...row }))
  }
  editing.value = false
  requirementsOperation.value = null
  selectedId.value = props.order ? props.order.production_order_id || '' : state.data?.production_orders?.[0]?.id || ''
}

async function saveFactories() {
  busy.value = true
  try {
    if (requirementsOperation.value && requirementsPanelRef.value?.save) {
      const ok = await requirementsPanelRef.value.save()
      if (!ok) return
    }
    const assignments = factoryRows.value.map(row => ({
      sequence: row.sequence,
      factory: (row.factory || '').trim(),
    }))
    const { data } = await api.patch(`/outsourcing/orders/${props.order.id}/process-factories/`, {
      assignments,
    })
    factoryRows.value = data
    await load()
    editing.value = false
    requirementsOperation.value = null
    notify('订单工序加工厂信息已保存。', 'success')
  } catch (error) {
    notify(apiErrorMessage(error, '加工厂信息保存失败。'), 'error')
  } finally {
    busy.value = false
  }
}


function startCreate() {
  Object.assign(form, {
    code: '',
    customer: props.order?.customer || '',
    product: props.order?.product || '',
    material: props.order?.material || '',
    batch: '',
    quantity: undefined,
    due_date: props.order?.due_date || '',
    processes: [],
  })
  creating.value = true
}

async function create() {
  busy.value = true
  try {
    const { data } = await api.post('/outsourcing/production-orders/', form)
    await load()
    selectedId.value = data.id
    creating.value = false
    editing.value = true
    notify('生产订单已登记。', 'success')
  } catch (error) {
    notify(apiErrorMessage(error, '生产订单登记失败。'), 'error')
  } finally {
    busy.value = false
  }
}

async function link() {
  busy.value = true
  try {
    await api.post(`/outsourcing/orders/${props.order.id}/production-order/`, { production_order_id: selectedId.value })
    await load()
    editing.value = false
    notify('生产订单已关联。', 'success')
  } catch (error) {
    notify(apiErrorMessage(error, '生产订单关联失败。'), 'error')
  } finally {
    busy.value = false
  }
}

</script>

<template>
  <el-dialog
    :model-value="open"
    :title="creating ? '登记生产订单' : editing ? '编辑委外订单' : '委外订单详情'"
    width="min(760px, 94vw)"
    :close-on-click-modal="false"
    destroy-on-close
    @close="emit('close')"
  >
    <template v-if="!creating">
      <div v-if="order" class="os-assign-hint">
        <span>当前委外单：<strong>{{ order.code }}</strong> · {{ order.material }} · {{ order.product }}</span>
      </div>

      <template v-if="editing || !order">
        <p v-if="order" class="production-link-label">生产订单（选填）</p>
        <div class="production-picker">
          <el-select v-model="selectedId" aria-label="管理生产订单" filterable :clearable="!order?.production_order_id" :placeholder="order ? '不关联生产订单' : '选择生产订单'" :disabled="busy">
            <el-option v-for="item in state.data?.production_orders || []" :key="item.id" :label="`${item.code} · ${item.product}`" :value="item.id" />
          </el-select>
          <el-button v-if="canWrite" type="primary" plain :icon="Plus" :disabled="busy" @click="startCreate">登记生产订单</el-button>
        </div>
      </template>

      <template v-if="selected">
        <el-descriptions :column="2" size="small" border>
          <el-descriptions-item label="生产订单">
            <strong>{{ selected.code }}</strong>
            <el-tag v-if="selected.is_demo" type="warning" style="margin-left: 6px">模拟</el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="生产批次">{{ selected.batch }}</el-descriptions-item>
          <el-descriptions-item label="产品">{{ selected.product }}</el-descriptions-item>
          <el-descriptions-item label="材质">{{ selected.material }}</el-descriptions-item>
          <el-descriptions-item label="计划重量">{{ weightLabel(selected.quantity) }} kg</el-descriptions-item>
          <el-descriptions-item label="计划完成">{{ selected.due_date }}</el-descriptions-item>
          <el-descriptions-item label="客户" :span="2">{{ selected.customer || '—' }}</el-descriptions-item>
        </el-descriptions>
      </template>
      <el-empty v-else description="暂未关联生产订单" :image-size="60" />

      <section v-if="order || operations.length" v-loading="factoryLoading" aria-label="委外工序与加工厂">
        <div class="production-route-header">
          <span class="console-panel-title">
            <el-icon><SetUp /></el-icon>
            <span>委外工序与加工厂</span>
          </span>
        </div>
        <div class="production-op-list">
          <div v-for="operation in operations" :key="operation.sequence" class="production-operation-card">
            <div class="production-operation-main">
              <span class="production-op-name">{{ operation.label }}</span>
              <span v-if="operation.configuration" class="production-op-spec">
                <template v-if="operation.process !== 'annealing'">{{ operation.requirements?.output_spec || '规格未配置' }} · </template>
                <template v-else>
                  {{ operation.requirements?.heating_temperature_c ? operation.requirements.heating_temperature_c + '℃' : '温度未配置' }} ·
                  {{ operation.requirements?.hold_minutes ? operation.requirements.hold_minutes + '分钟' : '保温时间未配置' }} ·
                  {{ operation.requirements?.cooling_method || '冷却方式未配置' }} ·
                </template>
                {{ operation.requirements?.quantity || '数量未配置' }} {{ operation.requirements?.quantity_unit }}
              </span>
              <span v-if="!editing && order" class="production-factory-tag">
                加工厂：<strong>{{ factoryLabel(operation.sequence) }}</strong>
              </span>
              <el-button
                v-if="editing && canWrite && operation.configuration"
                @click="toggleRequirements(operation)"
              >
                {{ requirementsOperation?.id === operation.configuration.id ? '收起工序要求' : '展开工序要求' }}
              </el-button>
            </div>

            <div v-if="editing && order && factoryRows[operation.sequence - 1]" class="production-factory-row">
              <span>加工厂</span>
              <el-input
                v-model="factoryRows[operation.sequence - 1].factory"
                :aria-label="`第${operation.sequence}道加工厂`"
                placeholder="请输入加工厂名称"
                maxlength="120"
                clearable
                :disabled="busy || !canWrite"
              />
            </div>

            <Transition name="os-req-expand">
              <OperationRequirementsDialog
                v-if="editing && operation.configuration && requirementsOperation?.id === operation.configuration.id"
                :ref="el => { if (el) requirementsPanelRef = el }"
                :operation="requirementsOperation"
                @close="requirementsOperation = null"
              />
            </Transition>
          </div>
        </div>
      </section>
    </template>

    <el-form v-else label-position="top" :disabled="busy" @submit.prevent="create">
      <div class="production-fields">
        <el-form-item label="生产订单号" required><el-input v-model="form.code" aria-label="生产订单号" maxlength="60" /></el-form-item>
        <el-form-item label="生产批次" required><el-input v-model="form.batch" aria-label="生产批次" maxlength="80" /></el-form-item>
        <el-form-item label="产品名称" required><el-input v-model="form.product" aria-label="生产产品名称" maxlength="120" /></el-form-item>
        <el-form-item label="材质" required><el-input v-model="form.material" aria-label="生产材质" maxlength="60" /></el-form-item>
        <el-form-item label="计划重量（kg）" required>
          <el-input-number v-model="form.quantity" aria-label="生产计划重量" :min="0.001" :precision="3" :controls="false" />
        </el-form-item>
        <el-form-item label="计划完成日期" required><el-date-picker v-model="form.due_date" aria-label="生产计划完成日期" value-format="YYYY-MM-DD" /></el-form-item>
        <el-form-item label="客户"><el-input v-model="form.customer" aria-label="生产订单客户" maxlength="120" /></el-form-item>
      </div>
      <div class="os-card-head" style="margin: 14px 0 8px">
        <span class="console-panel-title">
          <el-icon><Document /></el-icon>
          <span>委外工序顺序</span>
        </span>
      </div>
      <div v-for="(_process, index) in form.processes" :key="index" class="production-operation">
        <span>第 {{ index + 1 }} 道</span>
        <el-select v-model="form.processes[index]" :aria-label="`第${index + 1}道工序`" placeholder="请选择实际工序">
          <el-option v-for="(label, key) in state.data.processes" :key="key" :value="key" :label="label" />
        </el-select>
        <el-button @click="form.processes.splice(index, 1)">移除</el-button>
      </div>
      <el-button :icon="Plus" :disabled="form.processes.length >= 50" @click="form.processes.push('')">添加工序</el-button>
    </el-form>

    <template #footer>
      <template v-if="creating">
        <el-button :disabled="busy" @click="creating = false">返回</el-button>
        <el-button type="primary" :loading="busy" @click="create">保存生产订单</el-button>
      </template>
      <template v-else-if="editing">
        <el-button :disabled="busy" @click="cancelEdit">取消编辑</el-button>
        <el-button v-if="order && !linked && selectedId && canWrite" :loading="busy" @click="link">确认关联</el-button>
        <el-button v-if="order && canWrite && factoryRows.length" type="primary" :loading="busy" @click="saveFactories">保存修改</el-button>
      </template>
      <template v-else>
        <el-button :disabled="busy" @click="emit('close')">关闭</el-button>
        <el-button v-if="canWrite" type="primary" :icon="EditPen" @click="startEdit">编辑订单</el-button>
      </template>
    </template>
  </el-dialog>

</template>

<style scoped>
.production-picker {
  display: flex;
  gap: 12px;
  margin-bottom: 16px;
}

.production-link-label { margin: 0 0 8px; font-size: 13px; color: #475569; }

.production-picker .el-select {
  flex: 1;
  min-width: 0;
}

.production-route-header {
  margin: 18px 0 10px;
}

.production-op-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.production-operation-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 10px 14px;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  background: #f8fafc;
}

.production-operation-main,
.production-factory-row {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
}

.production-factory-row > span { flex: none; font-size: 12px; color: #475569; }
.production-factory-row .el-input { flex: 1; min-width: 0; }

.production-factory-tag {
  color: #475569;
  font-size: 12.5px;
}

.production-factory-tag strong {
  color: #0f172a;
}

.production-op-name {
  font-weight: 600;
  color: #1e293b;
  font-size: 13px;
}

.production-op-spec {
  flex: 1;
  color: #64748b;
  font-size: 12.5px;
}

.production-fields {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0 16px;
}

.production-fields .el-input-number,
.production-fields .el-date-editor,
.el-form .el-select {
  width: 100%;
}

.production-operation {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 10px;
}

.production-operation > span {
  flex: none;
  font-size: 12.5px;
  font-weight: 600;
  color: #475569;
  width: 56px;
}

.os-req-expand-enter-active,
.os-req-expand-leave-active {
  transition: opacity 0.2s cubic-bezier(0.16, 1, 0.3, 1), transform 0.2s cubic-bezier(0.16, 1, 0.3, 1);
  transform-origin: top center;
}
.os-req-expand-enter-from,
.os-req-expand-leave-to {
  opacity: 0;
  transform: translateY(-6px);
}

@media (max-width: 600px) {
  .production-fields {
    grid-template-columns: 1fr;
  }

  .production-picker {
    flex-wrap: wrap;
  }

  .production-picker .el-select {
    flex-basis: 100%;
  }

  .production-operation-main,
  .production-factory-row { flex-wrap: wrap; }

  .production-factory-row .el-input { flex-basis: 100%; }
}
</style>
