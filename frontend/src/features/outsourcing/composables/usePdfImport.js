import { computed, onBeforeUnmount, ref, watch } from 'vue'
import api, { apiErrorMessage } from '../../../api/client'

const STORAGE_KEY = 'outsourcing-pdf-import'
const ACTIVE_STATES = ['queued', 'running', 'retrying']

export function usePdfImport(open) {
  const qualityFile = ref(null)
  const job = ref(null)
  const result = ref(null)
  const draft = ref(null)
  const busy = ref(false)
  const saving = ref(false)
  const errorText = ref('')
  const localUrl = ref('')
  const originalUrl = computed(() => localUrl.value || job.value?.source_url || '')
  const progress = computed(() => job.value?.page_count
    ? Math.floor(job.value.completed_pages / job.value.page_count * 100) : 0)
  const progressText = computed(() => job.value?.detail || '正在上传原件…')
  let timer = null
  let generation = 0

  function remember() {
    try {
      if (job.value) sessionStorage.setItem(STORAGE_KEY, JSON.stringify({ id: job.value.id, draft: draft.value }))
      else sessionStorage.removeItem(STORAGE_KEY)
    } catch { /* 浏览器存储不可用时，当前弹窗仍可正常使用。 */ }
  }
  watch(draft, remember, { deep: true })

  function stopPolling() {
    clearTimeout(timer)
    timer = null
    generation += 1
  }

  function accept(data) {
    job.value = data
    qualityFile.value ||= { name: data.filename, size: data.file_size }
    busy.value = ACTIVE_STATES.includes(data.state)
    errorText.value = data.state === 'failed' ? data.detail : ''
    if (data.state === 'ready') {
      result.value = data.result
      draft.value ||= data.result.draft
    }
    if (data.state === 'imported') {
      job.value = null
      qualityFile.value = null
      draft.value = null
      result.value = null
    }
    remember()
  }

  async function poll(id, currentGeneration) {
    try {
      const { data } = await api.get(`/outsourcing/pdf-import/jobs/${id}/`)
      if (currentGeneration !== generation) return
      accept(data)
      if (busy.value && open.value) timer = setTimeout(() => poll(id, currentGeneration), 2000)
    } catch (error) {
      if (currentGeneration !== generation) return
      busy.value = false
      errorText.value = apiErrorMessage(error, '读取识别进度失败，请点击继续查看。')
    }
  }

  async function recognize() {
    if (busy.value || saving.value) return
    stopPolling()
    const currentGeneration = generation
    busy.value = true
    errorText.value = ''
    try {
      if (job.value) {
        if (job.value.state === 'failed') {
          const { data } = await api.post(`/outsourcing/pdf-import/jobs/${job.value.id}/retry/`, {})
          if (currentGeneration !== generation) return
          accept(data)
        }
      } else {
        if (!(qualityFile.value instanceof File)) return
        const body = new FormData()
        body.append('quality_file', qualityFile.value)
        const { data } = await api.post('/outsourcing/pdf-import/jobs/', body, { timeout: 120000 })
        if (currentGeneration !== generation) return
        accept(data)
      }
      if (job.value) await poll(job.value.id, currentGeneration)
    } catch (error) {
      if (currentGeneration !== generation) return
      busy.value = false
      errorText.value = apiErrorMessage(error, '提交识别任务失败。')
    }
  }

  async function selectFile(file) {
    stopPolling()
    if (localUrl.value) URL.revokeObjectURL(localUrl.value)
    localUrl.value = URL.createObjectURL(file)
    qualityFile.value = file
    job.value = null
    result.value = null
    draft.value = null
    busy.value = false
    remember()
    await recognize()
  }

  async function confirm() {
    saving.value = true
    errorText.value = ''
    try {
      const { data } = await api.post(`/outsourcing/pdf-import/jobs/${job.value.id}/confirm/`,
        { draft: draft.value }, { timeout: 120000 })
      job.value = null
      draft.value = null
      result.value = null
      qualityFile.value = null
      remember()
      return data
    } catch (error) {
      errorText.value = apiErrorMessage(error, 'PDF录入失败。')
      return null
    } finally {
      saving.value = false
    }
  }

  watch(open, visible => {
    if (!visible) {
      // Closing the dialog does not cancel the server job; stop only status polling.
      stopPolling()
      busy.value = false
      return
    }
    if (!job.value) {
      try {
        const stored = JSON.parse(sessionStorage.getItem(STORAGE_KEY) || 'null')
        if (stored?.id) {
          job.value = { id: stored.id }
          draft.value = stored.draft || null
        }
      } catch { /* 忽略失效的本地记录。 */ }
    }
    if (job.value) {
      busy.value = true
      poll(job.value.id, generation)
    }
  }, { immediate: true })

  onBeforeUnmount(() => {
    stopPolling()
    if (localUrl.value) URL.revokeObjectURL(localUrl.value)
  })

  return { qualityFile, job, result, draft, busy, saving, errorText, originalUrl,
    progress, progressText, selectFile, recognize, confirm }
}
