<script setup>
import { computed } from 'vue'
import { Document, Postcard, SetUp } from '@element-plus/icons-vue'
import { useAuth } from '../../../composables/useAuth'
import { useOutsourcing } from '../composables/useOutsourcing'
import { processingDateLabel } from '../utils/outsourcingDates'

const props = defineProps({ batches: { type: Array, default: () => [] } })
const emit = defineEmits(['open', 'production', 'codes'])
const { canWrite } = useAuth()
const { mass, weightUnit } = useOutsourcing()

const dateLabelMap = computed(() => {
  const map = new Map()
  for (const row of props.batches) {
    map.set(row.id, processingDateLabel(row))
  }
  return map
})
</script>

<template>
  <el-table
    :data="batches"
    row-key="id"
    class="table-mini batch-table os-order-table"
    size="small"
    stripe
    @row-click="row => emit('open', row)"
  >
    <el-table-column label="委外批次" min-width="180">
      <template #default="{ row }">
        <div class="os-order-cell">
          <div>
            <el-link class="table-link" underline="hover" @click.stop="emit('open', row)">
              {{ row.code }}
            </el-link>
            <div class="os-table-sub">{{ row.material }} · {{ row.product }}</div>
          </div>
        </div>
      </template>
    </el-table-column>

    <el-table-column label="生产订单" min-width="175">
      <template #default="{ row }">
        {{ row.production_order_code || '未关联' }}
        <div class="os-table-sub">批号 {{ row.production_batch || '—' }}</div>
      </template>
    </el-table-column>

    <el-table-column label="加工日期" min-width="160">
      <template #default="{ row }">{{ dateLabelMap.get(row.id) || '—' }}</template>
    </el-table-column>

    <el-table-column :label="`投入（${weightUnit}）`" min-width="120">
      <template #default="{ row }">
        {{ mass(row.initial_weight) }}
        <div class="os-table-sub">含材料 {{ row.count }} 项</div>
      </template>
    </el-table-column>

    <el-table-column :label="`未开工 / 在制（${weightUnit}）`" min-width="145">
      <template #default="{ row }">
        {{ mass(row.waiting_weight) }} / {{ mass(row.processing_weight) }}
      </template>
    </el-table-column>

    <el-table-column :label="`完工（${weightUnit}）`" min-width="120">
      <template #default="{ row }">
        {{ mass(row.finished_weight) }}
        <div class="os-table-sub">已完 {{ row.completed }} 项</div>
      </template>
    </el-table-column>

    <el-table-column :label="`损耗（${weightUnit}）`" min-width="120">
      <template #default="{ row }">
        <span :class="{ 'os-warning': row.loss_rate > 5 }">
          {{ mass(row.loss) }}
        </span>
        <div class="os-table-sub">{{ row.loss_rate == null ? '—' : `${row.loss_rate}%` }}</div>
      </template>
    </el-table-column>

    <el-table-column label="收得率" width="95">
      <template #default="{ row }">
        {{ row.yield_rate === null ? '—' : `${row.yield_rate}%` }}
      </template>
    </el-table-column>

    <el-table-column label="完工进度" width="120">
      <template #default="{ row }">
        {{ row.completion_rate == null ? '—' : `${row.completion_rate}%` }}
        <el-progress v-if="row.completion_rate != null" :percentage="row.completion_rate" :show-text="false" :stroke-width="5" />
      </template>
    </el-table-column>

    <el-table-column prop="due_date" label="交期" width="105" />

    <el-table-column label="操作" width="275" fixed="right">
      <template #default="{ row }">
        <div class="table-actions" @click.stop>
          <el-button class="os-order-action-btn" :icon="Document" @click.stop="emit('production', row)">
            查看订单
          </el-button>
          <el-button class="os-drill-process-btn" :icon="SetUp" @click.stop="emit('open', row)">
            工序
          </el-button>
          <el-button v-if="canWrite" :icon="Postcard" @click.stop="emit('codes', row)">
            二维码管理
          </el-button>
        </div>
      </template>
    </el-table-column>
  </el-table>
</template>

<style scoped>
.batch-table :deep(.el-table__body .el-table__row > td) { cursor: pointer; }

.os-order-cell {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  text-align: left;
}

.os-drill-process-btn {
  border-color: #c4b5fd !important;
  background: #f5f3ff !important;
  color: #6d28d9 !important;
  font-weight: 600;
}
.os-drill-process-btn:hover {
  border-color: #7c3aed !important;
  background: #ede9fe !important;
  color: #5b21b6 !important;
}
</style>
