const { API_BASE_URL } = require('../config')
function serverBase() {
  return String(API_BASE_URL || wx.getStorageSync('serverBaseUrl') || '').trim().replace(/\/+$/, '')
}
function responseData(res) {
  let data = res.data
  if (typeof data === 'string') {
    try { data = JSON.parse(data) } catch (_) { data = {} }
  }
  if (res.statusCode >= 200 && res.statusCode < 300) return data
  let detail = data && data.detail
  if (res.statusCode === 429) detail = '提交过于频繁，请稍后重试，照片已保留。'
  if (res.statusCode === 413) detail = '照片过大，请压缩到10MB以内后重新选择。'
  const error = new Error(typeof detail === 'string' ? detail : '请求失败，请稍后重试。')
  error.statusCode = res.statusCode
  throw error
}
function transportError(failure, uploading) {
  const raw = typeof failure?.errMsg === 'string' ? failure.errMsg : ''
  // 诊断只匹配错误描述，避免URL或临时文件路径中的词语造成误分类。
  const description = raw.replace(/[a-z][a-z0-9+.-]*:\/\/[^\s"'<>]+/gi, '')
  let category = 'network'
  let message = '【网络连接】连接失败，请检查网络后重试。'
  if (/not in domain list|url.*not.*allowed|合法域名|域名.*(?:未配置|校验失败|不在)/i.test(description)) {
    category = 'domain'
    message = uploading
      ? '【上传域名】域名校验未通过，请检查微信后台uploadFile合法域名配置。'
      : '【请求域名】域名校验未通过，请检查微信后台request合法域名配置。'
  } else if (/\b(?:ssl|tls)\b|\bERR_(?:SSL|TLS)_[A-Z_]+\b|certificate|\bhand[\s_-]*shake\b|证书|握手/i.test(description)) {
    category = 'tls'
    message = '【安全连接】TLS证书或握手失败，请检查服务器证书与安全连接配置。'
  } else if (/time[\s_-]*out|timed out|超时/i.test(description)) {
    category = 'timeout'
    message = '【连接超时】本次请求超时，请稍后重试。'
  } else if (/no such file|file.*(?:not exist|not found)|(?:临时)?文件.*(?:不存在|找不到)/i.test(description)) {
    category = 'file'
    message = '【照片文件】临时照片无法找到，请移除该照片后重新拍摄或选择。'
  }
  const code = failure?.errCode
  const numericCode = typeof code === 'number' ? code : typeof code === 'string' && /^-?\d{1,10}$/.test(code) ? Number(code) : NaN
  const errCode = Number.isSafeInteger(numericCode) ? numericCode : undefined
  if (errCode !== undefined) message += '（错误码：' + errCode + '）'
  if (uploading) message += category === 'file' ? ' 失败记录已保留，请重新选择照片。' : ' 照片已保留。'
  const error = new Error(message)
  error.category = category
  if (errCode !== undefined) error.errCode = errCode
  // 仅供开发者在内存调试，不能进入页面、console或可序列化的诊断对象。
  Object.defineProperty(error, 'rawErrMsg', { value: raw, enumerable: false })
  return error
}
function photoRequest(base, token, photo, selection, validateOnly = false) {
  if (!/^https?:\/\//.test(base)) return Promise.reject(new Error('请先返回首页设置服务器地址。'))
  const options = { url: base + '/api/outsourcing/public-photo-upload/', header: { 'X-Upload-Token': token }, timeout: 120000 }
  return new Promise((resolve, reject) => {
    options.success = res => { try { resolve(responseData(res)) } catch (error) { reject(error) } }
    options.fail = failure => reject(transportError(failure, !!photo))
    if (photo) wx.uploadFile(Object.assign(options, { filePath: photo.path, name: 'photos', formData: {
      submission_id: photo.submissionId, process: selection.process, process_pass: selection.process_pass, ticket: selection.ticket,
      ...(photo.uploadGroup ? { upload_group: photo.uploadGroup, photo_index: photo.photoIndex, photo_count: photo.photoCount } : {}),
      ...(validateOnly ? { validate_only: 'true' } : {}),
    } }))
    else wx.request(Object.assign(options, { method: 'GET' }))
  })
}
module.exports = { serverBase, photoRequest }
