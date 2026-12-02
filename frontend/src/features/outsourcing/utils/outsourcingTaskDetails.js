function processPass(item, task) {
  const operations = item.operations.filter(operation => operation.process === task.process)
  return operations.findIndex(operation => operation.sequence === task.sequence) + 1
    || item.steps.slice(0, task.sequence).filter(process => process === task.process).length
}

export function taskMaterialDetail(item, task) {
  const pass = processPass(item, task)
  const operation = item.operations.find(operation => operation.sequence === task.sequence)
  const record = item.records.find(record => record.sequence === task.sequence)
  const captures = (item.pending_photos || []).filter(capture => {
    if (!Object.keys(capture.photos || {}).length) return false
    return capture.processing
      ? capture.processing.process === task.process && capture.processing.process_pass === pass
      : capture.operation?.sequence === task.sequence
  })
  const photos = Object.values(record?.photos || {}).map(url => ({
    url, label: record.source === 'document' ? '质量文件原页' : '加工归档照片',
  }))
  const seen = new Set(photos.map(photo => photo.url))
  for (const capture of captures) {
    for (const url of Object.values(capture.photos || {})) {
      if (!seen.has(url)) {
        seen.add(url)
        photos.push({ url, label: '过程截图' })
      }
    }
  }
  const route = item.process_route?.find(step => step.sequence === task.sequence)
  const batches = (item.processing_batches || []).filter(row => row.sequence === task.sequence)
  return { item, operation, record, captures, photos, processPass: pass, route, batches }
}

export function actualSpec(detail) {
  const values = detail.record?.actual_values || {}
  if (values.product_spec_mm) return values.product_spec_mm
  if (values.section_shape === 'round' && values.diameter_mm) return `Φ${values.diameter_mm}`
  if (values.section_shape === 'rectangle' && values.width_mm && values.thickness_mm) {
    return `${values.width_mm}×${values.thickness_mm}`
  }
  const required = detail.operation?.requirements?.output_spec
  return required ? `${required}（要求）` : '未配置'
}

export function actualQuantity(detail) {
  if (detail.route?.batch_progress?.batch_count) return detail.route.batch_progress.completed_quantity
  const value = detail.record?.actual_values?.quantity
  return value == null || value === '' ? '未记录' : value
}
