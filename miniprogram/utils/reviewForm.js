function chinaDate(now = new Date()) {
  return new Date(now.getTime() + 8 * 60 * 60 * 1000).toISOString().slice(0, 10)
}

function chinaDateTime(value) {
  const text = String(value || '').trim()
  if (!text) return ''
  const stamp = new Date(text.replace(' ', 'T'))
  if (Number.isNaN(stamp.getTime())) return ''
  const local = new Date(stamp.getTime() + 8 * 60 * 60 * 1000).toISOString()
  return local.slice(0, 10) + ' ' + local.slice(11, 16)
}

function statusTone(status) {
  if (status === '待审核') return 'pending'
  if (status === '已确认') return 'confirmed'
  return 'changed'
}

function prepareQueueItem(item) {
  if (!item || typeof item !== 'object') return item
  return {
    ...item,
    statusTone: statusTone(item.status),
    submittedAtText: chinaDateTime(item.created_at),
  }
}

function prepareMaterial(ingot) {
  const route = ingot.process_route || []
  return { id: ingot.id, material_code: ingot.code, order_id: ingot.order_id, order_code: ingot.order_code,
    completed_steps: ingot.completed_steps, route,
    completed: ingot.status === 'completed',
    status: ingot.status === 'completed' ? '全部完成' : route.find(step => step.is_current_step)?.status || '待上报',
    pendingCount: route.filter(step => step.status === '待审核').length,
  }
}

function reviewDate(value) {
  const text = String(value || '').trim()
  if (!/^\d{4}-\d{2}-\d{2}(?:$|[T ])/.test(text)) return ''
  const calendar = new Date(text.slice(0, 10) + 'T00:00:00Z')
  if (Number.isNaN(calendar.getTime()) || calendar.toISOString().slice(0, 10) !== text.slice(0, 10)) return ''
  let local = text
  if (/(?:Z|[+-]\d{2}:?\d{2})$/.test(text)) {
    const stamp = new Date(text.replace(' ', 'T'))
    if (Number.isNaN(stamp.getTime())) return ''
    local = new Date(stamp.getTime() + 8 * 60 * 60 * 1000).toISOString()
  }
  return local.slice(0, 10)
}

function recognizedValues(photos, readValue) {
  const groups = new Map()
  photos.forEach((photo, index) => {
    const raw = readValue(photo.fields || {})
    if (raw === '' || raw === undefined || raw === null) return
    const value = String(raw)
    if (!groups.has(value)) groups.set(value, [])
    groups.get(value).push(index + 1)
  })
  return Array.from(groups, ([value, numbers]) => ({ value, source: '照片 ' + numbers.join('、') }))
}

function recognizedWeight(fields) {
  if (fields.weight_kg !== '' && fields.weight_kg != null) return fields.weight_kg
  const factor = { kg: 1, t: 1000, g: 0.001 }[String(fields.weight_unit || '').toLowerCase()]
  const reading = Number(fields.weight_reading)
  if (fields.weight_basis !== 'net' || !factor || !Number.isFinite(reading) || reading <= 0) return ''
  return String(Number((reading * factor).toFixed(6)))
}

function prepareReview(review) {
  const photos = review.photos || []
  const date = reviewDate(review.performed_at)
  const recognizedCount = photos.filter(photo => photo.recognized).length
  return {
    ...review,
    photos,
    recognizedCount,
    pendingCount: photos.length - recognizedCount,
    readOnly: review.confirmed || review.is_current_step === false,
    statusText: review.confirmed ? '已确认' : review.is_current_step === false ? '进度已变化' : review.can_confirm ? '待人工确认' : '待先识别',
    fields: (review.fields || []).map(field => ({
      ...field,
      recognizedValues: recognizedValues(photos, fields => fields[field.key]),
    })),
    recognizedWeights: recognizedValues(photos, recognizedWeight),
    recognizedDates: recognizedValues(photos, fields => reviewDate(fields.processed_at || fields.measured_at)),
    performedDate: date,
    performed_at: date,
    maxDate: chinaDate(),
  }
}

module.exports = { prepareReview, prepareQueueItem, prepareMaterial, reviewDate, chinaDate }
