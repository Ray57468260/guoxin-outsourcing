const STORAGE_KEY = 'guoxin-route-reload'
const RETRY_INTERVAL = 60_000

export function isChunkLoadError(error) {
  return /Failed to fetch dynamically imported module|Importing a module script failed|error loading dynamically imported module|Unable to preload CSS|Loading chunk .+ failed/i.test(error?.message || '')
}

export function createChunkRecovery({ getStorage, reload, now = Date.now }) {
  let reloading = false

  return {
    recover(error, target, href) {
      if (!isChunkLoadError(error) || reloading) return false
      try {
        const storage = getStorage()
        const previous = JSON.parse(storage.getItem(STORAGE_KEY) || 'null')
        if (previous && now() - previous.at < RETRY_INTERVAL) return false
        // 先记录重试，再刷新；新页面加载仍失败时不能无限刷新。
        storage.setItem(STORAGE_KEY, JSON.stringify({ target, at: now() }))
      } catch {
        // 无法保留跨刷新标记时，交给页面错误提示，避免形成刷新循环。
        return false
      }
      reloading = true
      reload(href)
      return true
    },
    loaded(target) {
      try {
        const storage = getStorage()
        const previous = JSON.parse(storage.getItem(STORAGE_KEY) || 'null')
        if (previous?.target === target) storage.removeItem(STORAGE_KEY)
      } catch { /* 浏览器可禁用存储。 */ }
    },
  }
}
