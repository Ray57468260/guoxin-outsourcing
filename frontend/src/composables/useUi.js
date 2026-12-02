import { reactive } from 'vue'
import { ElMessage } from 'element-plus/es/components/message/index.mjs'

export const uiTaskState = reactive({
  active: false,
  title: '',
  scope: '',
  text: '',
  percent: null,
})

export function useUi() {
  const notify = (message, type = 'info') => {
    ElMessage({
      message,
      type: type === 'error' || type === 'success' || type === 'warning' ? type : 'info',
      duration: 3200,
    })
  }

  const setLoading = (loading, text = '处理中…', meta = {}) => {
    if (loading) {
      uiTaskState.active = true
      uiTaskState.text = text
      if (meta.title !== undefined) uiTaskState.title = meta.title
      if (meta.scope !== undefined) uiTaskState.scope = meta.scope
      uiTaskState.percent = typeof meta.percent === 'number'
        ? Math.max(0, Math.min(100, Math.round(meta.percent)))
        : null
      return
    }
    uiTaskState.active = false
    uiTaskState.title = ''
    uiTaskState.scope = ''
    uiTaskState.text = ''
    uiTaskState.percent = null
  }

  return { notify, setLoading, taskState: uiTaskState }
}
