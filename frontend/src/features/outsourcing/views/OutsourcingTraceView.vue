<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { Box, CircleCheck, OfficeBuilding, RefreshLeft, Search, SetUp } from '@element-plus/icons-vue'
import OutsourcingScope from '../components/OutsourcingScope.vue'
import OutsourcingMaterialTable from '../components/OutsourcingMaterialTable.vue'
import { debounce } from '../../../utils'
import { useOutsourcing } from '../composables/useOutsourcing'
const { state, load, ingots } = useOutsourcing()
const searchInput = ref('')
const filters = reactive({ search: '', factory: '', status: '' })

const hasActiveFilter = computed(() => Boolean(searchInput.value || filters.factory || filters.status))
const updateSearch = debounce(() => { filters.search = searchInput.value.trim().toLowerCase() })
const materials = computed(() => ingots.value.filter(item => {
  const text = [item.code, item.furnace, item.order_code, item.production_order_code, item.material, item.product]
    .join(' ').toLowerCase()
  return (!filters.search || text.includes(filters.search))
    && (!filters.factory || item.factory === filters.factory)
    && (!filters.status || item.status === filters.status)
}))

const statusCards = computed(() => [
  { key: '', label: '全部材料', count: ingots.value.length, color: '#2563eb', icon: Box },
  { key: 'waiting', label: '未开工', count: ingots.value.filter(item => item.status === 'waiting').length, color: '#64748b', icon: Box },
  { key: 'processing', label: '加工中', count: ingots.value.filter(item => item.status === 'processing').length, color: '#8b5cf6', icon: SetUp },
  { key: 'completed', label: '加工完成', count: ingots.value.filter(item => item.status === 'completed').length, color: '#22c55e', icon: CircleCheck },
])

const factoryStats = computed(() => {
  const list = (state.data?.factories || []).map(factory => ({
    name: factory,
    count: ingots.value.filter(item => item.factory === factory).length,
  }))
  return list.filter(item => item.count > 0)
})

function toggleStatus(key) {
  filters.status = filters.status === key ? '' : key
}

function toggleFactory(id) {
  filters.factory = filters.factory === id ? '' : id
}

function resetFilters() {
  searchInput.value = ''
  filters.search = ''
  filters.factory = ''
  filters.status = ''
}

onMounted(load)
</script>

<template>
  <div class="os-page" v-loading="state.loading">
    <div class="page-head console-page-heading">
      <div class="console-page-lead">
        <span class="console-page-icon">
          <el-icon><SetUp /></el-icon>
        </span>
        <div class="console-page-intro">
          <h2>加工跟踪</h2>
        </div>
      </div>
    </div>

    <OutsourcingScope />

    <section v-if="ingots.length" class="os-trace-overview">
      <div class="os-status-strip">
        <button
          v-for="card in statusCards"
          :key="card.key"
          type="button"
          :class="['os-status-pill-card', { 'is-active': filters.status === card.key }]"
          @click="toggleStatus(card.key)"
        >
          <span class="os-status-pill-dot" :style="{ background: card.color }" />
          <span class="os-status-pill-label">{{ card.label }}</span>
          <strong class="os-status-pill-count">{{ (card.count) }}</strong>
        </button>
      </div>

      <div v-if="factoryStats.length" class="os-factory-strip">
        <button
          v-for="factory in factoryStats"
          :key="factory.name"
          type="button"
          :class="['os-factory-chip', { 'is-active': filters.factory === factory.name }]"
          @click="toggleFactory(factory.name)"
        >
          <el-icon><OfficeBuilding /></el-icon>
          <span>{{ factory.name }}</span>
          <small>{{ (factory.count) }}</small>
        </button>
      </div>
    </section>

    <el-card shadow="never">
      <div class="os-filter-panel is-compact">
        <el-input
          v-model="searchInput"
          aria-label="搜索材料编号或炉号"
          placeholder="搜索材料编号 / 炉号 / 委外单 / 生产订单…"
          clearable
          :prefix-icon="Search"
          @input="updateSearch"
        />
        <el-select v-model="filters.factory" aria-label="当前受托工厂筛选" clearable placeholder="全部受托工厂">
          <el-option v-for="factory in state.data?.factories || []" :key="factory" :label="factory" :value="factory" />
        </el-select>
        <el-select v-model="filters.status" aria-label="材料加工状态筛选" clearable placeholder="全部状态">
          <el-option label="未开工" value="waiting" />
          <el-option label="加工中" value="processing" />
          <el-option label="加工完成" value="completed" />
        </el-select>
        <div class="os-filter-actions">
          <el-button :icon="RefreshLeft" :disabled="!hasActiveFilter" @click="resetFilters">重置</el-button>
        </div>
      </div>

      <OutsourcingMaterialTable
        :items="materials"
        show-order
      />
    </el-card>
  </div>
</template>

<style scoped>
.os-trace-overview {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px 16px;
  margin-bottom: 14px;
}

.os-status-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.os-status-pill-card {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 7px 14px;
  border: 1px solid #e2e8f0;
  border-radius: 999px;
  background: #ffffff;
  color: #475569;
  font: inherit;
  font-size: 12.5px;
  cursor: pointer;
  transition: all 0.16s ease;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.03);
}

.os-status-pill-card:hover {
  border-color: #93c5fd;
  background: #f8fbff;
}

.os-status-pill-card.is-active {
  border-color: #2563eb;
  background: #eff6ff;
  color: #1d4ed8;
  font-weight: 600;
}

.os-status-pill-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}

.os-status-pill-count {
  color: #0f172a;
  font-size: 13.5px;
  font-variant-numeric: tabular-nums;
}

.os-factory-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.os-factory-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  background: #ffffff;
  color: #475569;
  font: inherit;
  font-size: 12px;
  cursor: pointer;
  transition: all 0.15s ease;
}

.os-factory-chip:hover {
  border-color: #93c5fd;
  color: #2563eb;
}

.os-factory-chip.is-active {
  border-color: #2563eb;
  background: #eff6ff;
  color: #1d4ed8;
  font-weight: 600;
}

.os-factory-chip small {
  padding: 1px 6px;
  border-radius: 999px;
  background: #f1f5f9;
  color: #334155;
  font-size: 11px;
  font-weight: 600;
}

</style>
