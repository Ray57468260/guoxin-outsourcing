<script setup>
import { useAuth } from '../../../composables/useAuth'
import { computed, onMounted, ref } from 'vue'
import {
  Box,
  CircleCheck,
  DataAnalysis,
  Document,
  Filter,
  Histogram,
  SetUp,
  TrendCharts,
} from '@element-plus/icons-vue'
import AiIcon from '../../../components/common/AiIcon.vue'
import OutsourcingFunnel from '../components/OutsourcingFunnel.vue'
import OutsourcingExecutionTable from '../components/OutsourcingExecutionTable.vue'
import ProductionOrderDialog from '../components/ProductionOrderDialog.vue'
import OutsourcingPdfImportDialog from '../components/OutsourcingPdfImportDialog.vue'
import { useOutsourcing } from '../composables/useOutsourcing'

const { canWrite } = useAuth()

const { state, load, selectOrder, ingots, mass, weightUnit } = useOutsourcing()
const pdfImportOpen = ref(false)

async function pdfImported(order) {
  pdfImportOpen.value = false
  await selectOrder(order.id)
}
const productionDialog = ref(false)
const selectedOrder = ref(null)
const analysisPanels = ref(['weight'])
const summary = computed(() => state.data?.summary || {})

function openProduction(order = null) {
  selectedOrder.value = order
  productionDialog.value = true
}

const statistics = computed(() => [
  {
    label: '委外批次',
    value: summary.value.batch_count || 0,
    unit: '批',
    detail: `在制 ${summary.value.open_batch_count || 0} 批`,
    icon: Document,
    tone: 'orders',
  },
  {
    label: '未开工',
    value: mass(summary.value.waiting_weight),
    unit: weightUnit.value,
    detail: `${ingots.value.filter(item => item.status === 'waiting').length} 项材料`,
    icon: Box,
    tone: 'waiting',
  },
  {
    label: '在制中',
    value: mass(summary.value.processing_weight),
    unit: weightUnit.value,
    detail: `${ingots.value.filter(item => item.status === 'processing').length} 项材料`,
    icon: SetUp,
    tone: 'processing',
  },
  {
    label: '加工完成',
    value: mass(summary.value.finished_weight),
    unit: weightUnit.value,
    detail: `${summary.value.completed || 0} 项 · ${summary.value.weight_completion_rate ?? 0}%`,
    rate: Number(summary.value.weight_completion_rate || 0),
    color: '#22c55e',
    icon: CircleCheck,
    tone: 'completed',
  },
  {
    label: '累计损耗',
    value: mass(summary.value.loss),
    unit: weightUnit.value,
    detail: `损耗率 ${summary.value.loss_rate ?? '—'}%`,
    rate: Number(summary.value.loss_rate || 0),
    color: '#f59e0b',
    icon: TrendCharts,
    tone: 'pending',
  },
  {
    label: '完工收得率',
    value: summary.value.yield_rate ?? '—',
    unit: summary.value.completed ? '%' : '',
    detail: `已完工 ${summary.value.completed || 0} 项`,
    rate: Number(summary.value.yield_rate || 0),
    color: '#14b8a6',
    icon: DataAnalysis,
    tone: 'yield',
  },
])

const massFunnel = computed(() => (state.data?.mass_funnel || []).map(row => ({
  ...row,
  value: row.value == null ? null : row.value / (weightUnit.value === '吨' ? 1000 : 1),
})))

onMounted(load)
</script>

