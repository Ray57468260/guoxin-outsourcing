export function parseSseBuffer(buffer) {
  const normalized = buffer.replace(/\r\n/g, '\n')
  const blocks = normalized.split('\n\n')
  const rest = blocks.pop() || ''
  const events = []
  for (const block of blocks) {
    if (!block.trim()) continue
    let event = 'message'
    const dataLines = []
    for (const line of block.split('\n')) {
      if (line.startsWith('event:')) event = line.slice(6).trim()
      else if (line.startsWith('data:')) dataLines.push(line.slice(5).trimStart())
    }
    if (!dataLines.length) continue
    try {
      events.push({ event, data: JSON.parse(dataLines.join('\n')) })
    } catch {
      /* 忽略无法解析的分片 */
    }
  }
  return { events, rest }
}

export async function readHttpError(response, fallback = '请求失败。') {
  const text = await response.text()
  try {
    const data = JSON.parse(text)
    if (typeof data.detail === 'string') return data.detail
  } catch {
    /* 非 JSON */
  }
  return text || fallback
}

/** 读取 response 的 SSE 流并逐事件回调；返回是否收到过内容。 */
export async function consumeSseStream(response, handleEvent) {
  if (!response.body) return false
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  while (true) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const parsed = parseSseBuffer(buffer)
    buffer = parsed.rest
    parsed.events.forEach((item) => handleEvent(item.event, item.data))
  }
  if (buffer.trim()) {
    const parsed = parseSseBuffer(`${buffer}\n\n`)
    parsed.events.forEach((item) => handleEvent(item.event, item.data))
  }
  return true
}
