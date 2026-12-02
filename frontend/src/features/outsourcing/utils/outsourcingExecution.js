import { matchesDateRange } from './outsourcingDates.js'

export function groupMaterialsByOrder(materials) {
  const groups = new Map()
  for (const material of materials) {
    if (!groups.has(material.order_id)) groups.set(material.order_id, [])
    groups.get(material.order_id).push(material)
  }
  return groups
}

export function batchStatus(batch) {
  if (batch.completed === batch.count) return 'completed'
  return Number(batch.processing_weight) || batch.completed ? 'processing' : 'waiting'
}

function matchesFactory(row, factoryName, view, materials) {
  if (!factoryName) return true
  if (view === 'batches') return materials.some(item => item.factory === factoryName)
  return row.factory === factoryName
    || row.ready_factories.some(factory => factory.name === factoryName)
    || materials.some(item => item.records.some(record =>
      record.sequence === row.sequence && record.factory === factoryName))
}

export function filterExecutionRows(rows, view, filters, materialsByOrder) {
  return rows.filter(row => {
    const text = [row.order_code, row.production_order_code, row.production_batch,
      row.material, row.product, row.label].join(' ').toLowerCase()
    const materials = materialsByOrder.get(view === 'batches' ? row.id : row.order_id) || []
    const status = view === 'batches' ? batchStatus(row) : row.status
    return (!filters.search || text.includes(filters.search))
      && matchesFactory(row, filters.factory, view, materials)
      && (!filters.status || status === filters.status)
      && matchesDateRange(row, filters.dateField, filters.dateRange)
  })
}
