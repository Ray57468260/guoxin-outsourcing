const thermalFields = ['hold_temperature_c', 'hold_minutes', 'product_spec_mm', 'quantity', 'quantity_unit']
const measurementFields = ['section_shape', 'width_mm', 'thickness_mm', 'diameter_mm', 'length_mm', 'quantity', 'quantity_unit']
const primaryFields = {
  forging: thermalFields,
  'hot-rolling': thermalFields,
  annealing: ['heating_temperature_c', 'hold_minutes', 'cooling_method', 'quantity', 'quantity_unit'],
}

export const editFieldOptions = {
  section_shape: [{ value: 'round', label: '圆形' }, { value: 'rectangle', label: '矩形' }],
  weight_basis: [{ value: 'unknown', label: '未确认' }, { value: 'net', label: '净重' }, { value: 'gross', label: '毛重' }],
  weight_unit: [{ value: 'kg', label: '千克' }, { value: 't', label: '吨' }, { value: 'g', label: '克' }],
  cooling_method: [{ value: '淬水', label: '淬水' }, { value: '空冷', label: '空冷' }],
}

export function processingEditFieldGroups(detail) {
  const values = detail?.values || {}
  const primary = primaryFields[detail?.process] || measurementFields
  const fields = Object.entries(detail?.field_labels || {})
    .filter(([key]) => Object.hasOwn(values, key))
    .map(([key, label]) => ({ key, label, options: editFieldOptions[key] }))
  return [
    { key: 'values', title: '工艺记录（选填）', fields: primary.map(key => fields.find(field => field.key === key)).filter(Boolean) },
    { key: 'additional', title: '更多记录（选填）', fields: fields.filter(field => !primary.includes(field.key)) },
  ].filter(group => group.fields.length)
}
