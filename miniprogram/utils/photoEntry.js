const TOKEN = /^[A-Za-z0-9_-]{43}$/
function parseEntry(raw) {
  const value = String(raw || '').trim()
  if (TOKEN.test(value)) return value
  if (value.startsWith('guoxin-photo:')) {
    const token = value.slice('guoxin-photo:'.length)
    return TOKEN.test(token) ? token : ''
  }
  // 仅提取材料凭证，不采用链接的域名作为API地址，不接受重复或嵌套编码。
  if (!/^https:\/\/[^/?#\s]+(?:\/[^?#\s]*)?\?/.test(value)) return ''
  const query = value.split('?')[1].split('#')[0]
  const parts = query.split('&').filter(part => part.startsWith('token='))
  if (parts.length !== 1) return ''
  const token = parts[0].slice(6)
  return TOKEN.test(token) ? token : ''
}
function launchToken(query) {
  if (!query) return ''
  if (query.q) {
    try { return parseEntry(decodeURIComponent(query.q)) } catch (_) { return '' }
  }
  return parseEntry(query.token)
}
module.exports = { parseEntry, launchToken }