<template>
  <div class="os-page" v-loading="state.loading">
    <div class="page-head console-page-heading">
      <div class="console-page-lead">
        <span class="console-page-icon">
          <el-icon><DataAnalysis /></el-icon>
        </span>
        <div class="console-page-intro">
          <h2>委外进度</h2>
        </div>
      </div>
      <div class="console-page-extra">
        <el-button v-if="canWrite" class="ai-btn" :icon="AiIcon" @click="pdfImportOpen = true">上传PDF录入</el-button>
      </div>
    </div>

    <OutsourcingExecutionTable @production="openProduction">
      <template #summary>
        <section v-if="ingots.length" class="os-progress-totals" aria-label="当前订单范围汇总">
          <el-card
            v-for="statistic in statistics"
            :key="statistic.label"
            :class="['os-progress-stat', `is-${statistic.tone}`]"
            shadow="never"
          >
            <div class="os-progress-stat-main">
              <div class="os-progress-stat-top">
                <span class="os-progress-stat-label">{{ statistic.label }}</span>
                <span class="os-progress-stat-icon" aria-hidden="true">
                  <el-icon><component :is="statistic.icon" /></el-icon>
                </span>
              </div>
              <div class="os-progress-stat-value">
                {{ (statistic.value) }}
                <small v-if="statistic.unit">{{ statistic.unit }}</small>
              </div>
              <el-progress
                v-if="statistic.rate != null"
                :percentage="Math.min(100, Math.max(0, statistic.rate))"
                :color="statistic.color"
                :show-text="false"
                :stroke-width="4"
                class="os-stat-mini-bar"
              />
              <p><PlainText :text="statistic.detail" /></p>
            </div>
          </el-card>
        </section>
      </template>
    </OutsourcingExecutionTable>

    <el-collapse v-if="ingots.length" v-model="analysisPanels" class="os-progress-analysis os-section">
      <el-collapse-item name="weight">
        <template #title>
          <span class="console-panel-title">
            <el-icon><Histogram /></el-icon>
            <span>重量转化与工序损耗</span>
          </span>
        </template>
        <div v-if="analysisPanels.includes('weight')" class="os-analysis-grid">
          <el-card shadow="never">
            <template #header>
              <div class="chart-heading" style="margin-bottom: 0">
                <span class="console-panel-title">
                  <el-icon><Filter /></el-icon>
                  <strong>完工重量转化漏斗</strong>
                </span>
                <span class="chart-hint">样本：{{ mass(summary.finished_initial) }} {{ weightUnit }}</span>
              </div>
            </template>
            <OutsourcingFunnel v-if="summary.completed && massFunnel.every(row => row.value != null)" :rows="massFunnel" :unit="weightUnit" />
            <el-empty v-else :description="summary.completed ? '缺少工序重量数据' : '暂无已完工材料'" :image-size="64" />
          </el-card>

          <el-card shadow="never">
            <template #header>
              <div class="chart-heading" style="margin-bottom: 0">
                <span class="console-panel-title">
                  <el-icon><TrendCharts /></el-icon>
                  <strong>各工序损耗分布</strong>
                </span>
                <span class="chart-hint">单位：{{ weightUnit }}</span>
              </div>
            </template>
            <el-table :data="state.data.loss_by_process" class="table-mini" size="small" stripe>
              <el-table-column prop="process" label="工序" min-width="95" />
              <el-table-column label="加工道次" width="90">
                <template #default="{ row }">{{ (row.rounds) }}</template>
              </el-table-column>
              <el-table-column :label="`损耗（${weightUnit}）`" min-width="110">
                <template #default="{ row }">{{ mass(row.loss) }}</template>
              </el-table-column>
              <el-table-column label="损耗率" min-width="130">
                <template #default="{ row }">
                  <div class="os-loss-rate-cell">
                    <span>{{ row.loss_rate == null ? '—' : `${(row.loss_rate)}%` }}</span>
                    <el-progress
                      v-if="row.loss_rate != null"
                      :percentage="Math.min(100, Math.max(0, Number(row.loss_rate) * 5))"
                      :color="row.loss_rate > 5 ? '#f59e0b' : '#3b82f6'"
                      :show-text="false"
                      :stroke-width="5"
                    />
                  </div>
                </template>
              </el-table-column>
            </el-table>
          </el-card>
        </div>
      </el-collapse-item>
    </el-collapse>

    <el-empty v-if="!ingots.length && !state.loading && !state.error" description="暂无委外数据" />

    <ProductionOrderDialog v-if="productionDialog" :open="productionDialog" :order="selectedOrder" @close="productionDialog = false" />
    <OutsourcingPdfImportDialog v-if="pdfImportOpen" :open="pdfImportOpen" @close="pdfImportOpen = false" @created="pdfImported" />
  </div>
</template>

<style scoped>
.os-progress-totals {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 16px;
}

.os-progress-stat {
  --stat-color: #2563eb;
  --stat-background: #eff6ff;
  min-width: 0;
  border: 1px solid rgba(15, 23, 42, 0.07) !important;
  border-radius: 12px !important;
  background: #ffffff !important;
  box-shadow: var(--shadow-sm) !important;
  transition: transform 0.18s cubic-bezier(0.16, 1, 0.3, 1), box-shadow 0.18s ease, border-color 0.18s ease;
}

.os-progress-stat:hover {
  transform: translateY(-1px);
  border-color: rgba(37, 99, 235, 0.22) !important;
  box-shadow: var(--shadow-md) !important;
}

.os-progress-stat :deep(.el-card__body) {
  padding: 15px 16px !important;
}

.os-progress-stat-main {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.os-progress-stat-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.os-progress-stat-label {
  color: #475569;
  font-size: 12.5px;
  font-weight: 600;
  line-height: 1.4;
}

.os-progress-stat-value {
  margin-top: 8px;
  color: #0f172a;
  font-size: 23px;
  line-height: 1.25;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}

.os-progress-stat-value small {
  margin-left: 5px;
  color: #64748b;
  font-size: 12px;
  font-weight: 500;
}

.os-progress-stat p {
  margin: 6px 0 0;
  color: #64748b;
  font-size: 11.5px;
  line-height: 1.5;
}

.os-stat-mini-bar {
  margin-top: 6px;
}

.os-loss-rate-cell {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.os-progress-stat-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
  width: 30px;
  height: 30px;
  border-radius: 8px;
  background: var(--stat-background);
  color: var(--stat-color);
  font-size: 16px;
}

.os-progress-stat.is-waiting {
  --stat-color: #475569;
  --stat-border: #64748b;
  --stat-background: #f1f5f9;
}

.os-progress-stat.is-processing {
  --stat-color: #7c3aed;
  --stat-border: #8b5cf6;
  --stat-background: #f5f3ff;
}

.os-progress-stat.is-completed {
  --stat-color: #16a34a;
  --stat-border: #22c55e;
  --stat-background: #f0fdf4;
}

.os-progress-stat.is-pending {
  --stat-color: #d97706;
  --stat-border: #f59e0b;
  --stat-background: #fffbeb;
}

.os-progress-stat.is-yield {
  --stat-color: #0d9488;
  --stat-border: #14b8a6;
  --stat-background: #f0fdfa;
}

.os-progress-analysis {
  padding: 0 20px;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  box-shadow: 0 2px 10px rgba(15, 23, 42, 0.04);
}

.os-progress-analysis :deep(.el-collapse-item__header) {
  min-height: 56px;
  height: auto;
  line-height: 1.6;
  border-bottom: 0;
  font-weight: 600;
}

.os-progress-analysis :deep(.el-collapse-item__wrap) {
  border-bottom: 0;
}

.os-progress-analysis :deep(.el-collapse-item__content) {
  padding-bottom: 20px;
}

@media (max-width: 1400px) {
  .os-progress-totals {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (max-width: 700px) {
  .os-progress-totals {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px;
  }

  .os-progress-stat-icon {
    display: none;
  }

  .os-progress-analysis {
    padding: 0 14px;
  }
}
</style>
