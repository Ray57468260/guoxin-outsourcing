<script setup>
import { Filter, Refresh } from '@element-plus/icons-vue'
import { useOutsourcing } from '../composables/useOutsourcing'

defineProps({ filterOrders: { type: Boolean, default: true } })
const { state, load, selectOrder, weightUnit } = useOutsourcing()
</script>

<template>
  <el-alert
    v-if="state.error"
    class="os-demo-alert"
    :title="state.error"
    type="error"
    show-icon
    :closable="false"
  >
    <el-button @click="load">重新加载</el-button>
  </el-alert>

  <section class="os-scope-card" aria-label="委外数据范围与操作栏">
    <div class="os-scope-bar">
      <div class="os-scope-left">
        <div v-if="filterOrders" class="os-order-select">
          <span class="os-order-select-label">
            <el-icon><Filter /></el-icon>
            <span>委外单</span>
          </span>
          <el-select
            :model-value="state.order"
            aria-label="委外单范围"
            clearable
            filterable
            placeholder="全部委外单"
            :disabled="state.loading"
            @change="selectOrder"
          >
            <el-option
              v-for="order in state.data?.orders || []"
              :key="order.id"
              :value="order.id"
              :label="`${order.code} · ${order.production_order_code || '未关联订单'}`"
            />
          </el-select>
        </div>
        <slot name="left" />
      </div>

      <div class="os-scope-actions">
        <el-radio-group v-model="weightUnit" aria-label="重量单位">
          <el-radio-button value="kg">kg</el-radio-button>
          <el-radio-button value="吨">吨</el-radio-button>
        </el-radio-group>
        <el-button :icon="Refresh" :loading="state.loading" @click="load">刷新</el-button>
        <slot name="extra" />
      </div>
    </div>
    <slot name="filters" />
  </section>
</template>
