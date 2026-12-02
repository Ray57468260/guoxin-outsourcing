const { serverBase } = require('./photoApi')
let sessionBase = ''
let cookies = {}
let csrf = ''

function clearSession() { cookies = {}; csrf = ''; sessionBase = '' }
function request(path, options = {}) {
  const base = serverBase()
  if (base !== sessionBase) { clearSession(); sessionBase = base }
  if (!/^https?:\/\//.test(base)) return Promise.reject(new Error('请先设置服务器地址。'))
  return new Promise((resolve, reject) => {
    wx.request({ url: base + '/api' + path, method: options.method || 'GET', data: options.data,
      timeout: options.timeout || 120000,
      header: { 'Content-Type': options.contentType || 'application/json', Origin: base, Cookie: Object.entries(cookies).map(([key, value]) => key + '=' + value).join('; '), 'X-CSRFToken': csrf },
      success(res) {
        if (sessionBase !== base) { reject(new Error('服务器已切换，请重新登录。')); return }
        const headers = res.header || {}
        const raw = res.cookies || headers['Set-Cookie'] || headers['set-cookie'] || []
        const lines = Array.isArray(raw) ? raw : raw.split(/,(?=\s*[\w-]+=)/)
        lines.forEach(line => {
          const match = /^\s*([^=;\s]+)=([^;]*)/.exec(line)
          if (match) cookies[match[1]] = match[2]
        })
        if (res.data?.csrf_token) csrf = res.data.csrf_token
        if (res.statusCode >= 200 && res.statusCode < 300) resolve(res.data)
        else {
          const error = new Error(typeof res.data?.detail === 'string' ? res.data.detail : '请求失败，请重试。')
          error.statusCode = res.statusCode
          if (res.statusCode === 401) clearSession()
          reject(error)
        }
      }, fail() { reject(new Error('网络连接失败，请重试。')) },
    })
  })
}
function photo(url) {
  const base = serverBase()
  if (sessionBase !== base || !url.startsWith('/api/outsourcing/')) return Promise.reject(new Error('请重新登录后查看照片。'))
  return new Promise((resolve, reject) => wx.downloadFile({ url: base + url,
    header: { Cookie: Object.entries(cookies).map(([key, value]) => key + '=' + value).join('; ') },
    success(res) { if (res.statusCode === 200 && sessionBase === base) resolve(res.tempFilePath); else reject(new Error('原图加载失败，请刷新或重新登录。')) },
    fail() { reject(new Error('原图加载失败，请检查网络。')) },
  }))
}
async function saveProcess(path, payload, photos = []) {
  if (!photos.length) return request(path, { method: 'POST', data: { payload: JSON.stringify(payload) } })
  const base = serverBase()
  if (sessionBase !== base) throw new Error('请重新登录后保存。')
  const { processMultipart } = require('./processForm')
  const files = []
  for (const photo of photos) {
    const data = await new Promise((resolve, reject) => wx.getFileSystemManager().readFile({ filePath: photo.path,
      success: result => resolve(result.data), fail: () => reject(new Error('补充照片读取失败，请重新选择。')),
    }))
    files.push(data)
  }
  if (sessionBase !== base || serverBase() !== base) throw new Error('服务器已切换，请重新登录。')
  const body = processMultipart(payload, files)
  return request(path, { method: 'POST', data: body.data, contentType: body.contentType })
}
module.exports = { request, photo, clearSession, saveProcess }
