import { reactive } from 'vue'

export const loadingState = reactive({
  visible: false,
  value: 0,
})

function createLoadingProgress(update) {
  let pending = 0
  let value = 0
  let visible = false
  let showTimer = null
  let tickTimer = null
  let hideTimer = null

  const publish = () => update({ visible, value })

  function start() {
    pending += 1
    if (pending === 1) {
      clearTimeout(hideTimer)
      visible = false
      value = 0
      publish()
      showTimer = setTimeout(() => {
        visible = true
        value = 0.08
        publish()
        tickTimer = setInterval(() => {
          const step = (0.9 - value) * 0.12
          value = Math.min(0.9, value + step)
          publish()
        }, 240)
      }, 100)
    }

    let finished = false
    return () => {
      if (finished) return
      finished = true
      pending = Math.max(0, pending - 1)
      if (pending > 0) return
      clearTimeout(showTimer)
      clearInterval(tickTimer)
      if (!visible) return
      value = 1
      publish()
      hideTimer = setTimeout(() => {
        visible = false
        value = 0
        publish()
      }, 260)
    }
  }

  return { start }
}

export const pageLoading = createLoadingProgress((state) => {
  loadingState.visible = state.visible
  loadingState.value = state.value
})

export function trackPageRequests(client) {
  client.interceptors.request.use(
    (config) => {
      config.__finishLoading = pageLoading.start()
      return config
    },
    (error) => Promise.reject(error),
  )

  client.interceptors.response.use(
    (response) => {
      if (typeof response?.config?.__finishLoading === 'function') {
        response.config.__finishLoading()
      }
      return response
    },
    (error) => {
      if (typeof error?.config?.__finishLoading === 'function') {
        error.config.__finishLoading()
      }
      return Promise.reject(error)
    },
  )
}
