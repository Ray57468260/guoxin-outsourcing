export function processingDateLabel(row) {
  if (!row.processing_started_on) return '未记录'
  if (row.processing_started_on === row.last_processed_on) return row.processing_started_on
  return `${row.processing_started_on} 至 ${row.last_processed_on}`
}

export function matchesDateRange(row, field, range) {
  if (!range || range.length !== 2) return true
  const dates = field === 'processing' ? row.processing_dates || [] : [row[field]]
  return dates.some(date => date && date >= range[0] && date <= range[1])
}
