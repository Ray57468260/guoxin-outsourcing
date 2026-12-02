// 与材料照片页共用服务器配置，避免旧缓存把上传请求发往另一后端。
const { serverBase: baseUrl } = require('./photoApi')

function ensureBaseUrl() {
  const url = baseUrl()
  if (!url) {
    wx.showToast({ title: '请先设置服务器地址', icon: 'none' })
    return ''
  }
  return url
}

// JSON 请求，resolve 后端返回的 data，reject 时给出后端 detail 或网络错误。
function request(path, options) {
  const base = ensureBaseUrl()
  if (!base) return Promise.reject(new Error('未设置服务器地址'))
  const opts = options || {}
  return new Promise((resolve, reject) => {
    wx.request({
      url: base + '/api' + path,
      method: opts.method || 'GET',
      data: opts.data,
      timeout: opts.timeout || 60000,
      header: { 'Content-Type': 'application/json' },
      success(res) {
        if (res.statusCode >= 200 && res.statusCode < 300) {
          resolve(res.data)
        } else {
          const detail = res.data && res.data.detail ? res.data.detail : '请求失败（' + res.statusCode + '）'
          reject(new Error(typeof detail === 'string' ? detail : JSON.stringify(detail)))
        }
      },
      fail(err) {
        reject(new Error('无法连接服务器，请确认手机与电脑在同一 Wi-Fi 下'))
      },
    })
  })
}

// 单文件上传（wx.uploadFile 一次只能传一个文件）。
function uploadPhoto(path, filePath, formData) {
  const base = ensureBaseUrl()
  if (!base) return Promise.reject(new Error('未设置服务器地址'))
  return new Promise((resolve, reject) => {
    wx.uploadFile({
      url: base + '/api' + path,
      filePath,
      name: 'photos',
      formData,
      timeout: 120000,
      success(res) {
        let data = res.data
        try {
          data = JSON.parse(res.data)
        } catch (e) {
          // 保留原文
        }
        if (res.statusCode >= 200 && res.statusCode < 300) {
          resolve(data)
        } else {
          const detail = data && data.detail ? data.detail : '上传失败（' + res.statusCode + '）'
          reject(new Error(typeof detail === 'string' ? detail : JSON.stringify(detail)))
        }
      },
      fail() {
        reject(new Error('上传失败，请检查网络后重试'))
      },
    })
  })
}

module.exports = { baseUrl, request, uploadPhoto }
