function normalizeCellValue(value) {
  if (value === null || value === undefined) return ''
  if (Array.isArray(value)) return value.map(normalizeCellValue).join(',')
  if (typeof value === 'object') {
    return Object.keys(value)
      .sort()
      .map(key => `${key}:${normalizeCellValue(value[key])}`)
      .join(',')
  }
  return String(value)
}

/**
 * 按实际业务依赖字段生成行集合签名，避免对无关字段或整棵对象树做深度监听与全量重算。
 */
export function buildRowsValueHash(rows, keys = []) {
  if (!Array.isArray(rows) || !rows.length) return '0'
  const fieldList = Array.isArray(keys) && keys.length ? keys : null
  return rows
    .map((row, index) => {
      if (!row || typeof row !== 'object') return `${index}:${normalizeCellValue(row)}`
      const targetKeys = fieldList || Object.keys(row).sort()
      const part = targetKeys
        .map(key => `${key}=${normalizeCellValue(row[key])}`)
        .join('&')
      return `${row.id ?? index}#${part}`
    })
    .join('|')
}
