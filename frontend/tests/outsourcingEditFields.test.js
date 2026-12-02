import { test } from 'node:test'
import assert from 'node:assert/strict'
import { editFieldOptions, processingEditFieldGroups } from '../src/features/outsourcing/utils/outsourcingEditFields.js'

test('热轧常用字段与补充记录分开，无中文标签的归档字段不显示', () => {
  const detail = {
    process: 'hot-rolling',
    values: { hold_temperature_c: '1160', hold_minutes: '300', product_spec_mm: '150×150', quantity: '34', quantity_unit: '根',
      weight_basis: 'unknown', hold_start: '', heating_temperature_c: '', cooling_method: '' },
    field_labels: { hold_temperature_c: '保温温度（℃）', hold_minutes: '保温时间（分钟）', product_spec_mm: '轧后成品规格（mm）',
      quantity: '数量', quantity_unit: '数量单位', weight_basis: '称重口径', hold_start: '保温开始时间' },
  }
  const groups = processingEditFieldGroups(detail)
  assert.deepEqual(groups[0].fields.map(field => field.key), ['hold_temperature_c', 'hold_minutes', 'product_spec_mm', 'quantity', 'quantity_unit'])
  assert.deepEqual(groups[1].fields.map(field => field.key), ['weight_basis', 'hold_start'])
  assert.equal(groups[1].fields[0].options.find(option => option.value === 'unknown').label, '未确认')
  assert.equal(detail.values.weight_basis, 'unknown')
})

test('固溶保留加热与冷却记录，拉拔保留实测截面尺寸', () => {
  const field_labels = { heating_temperature_c: '加热温度（℃）', cooling_method: '冷却方式', section_shape: '截面形状', width_mm: '宽度（mm）' }
  const values = { heating_temperature_c: '', cooling_method: '', section_shape: '', width_mm: '' }
  assert.deepEqual(processingEditFieldGroups({ process: 'annealing', values, field_labels })[0].fields.map(field => field.key), ['heating_temperature_c', 'cooling_method'])
  assert.deepEqual(processingEditFieldGroups({ process: 'cold-drawing', values, field_labels })[0].fields.map(field => field.key), ['section_shape', 'width_mm'])
  assert.deepEqual(editFieldOptions.weight_unit.map(option => option.label), ['千克', '吨', '克'])
  assert.deepEqual(processingEditFieldGroups(null), [])
})
