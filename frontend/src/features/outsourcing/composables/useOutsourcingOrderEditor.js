import { computed, ref, watch } from 'vue'

export function useOutsourcingOrderEditor({ props, state, api, onError }) {
  const selectedId = ref('')
  const factoryRows = ref([])
  const factoryLoading = ref(false)
  const order = computed(() => state.data?.batches?.find(item => item.id === props.order?.id) || props.order)
  const selected = computed(() => state.data?.production_orders?.find(item => item.id === selectedId.value))
  const linked = computed(() => !!order.value?.production_order_id && selectedId.value === order.value.production_order_id)
  const production = computed(() => state.data?.production_orders?.find(item => item.id === order.value?.production_order_id))
  const operations = computed(() => {
    if (!order.value) return (selected.value?.operations || []).map(operation => ({ ...operation, configuration: operation }))
    return factoryRows.value.map(row => {
      const configuration = production.value?.operations?.find(operation => operation.sequence === row.sequence)
      return { ...row, configuration, requirements: configuration?.requirements,
        label: `第 ${row.sequence} 道 · ${state.data?.processes?.[row.process] || '未配置工序'}` }
    })
  })

  watch(() => [props.open, props.order?.id], async ([open, orderId], _previous, onCleanup) => {
    let cancelled = false
    onCleanup(() => { cancelled = true })
    if (!open) return
    // 按需挂载时 open 已为 true，首次也必须读取批次工序，不依赖生产订单关联。
    selectedId.value = order.value ? order.value.production_order_id || '' : state.data?.production_orders?.[0]?.id || ''
    factoryRows.value = []
    factoryLoading.value = !!orderId
    if (!orderId) return
    try {
      const { data } = await api.get(`/outsourcing/orders/${orderId}/process-factories/`)
      if (!cancelled) factoryRows.value = data
    } catch (error) {
      if (!cancelled) onError(error)
    } finally {
      if (!cancelled) factoryLoading.value = false
    }
  }, { immediate: true })

  return { selectedId, selected, linked, factoryRows, factoryLoading, operations }
}
