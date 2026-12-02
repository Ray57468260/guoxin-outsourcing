import { computed, reactive, toRef } from 'vue'
import api, { apiErrorMessage } from '../../../api/client'
import { useUi } from '../../../composables/useUi'

const state = reactive({ data: null, order: '', loading: false, error: '', weightUnit: 'kg' })
let generation = 0

export const weightLabel = value => value == null ? '未记录' : Number(value).toLocaleString('zh-CN', { maximumFractionDigits: 3 })
export const sensitiveWeightLabel = value => (weightLabel(value))
export const timeLabel = value => /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : new Date(value).toLocaleString('zh-CN', { hour12: false })
export const statusLabel = value => ({ waiting: '未开工', processing: '加工中', completed: '加工完成' })[value] || value
export const statusTone = value => ({ waiting: 'info', processing: 'primary', completed: 'success' })[value] || 'info'
export const photoKinds = [{ key: 'plate', label: '钢锭铭牌', hint: '拍清编号、订单号与二维码' }, { key: 'process', label: '加工工序', hint: '拍清工序与加工后的产物' }, { key: 'weight', label: '称重读数', hint: '拍清秤上产物与重量读数' }]

export function useOutsourcing() {
  const { notify } = useUi()
  async function load() {
    const request = ++generation
    state.loading = true
    state.error = ''
    try {
      const { data } = await api.get('/outsourcing/workspace/', { params: { order: state.order || undefined } })
      if (request === generation) state.data = data
    } catch (error) {
      if (request === generation) {
        state.error = apiErrorMessage(error, '外协加工数据加载失败。')
        notify(state.error, 'error')
      }
    } finally {
      if (request === generation) state.loading = false
    }
  }
  async function selectOrder(value) {
    state.order = value || ''
    await load()
  }
  // 服务端始终使用 kg；吨保留六位小数，切换单位不丢失克级精度。
  const mass = value => (value == null ? '未记录' : (Number(value) / (state.weightUnit === '吨' ? 1000 : 1)).toLocaleString('zh-CN', { maximumFractionDigits: state.weightUnit === '吨' ? 6 : 3 }))
  return { state, load, selectOrder, mass, weightUnit: toRef(state, 'weightUnit'), ingots: computed(() => state.data?.ingots || []) }
}
