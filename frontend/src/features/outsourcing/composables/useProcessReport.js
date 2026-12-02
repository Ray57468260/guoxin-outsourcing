import { onBeforeUnmount, ref, watch } from 'vue'

// 两类记录表共用请求、过期响应处理及下载，表格内容由各自组件维护。
export function useProcessReport(options, { api, apiErrorMessage, notify }) {
  const report = ref(null)
  const busy = ref(false)
  let generation = 0

  watch(options.selection, async () => {
    const current = ++generation
    report.value = null
    busy.value = false
    if (!options.enabled()) return

    busy.value = true
    try {
      const { data } = await api.get(options.endpoint(), { params: options.params() })
      if (current === generation) report.value = data
    } catch (error) {
      if (current === generation) {
        notify(apiErrorMessage(error, `${options.label()}记录表加载失败。`), 'error')
      }
    } finally {
      if (current === generation) busy.value = false
    }
  }, { immediate: true })

  onBeforeUnmount(() => { generation += 1 })

  async function download() {
    if (!report.value || busy.value) return
    const current = generation
    const filename = options.filename(report.value)
    busy.value = true
    try {
      const { data } = await api.get(options.endpoint(), {
        params: { ...options.params(), download: 'html' },
        responseType: 'blob',
      })
      const url = URL.createObjectURL(data)
      const link = document.createElement('a')
      link.href = url
      link.download = filename
      link.click()
      setTimeout(() => URL.revokeObjectURL(url), 30000)
    } catch (error) {
      notify(apiErrorMessage(error, `${options.label()}记录表下载失败。`), 'error')
    } finally {
      if (current === generation) busy.value = false
    }
  }

  return { report, busy, download }
}
