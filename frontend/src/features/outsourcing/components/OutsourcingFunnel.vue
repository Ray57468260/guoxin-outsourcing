<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { init } from '../../../utils/charts'
import { weightLabel } from '../composables/useOutsourcing'

const props = defineProps({ rows: { type: Array, default: () => [] }, unit: { type: String, default: 'kg' } })
const valueLabel = value => (props.unit === '吨' ? Number(value || 0).toLocaleString('zh-CN', { maximumFractionDigits: 6 }) : weightLabel(value))
const element = ref(null)
let chart
let observer
function render() {
  if (!element.value) return
  if (!chart) chart = init(element.value)
  chart.setOption({
    color: ['#409eff', '#5b8ff9', '#69a5e8', '#36a8b5', '#30a68b'],
    tooltip: { show: false },
    series: [{
      type: 'funnel', sort: 'none', left: '5%', top: 12, bottom: 12, width: '90%', gap: 5,
      min: 0, max: Math.max(1, props.rows[0]?.value || 0), minSize: '8%', maxSize: '100%',
      label: { show: false },
      labelLine: { show: false }, itemStyle: { borderColor: '#fff', borderWidth: 2 },
      data: props.rows,
    }],
  }, true)
}
watch(() => [props.rows, props.unit], async () => { await nextTick(); render() })
onMounted(() => {
  render()
  observer = new ResizeObserver(() => chart?.resize())
  observer.observe(element.value)
})
onBeforeUnmount(() => { observer?.disconnect(); chart?.dispose() })
</script>

<template><div class="funnel-container"><div ref="element" class="outsourcing-funnel" aria-hidden="true" /><div class="funnel-labels"><div v-for="row in rows" :key="row.name"><span>{{ row.name }}</span><span>{{ valueLabel(row.value) }} {{ unit }}</span></div></div></div></template>

<style scoped>
.funnel-container { position: relative; }
.outsourcing-funnel { width: 100%; height: 300px; }
.funnel-labels { position: absolute; inset: 12px 5%; display: grid; grid-auto-rows: 1fr; gap: 5px; pointer-events: none; }
.funnel-labels > div { display: flex; flex-direction: column; align-items: center; justify-content: center; color: #fff; font-size: 12px; line-height: 20px; }
</style>
